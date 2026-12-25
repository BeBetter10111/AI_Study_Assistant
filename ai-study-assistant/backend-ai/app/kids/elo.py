"""Elo for the kids' question banks: a learner's ability per topic and every question's difficulty, from the answers.

Model (the logistic / Rasch form used by adaptive-practice systems)::

    P(correct) = 1 / (1 + exp(-(θ - b)))

* θ — the learner's ability in one topic (key ``"<user id>:<skill>"``), learnt from that learner's answers only.
* b — the question's difficulty (key ``"<bank>:<item id>"``; item ids are stable, see tv_practice), learnt from the
  answers of **every** learner, so a question most children miss becomes "hard" for the next child too.

After an answer y (1 right, 0 wrong): θ += K_u · (y − P) and b −= K_i · (y − P), with K = a / (1 + c·n) shrinking as
the rating has seen more answers (fast at first, stable later). A learner's K never drops below ``LEARNER_K_MIN``: a
child keeps learning, a question does not change.

Choosing questions (tv_practice.Bank.build_session ``predict``): questions whose predicted P is near 0.75 come
first, i.e. practice the child gets right about 3 times in 4. With no ratings yet every P is 0.5, so the
session is exactly what it was before Elo.

Thompson sampling (``draw``, setting ``kid_thompson_enabled``): θ is only an estimate, and a poor one after a few
answers. So each session draws one ability per topic from Normal(θ, ``variance(n)``) and chooses with that: a child
we know little about is offered a wider range of questions, a well-known one gets nearly the plain Elo choice. The
draw is never more than ``DRAW_MAX_UP`` above θ, so an optimistic draw cannot fill a session with questions far too
hard. Only the choice of questions is random; the ratings and the reports use θ itself.

Ratings live in ``elo_ratings`` (scripts/migrations/014_elo.sql). They are a help, not a requirement: a failure to
read or write them is logged and practice goes on as before.
"""
from __future__ import annotations

import logging
import math
import random
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import EloRating

logger = logging.getLogger(__name__)

LEARNER_K, LEARNER_C, LEARNER_K_MIN = 1.0, 0.05, 0.25
ITEM_K, ITEM_C = 1.0, 0.05
LEARNER, ITEM = "u", "i"
# Thompson sampling: the uncertainty of θ is approximated from the number of answers (Elo itself keeps none).
DRAW_VAR_0 = 1.0         # no answers yet
DRAW_INFO = 0.1875       # what one answer tells at P = 0.75: P·(1 − P)
DRAW_VAR_MIN = 0.05      # a child changes, so some exploration always remains
DRAW_MAX_UP = 0.5        # the most a draw may exceed θ


@dataclass
class Rating:
    rating: float = 0.0
    n: int = 0


def expected(theta: float, b: float) -> float:
    return 1.0 / (1.0 + math.exp(-(theta - b)))


def k_factor(n: int, a: float, c: float, floor: float = 0.0) -> float:
    return max(floor, a / (1.0 + c * n))


def step(learner: Rating, item: Rating, correct: bool) -> Tuple[Rating, Rating]:
    """Both ratings after one answer."""
    p = expected(learner.rating, item.rating)
    surprise = (1.0 if correct else 0.0) - p
    k_u = k_factor(learner.n, LEARNER_K, LEARNER_C, LEARNER_K_MIN)
    k_i = k_factor(item.n, ITEM_K, ITEM_C)
    return (Rating(learner.rating + k_u * surprise, learner.n + 1),
            Rating(item.rating - k_i * surprise, item.n + 1))


def variance(n: int) -> float:
    """How unsure θ is after ``n`` answers (an approximation, not an exact posterior)."""
    return max(DRAW_VAR_MIN, 1.0 / (1.0 / DRAW_VAR_0 + DRAW_INFO * n))


def draw(learner: Rating, rng: random.Random) -> float:
    """One plausible ability for the learner (Thompson sampling)."""
    return min(rng.gauss(learner.rating, math.sqrt(variance(learner.n))), learner.rating + DRAW_MAX_UP)


def learner_key(user_id, skill: str) -> str:
    return f"{user_id}:{skill}"


