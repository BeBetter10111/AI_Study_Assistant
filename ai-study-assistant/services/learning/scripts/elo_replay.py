"""Rebuild the Elo ratings (app/kids/elo.py) from every stored answer, and report how well Elo predicts them.

    docker compose exec learning python -m scripts.elo_replay --dry-run   # only the report
    docker compose exec learning python -m scripts.elo_replay             # report + replace table elo_ratings

The answers of the kids' question banks (``skill_attempts`` with ``source`` = a bank name: phonics, math, english,
spelling, words, reading) are replayed in time order. Before each answer both models predict it:

* **Elo** — the rating model, learning as it goes;
* **baseline** — the learner's success rate so far in that topic (smoothed towards 1/2).

Lower log-loss and higher AUC are better. When a richer model (e.g. Deep Knowledge Tracing) is tried later, it should
beat Elo on this same replay before it replaces it.

Without ``--dry-run`` the table ``elo_ratings`` is emptied and filled with the replayed ratings (the same as the live
ratings would be had Elo been running from the first answer).
"""
import argparse
import asyncio
import math
import sys
from collections import defaultdict
from typing import List, Sequence, Tuple

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core import database as coredb
from app.kids import elo
from app.models import EloRating, SkillAttempt

BANKS = elo.banks()


def log_loss(pairs: Sequence[Tuple[float, bool]]) -> float:
    eps = 1e-6
    return -sum(math.log(max(eps, p if y else 1 - p)) for p, y in pairs) / len(pairs)


def auc(pairs: Sequence[Tuple[float, bool]]) -> float:
    """Chance that a right answer was given a higher prediction than a wrong one (ties count half)."""
    pos = [p for p, y in pairs if y]
    neg = [p for p, y in pairs if not y]
    if not pos or not neg:
        return float("nan")
    wins = sum(1.0 if a > b else 0.5 if a == b else 0.0 for a in pos for b in neg)
    return wins / (len(pos) * len(neg))


def replay(rows: Sequence[Tuple[object, str, str, str, bool]]):
    """``rows`` = (user id, bank, skill, item id, correct) in time order → (ratings, elo pairs, baseline pairs)."""
    ratings = elo.Ratings()
    seen = defaultdict(lambda: [0, 0])   # (user, skill) -> [right, answered]
    elo_pairs: List[Tuple[float, bool]] = []
    base_pairs: List[Tuple[float, bool]] = []
    for user_id, bank, skill, item_id, correct in rows:
        right, answered = seen[(user_id, skill)]
        base_pairs.append(((right + 1) / (answered + 2), correct))
        elo_pairs.append((ratings.record(user_id, bank, skill, item_id, correct), correct))
        seen[(user_id, skill)] = [right + correct, answered + 1]
    return ratings, elo_pairs, base_pairs


def report_and_replace(session: Session, dry_run: bool) -> int:
    raw = session.execute(
        select(SkillAttempt.user_id, SkillAttempt.source, SkillAttempt.skill, SkillAttempt.question,
               SkillAttempt.is_correct)
        .where(SkillAttempt.source.in_(list(BANKS)))
        .order_by(SkillAttempt.created_at, SkillAttempt.id)
    ).all()
    rows = [(u, src, skill, q, bool(ok)) for u, src, skill, q, ok in raw if q in BANKS[src].items]
    skipped = len(raw) - len(rows)
    if not rows:
        print("No bank answers to replay.")
        return 0

    ratings, elo_pairs, base_pairs = replay(rows)
    learners = len({r[0] for r in rows})
    print(f"Answers replayed: {len(rows)} from {learners} learner(s)"
          + (f" ({skipped} skipped: question no longer in its bank)" if skipped else ""))
    print(f"Right answers: {sum(r[4] for r in rows) / len(rows):.0%}")
    print(f"{'model':10} {'log-loss':>9} {'AUC':>6}")
    for name, pairs in (("Elo", elo_pairs), ("baseline", base_pairs)):
        print(f"{name:10} {log_loss(pairs):9.3f} {auc(pairs):6.3f}")
    items = [(k, v) for (kind, k), v in ratings.table.items() if kind == elo.ITEM]
    print(f"Ratings: {len(ratings.table) - len(items)} learner-topic, {len(items)} question")
    for label, chosen in (("hardest", sorted(items, key=lambda kv: -kv[1].rating)[:5]),
                          ("easiest", sorted(items, key=lambda kv: kv[1].rating)[:5])):
        print(f"  {label}: " + ", ".join(f"{k} ({v.rating:+.2f}, {v.n} answers)" for k, v in chosen))

    if dry_run:
        print("Dry run: elo_ratings not changed.")
        return 0
    session.execute(delete(EloRating))
    session.add_all(EloRating(kind=kind, key=key, rating=v.rating, n=v.n)
                    for (kind, key), v in ratings.table.items())
    session.commit()
    print(f"elo_ratings replaced: {len(ratings.table)} rows.")
    return 0


async def run(dry_run: bool) -> int:
    async with coredb.async_session() as session:
        return await session.run_sync(report_and_replace, dry_run)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="only print the report; leave elo_ratings alone")
    args = parser.parse_args(argv)

    return asyncio.run(run(args.dry_run))


if __name__ == "__main__":
    sys.exit(main())