def item_key(bank: str, item_id: str) -> str:
    return f"{bank}:{item_id}"


class Ratings:
    """An in-memory set of ratings: the pure Elo bookkeeping, used by the endpoints and by scripts/elo_replay.py."""

    def __init__(self, table: Optional[Dict[Tuple[str, str], Rating]] = None):
        self.table: Dict[Tuple[str, str], Rating] = table if table is not None else {}

    def get(self, kind: str, key: str) -> Rating:
        return self.table.get((kind, key)) or Rating()

    def predict(self, user_id, bank: str, skill: str, item_id: str) -> float:
        return expected(self.get(LEARNER, learner_key(user_id, skill)).rating,
                        self.get(ITEM, item_key(bank, item_id)).rating)

    def sampler(self, user_id, bank: str, skills: Iterable[str], rng: random.Random) -> Callable[[object], float]:
        """``predict(item)`` with one ability drawn per topic, the same for all of the topic's questions."""
        drawn = {s: draw(self.get(LEARNER, learner_key(user_id, s)), rng) for s in sorted(set(skills))}
        return lambda it: expected(drawn[it.skill], self.get(ITEM, item_key(bank, it.id)).rating)

    def record(self, user_id, bank: str, skill: str, item_id: str, correct: bool) -> float:
        """Learn from one answer; returns the probability predicted before it (for evaluation)."""
        lk, ik = (LEARNER, learner_key(user_id, skill)), (ITEM, item_key(bank, item_id))
        learner, item = self.get(*lk), self.get(*ik)
        before = expected(learner.rating, item.rating)
        self.table[lk], self.table[ik] = step(learner, item, correct)
        return before


async def _rows(db: AsyncSession, keys: Iterable[Tuple[str, str]]) -> Dict[Tuple[str, str], EloRating]:
    keys = list(dict.fromkeys(keys))
    found: Dict[Tuple[str, str], EloRating] = {}
    for start in range(0, len(keys), 200):   # keep the OR list of one query short
        chunk = keys[start:start + 200]
        for row in (await db.execute(select(EloRating).where(
            or_(*(and_(EloRating.kind == kind, EloRating.key == key) for kind, key in chunk))
        ))).scalars().all():
            found[(row.kind, row.key)] = row
    return found


async def load(db: AsyncSession, keys: Iterable[Tuple[str, str]]) -> Ratings:
    return Ratings({k: Rating(float(r.rating), int(r.n)) for k, r in (await _rows(db, keys)).items()})


async def predictor(db: AsyncSession, user_id, bank: str, items: Sequence,
                    rng: Optional[random.Random] = None) -> Optional[Callable[[object], float]]:
    """``predict(item)`` for the learner over ``items`` (objects with ``.id`` and ``.skill``); None if unreadable.

    With ``rng`` the ability is drawn (Thompson sampling); without it, the estimate θ itself is used."""
    try:
        keys = [(LEARNER, learner_key(user_id, s)) for s in {it.skill for it in items}]
        keys += [(ITEM, item_key(bank, it.id)) for it in items]
        ratings = await load(db, keys)
    except Exception as exc:  # noqa: BLE001 - adaptivity is optional; practice must still start
        logger.warning("Elo: ratings could not be read (%s)", exc)
        await db.rollback()
        return None
    if rng is not None:
        return ratings.sampler(user_id, bank, (it.skill for it in items), rng)
    return lambda it: ratings.predict(user_id, bank, it.skill, it.id)


async def record(db: AsyncSession, user_id, bank: str, answers: Sequence[Tuple[str, str, bool]]) -> None:
    """Learn from ``answers`` = (skill, item id, correct), in the order given, and save. Commits; never raises."""
    if not answers:
        return
    try:
        keys = [(LEARNER, learner_key(user_id, s)) for s, _, _ in answers]
        keys += [(ITEM, item_key(bank, i)) for _, i, _ in answers]
        rows = await _rows(db, keys)
        ratings = Ratings({k: Rating(float(r.rating), int(r.n)) for k, r in rows.items()})
        for skill, item_id, correct in answers:
            ratings.record(user_id, bank, skill, item_id, correct)
        for (kind, key), value in ratings.table.items():
            row = rows.get((kind, key))
            if row is None:
                db.add(EloRating(kind=kind, key=key, rating=value.rating, n=value.n))
            else:
                row.rating, row.n = value.rating, value.n
        await db.commit()
    except Exception as exc:  # noqa: BLE001 - the answers are already saved; ratings catch up next time
        logger.warning("Elo: ratings could not be saved (%s)", exc)
        await db.rollback()



# --- mastery for the parent's report -------------------------------------------------------------------------------
MASTERY_MIN = 5                   # answers in a topic before a mastery is shown
MASTERY_LEVELS = ((80, "strong"), (50, "learning"), (0, "weak"))


@dataclass
class Mastery:
    percent: int      # predicted share of the topic's questions the child gets right now
    answers: int      # answers the topic's ability was learnt from
    level: str        # weak | learning | strong


def banks() -> Dict[str, object]:
    """The question banks whose answers feed Elo, by name (imported late: the banks import much of app.kids)."""
    from app.kids import english, grammar, math1, phonics, reading, spelling

    return {b.name: b for b in (english.BANK, grammar.BANK, math1.BANK, phonics.BANK, reading.BANK, spelling.BANK)}


def _topic_items(skills: Iterable[str]) -> Dict[str, Tuple[str, List[str]]]:
    """skill -> (bank name, item ids) for the skills that belong to a bank."""
    out: Dict[str, Tuple[str, List[str]]] = {}
    wanted = set(skills)
    for name, bank in banks().items():
        for code, topic in bank.topics.items():
            if code in wanted:
                out[code] = (name, [it.id for it in topic.items])
    return out


def mastery_of(theta: Rating, difficulties: Sequence[float]) -> Optional[Mastery]:
    """The chance of a right answer averaged over the topic's questions (unrated ones count as average, b = 0)."""
    if theta.n < MASTERY_MIN or not difficulties:
        return None
    percent = round(100 * sum(expected(theta.rating, b) for b in difficulties) / len(difficulties))
    level = next(name for floor, name in MASTERY_LEVELS if percent >= floor)
    return Mastery(percent, theta.n, level)


async def mastery_many(db: AsyncSession, user_ids: Sequence, skills: Iterable[str]) -> Dict[str, Dict[str, Mastery]]:
    """str(user id) -> skill -> Mastery, for the bank topics among ``skills`` with enough answers (one read for a
    whole class); {} if the ratings cannot be read."""
    topics = _topic_items(skills)
    if not topics or not user_ids:
        return {}
    keys = [(LEARNER, learner_key(u, s)) for u in user_ids for s in topics]
    keys += [(ITEM, item_key(bank, i)) for bank, ids in topics.values() for i in ids]
    try:
        ratings = await load(db, keys)
    except Exception as exc:  # noqa: BLE001 - reports still show everything else
        logger.warning("Elo: mastery could not be read (%s)", exc)
        await db.rollback()
        return {}
    out: Dict[str, Dict[str, Mastery]] = {}
    for skill, (bank, ids) in topics.items():
        difficulties = [ratings.get(ITEM, item_key(bank, i)).rating for i in ids]
        for u in user_ids:
            m = mastery_of(ratings.get(LEARNER, learner_key(u, skill)), difficulties)
            if m is not None:
                out.setdefault(str(u), {})[skill] = m
    return out


async def mastery(db: AsyncSession, user_id, skills: Iterable[str]) -> Dict[str, Mastery]:
    """skill -> Mastery for one child's bank topics with enough answers; {} if the ratings cannot be read."""
    return (await mastery_many(db, [user_id], skills)).get(str(user_id), {})


def grade_topics(grade: int) -> List[Tuple[str, str]]:
    """(bank name, topic code) of every bank topic taught in ``grade``, bank by bank in the app's order."""
    order = ("phonics", "math", "english", "spelling", "words", "reading")
    found = banks()
    return [(name, t.code) for name in order if name in found for t in found[name].topics_for_grade(grade)]
