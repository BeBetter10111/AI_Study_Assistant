"""Learning from mistakes on generated worksheets: record each answer per skill, explain the mistake, practise again.

``POST /api/kids/worksheet/check`` receives the answers a learner typed into a worksheet (app/kids/worksheet.py)
and, for each one:

1. recomputes the right answer from the sum itself (the client's copy is never trusted) and records the attempt
   with its skill in ``skill_attempts``;
2. for a wrong answer, diagnoses the mistake (app/kids/mistakes.py) and returns a hint about the step to fix;
3. returns a new sum of the same skill to practise again — or of the next easier skill when the learner's previous
   answer on that skill was wrong too (two misses in a row: step back before moving on);
4. on that second miss in a row, also returns a worked example (app/kids/examples.py): another sum of the same
   skill solved step by step, since the short hint was not enough.

Story problems (toán có lời văn, app/kids/word_problems.py) come with ``source="word"`` and their template ``k``:
their mistakes include choosing the wrong operation (``word_operation``), the extra problem is another story, a
right answer returns the "Bài giải" as written in an exercise book, and the worked example is the Bài giải of another
story of the same kind. A wrong operation does not become a review card (a bare sum would not train it).

The web app still marks ✅/❌ instantly on its own; this call adds the hint and the extra sum, and when it fails
the worksheet keeps working as before. Every missed sum also becomes a review card (thẻ ghi nhớ).

Review cards (``/api/kids/cards/...``, schedule in app/kids/flashcards.py): today's due cards, one review per card
(graded here; the answer is only revealed after a wrong try), and built-in decks the learner can add.

Nhẩm nhanh (``/api/kids/drill/...``, app/kids/drill.py): one-minute rounds on a built-in deck, best score per deck;
answers are re-checked here, wrong facts become review cards and slow (not yet automatic) facts get one too.
"""
import random
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from asa_common.education import grade_of
from asa_common.principal import Principal
from asa_common.rate_limiter import limiter
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db
from app.kids import drill, examples, mistakes, rewards
from app.kids import family as kid_family
from app.kids import flashcards as fc
from app.kids import word_problems as wp
from app.kids import worksheet as ws
from app.models import DrillRun, Flashcard, SkillAttempt

router = APIRouter()

MAX_ITEMS = 20
_MAX_GIVEN_DIGITS = 12


class CheckItem(BaseModel):
    q: str = Field(..., max_length=40)
    given: str = Field(..., max_length=32)
    source: Literal["worksheet", "retry", "word"] = "worksheet"
    k: Optional[str] = Field(None, max_length=32)    # story template, for source="word"


class CheckRequest(BaseModel):
    items: List[CheckItem] = Field(..., min_length=1, max_length=MAX_ITEMS)
    # The web app marks the whole worksheet; it says so when this check makes every sum on it right. The star is
    # given only when every answer sent here is right too.
    complete: bool = False


class ErrorOut(BaseModel):
    code: str
    hint: str


class RetryOut(BaseModel):
    q: str
    a: int
    s: str
    easier: bool
    k: Optional[str] = None    # story problems: template, story and unit
    w: Optional[str] = None
    u: Optional[str] = None


class ExampleOut(BaseModel):
    q: str
    steps: List[str]


class ResultOut(BaseModel):
    q: str
    correct: bool
    skill: str
    skill_label: str
    error: Optional[ErrorOut] = None
    retry: Optional[RetryOut] = None
    example: Optional[ExampleOut] = None
    solution: Optional[List[str]] = None    # story problems answered right: the Bài giải


class CheckResponse(BaseModel):
    results: List[ResultOut]
    star: bool = False


async def require_learner(current_user: Principal = Depends(get_current_user)) -> Principal:
    if grade_of(current_user) is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Learners with a school grade only.")
    return current_user


def parse_given(raw: str) -> Optional[int]:
    """Whole number typed by the learner; thousands separators ("12.345", "12,345", "12 345") are accepted."""
    cleaned = "".join(ch for ch in (raw or "") if ch not in " ., ")
    if not cleaned.isdigit() or len(cleaned) > _MAX_GIVEN_DIGITS:
        return None
    return int(cleaned)


async def _last_result_by_skill(db: AsyncSession, user_id: uuid.UUID, skills: set) -> Dict[str, bool]:
    """skill -> was the learner's most recent answer on it wrong?"""
    rows = (await db.execute(
        select(SkillAttempt.skill, SkillAttempt.is_correct)
        .where(SkillAttempt.user_id == user_id, SkillAttempt.skill.in_(skills))
        .order_by(SkillAttempt.created_at.desc())
        .limit(50 * len(skills))
    )).all()
    last_wrong: Dict[str, bool] = {}
    for skill, is_correct in rows:
        last_wrong.setdefault(skill, not is_correct)
    return last_wrong


@router.post("/worksheet/check", response_model=CheckResponse)
@limiter.limit("30/minute")
async def check_worksheet(request: Request, payload: CheckRequest, db: AsyncSession = Depends(get_db),
                          learner: Principal = Depends(require_learner)):
    parsed = []
    for item in payload.items:
        sum_ = ws.parse_sum(item.q)
        if sum_ is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"Not a worksheet sum: {item.q!r}")
        template = None
        if item.source == "word":
            template = wp.TEMPLATES.get(item.k or "")
            if template is None or template.op != sum_[0]:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                    detail=f"Not a story problem: {item.k!r}")
        parsed.append((item, template, *sum_))

    skills = {ws.classify(op, a, b) for _, _, op, a, b in parsed}
    last_wrong = await _last_result_by_skill(db, learner.id, skills)
    rng = random.Random()
    shown = {ws.format_sum(op, a, b) for _, _, op, a, b in parsed}

    results: List[ResultOut] = []
    missed: Dict[str, tuple] = {}   # front -> (answer, skill): each becomes a review card
    for item, template, op, a, b in parsed:
        q = ws.format_sum(op, a, b)
        skill = ws.classify(op, a, b)
        expected = ws.answer_of(op, a, b)
        given = parse_given(item.given)
        diagnosis = (wp.diagnose(template, a, b, given) if template else mistakes.diagnose(op, a, b, given))
        correct = diagnosis is None

        retry = example = solution = None
        if correct and template:
            solution = template.solution(a, b)
        if not correct:
            missed_before = bool(last_wrong.get(skill))
            target = ws.easier_skill(skill) if missed_before else skill
            retry = _retry(template, target, rng, shown, easier=target != skill)
            if missed_before and diagnosis.code != "not_a_number":
                example = (_story_example(template, skill, rng, shown) if template
                           else _worked_example(skill, rng, shown))

        if given is not None:   # an unreadable entry is not an attempt
            db.add(SkillAttempt(
                user_id=learner.id, skill=skill, question=q, given=given, expected=expected, is_correct=correct,
                error_code=None if correct else diagnosis.code, source=item.source,
            ))
            last_wrong[skill] = not correct
            if not correct and diagnosis.code != "word_operation":
                missed[q] = (expected, skill)

        results.append(ResultOut(
            q=q, correct=correct, skill=skill, skill_label=ws.skill_label(skill),
            error=None if correct else ErrorOut(code=diagnosis.code, hint=diagnosis.hint),
            retry=retry, example=example, solution=solution,
        ))
    star = payload.complete and all(r.correct for r in results)
    if star:
        await kid_family.add_stars(db, learner.id)
    await db.commit()
    if missed:
        await _cards_from_mistakes(db, learner.id, missed)
    return CheckResponse(results=results, star=star)


def _retry(template: Optional[wp.Template], skill: str, rng: random.Random, shown: set, easier: bool) -> RetryOut:
    """A new sum of ``skill`` to practise again; for a story problem, a story (same kind when its numbers fit)."""
    if template is not None:
        for t in [template] + [t for t in wp.TEMPLATES.values() if t.op == template.op and t is not template]:
            story = wp.problem_for_skill(t, skill, rng, avoid=shown)
            if story is not None:
                shown.add(story["q"])
                return RetryOut(q=story["q"], a=story["a"], s=story["s"], easier=easier,
                                k=story["k"], w=story["w"], u=story["u"])
    extra = ws.generate_for_skill(skill, rng, avoid=shown)
    shown.add(extra["q"])
    return RetryOut(q=extra["q"], a=extra["a"], s=extra["s"], easier=easier)


def _story_example(template: wp.Template, skill: str, rng: random.Random, shown: set) -> Optional[ExampleOut]:
    """The Bài giải of another story of the same kind (and skill when the numbers fit)."""
    story = wp.problem_for_skill(template, skill, rng, avoid=shown)
    if story is None:
        return None
    shown.add(story["q"])
    _, a, b = ws.parse_sum(story["q"])
    return ExampleOut(q=story["w"], steps=template.solution(a, b))


def _worked_example(skill: str, rng: random.Random, shown: set) -> Optional[ExampleOut]:
    """Another sum of ``skill`` (never one on the sheet) solved step by step; None when the skill is not covered."""
    sample = ws.generate_for_skill(skill, rng, avoid=shown)
    steps = examples.worked_example(*ws.parse_sum(sample["q"]))
    if steps is None:
        return None
    shown.add(sample["q"])
    return ExampleOut(q=sample["q"], steps=steps)


async def _cards_from_mistakes(db: AsyncSession, user_id: uuid.UUID, missed: Dict[str, tuple]) -> None:
    """Every missed sum becomes a review card due tomorrow; a sum that already has a card goes back to box 1."""
    tomorrow = kid_family.today() + timedelta(days=1)
    existing = {c.front: c for c in (await db.execute(
        select(Flashcard).where(Flashcard.user_id == user_id, Flashcard.front.in_(list(missed)))
    )).scalars()}
    for front, (answer, skill) in missed.items():
        card = existing.get(front)
        if card is None:
            db.add(Flashcard(user_id=user_id, kind="sum", front=front, answer=answer, skill=skill, source="mistake",
                             box=1, due_on=tomorrow))
        else:
            card.lapses = (card.lapses or 0) + 1
            card.box = 1
            card.due_on = min(card.due_on, tomorrow)
    try:
        await db.commit()
    except IntegrityError:   # the same card was created by a parallel request: it exists, which is all we need
        await db.rollback()


# --- Review cards (thẻ ghi nhớ) --------------------------------------------------------------------------------------
class CardOut(BaseModel):
    id: str
    front: str
    skill_label: Optional[str] = None
    box: int
    box_icon: str
    from_mistake: bool


class TodayOut(BaseModel):
    cards: List[CardOut]
    due_total: int
    total: int
    mastered: int


class ReviewIn(BaseModel):
    given: str = Field(..., max_length=32)


class ReviewOut(BaseModel):
    correct: bool
    hint: Optional[str] = None
    answer: Optional[int] = None      # only after a wrong answer: the card is a learning moment, not a test
    box: int
    box_icon: str
    due_on: date
    due_left: int
    star: bool = False                # a review session finished (nothing due left, or a full session done)


class DeckOut(BaseModel):
    code: str
    title: str
    size: int
    added: int


class AddDeckOut(BaseModel):
    added: int
    due_today: int


def _card_out(card: Flashcard) -> CardOut:
    return CardOut(
        id=str(card.id), front=card.front, skill_label=ws.skill_label(card.skill) if card.skill else None,
        box=card.box, box_icon=fc.box_label(card.box), from_mistake=card.source == "mistake",
    )


async def _due_count(db: AsyncSession, user_id: uuid.UUID, today: date) -> int:
    return (await db.execute(
        select(func.count(Flashcard.id)).where(Flashcard.user_id == user_id, Flashcard.due_on <= today)
    )).scalar_one()


@router.get("/cards/today", response_model=TodayOut)
async def cards_today(db: AsyncSession = Depends(get_db), learner: Principal = Depends(require_learner)):
    """Today's review: up to ``SESSION_SIZE`` due cards, mistakes first, then the longest overdue and lowest box."""
    today = kid_family.today()
    due = (await db.execute(
        select(Flashcard)
        .where(Flashcard.user_id == learner.id, Flashcard.due_on <= today)
        .order_by((Flashcard.source != "mistake"), Flashcard.due_on, Flashcard.box, Flashcard.created_at)
        .limit(fc.SESSION_SIZE)
    )).scalars().all()
    total, mastered = (await db.execute(
        select(func.count(Flashcard.id), func.count(Flashcard.id).filter(Flashcard.box >= fc.TOP_BOX))
        .where(Flashcard.user_id == learner.id)
    )).one()
    return TodayOut(cards=[_card_out(c) for c in due], due_total=await _due_count(db, learner.id, today),
                    total=total, mastered=mastered)


@router.post("/cards/{card_id}/review", response_model=ReviewOut)
@limiter.limit("60/minute")
async def review_card(request: Request, card_id: str, payload: ReviewIn, db: AsyncSession = Depends(get_db),
                      learner: Principal = Depends(require_learner)):
    try:
        cid = uuid.UUID(card_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Card not found.") from exc
    card = await db.get(Flashcard, cid)
    if card is None or card.user_id != learner.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Card not found.")
    today = kid_family.today()
    if card.due_on > today:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This card is not due yet.")
    sum_ = ws.parse_sum(card.front)
    given = parse_given(payload.given)
    if sum_ is None or given is None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Em chỉ cần viết một số thôi nhé.")

    op, a, b = sum_
    diagnosis = mistakes.diagnose(op, a, b, given)
    correct = diagnosis is None
    card.box, card.due_on = fc.after_review(card.box, correct, today)
    card.reviews = (card.reviews or 0) + 1
    if not correct:
        card.lapses = (card.lapses or 0) + 1
    card.last_reviewed_at = datetime.now(timezone.utc)
    db.add(SkillAttempt(
        user_id=learner.id, skill=ws.classify(op, a, b), question=card.front, given=given,
        expected=ws.answer_of(op, a, b), is_correct=correct, error_code=None if correct else diagnosis.code,
        source="card",
    ))
    await db.flush()
    due_left = await _due_count(db, learner.id, today)
    # One star per finished session, as the web app shows it: a session is today's due cards, at most SESSION_SIZE.
    day_start = datetime.combine(today, datetime.min.time(), tzinfo=kid_family.local_tz()).astimezone(timezone.utc)
    reviewed_today = (await db.execute(
        select(func.count(SkillAttempt.id)).where(
            SkillAttempt.user_id == learner.id, SkillAttempt.source == "card", SkillAttempt.created_at >= day_start,
        )
    )).scalar_one()
    star = due_left == 0 or reviewed_today % fc.SESSION_SIZE == 0
    if star:
        await kid_family.add_stars(db, learner.id)
    await db.commit()
    return ReviewOut(
        correct=correct, hint=None if correct else diagnosis.hint,
        answer=None if correct else ws.answer_of(op, a, b),
        box=card.box, box_icon=fc.box_label(card.box), due_on=card.due_on, due_left=due_left, star=star,
    )


@router.get("/cards/decks", response_model=List[DeckOut])
async def list_decks(db: AsyncSession = Depends(get_db), learner: Principal = Depends(require_learner)):
    fronts = set((await db.execute(
        select(Flashcard.front).where(Flashcard.user_id == learner.id)
    )).scalars())
    return [DeckOut(code=d.code, title=d.title, size=len(d.sums), added=sum(f in fronts for f in d.fronts))
            for d in fc.decks_for_grade(grade_of(learner))]


@router.post("/cards/decks/{code}", response_model=AddDeckOut)
@limiter.limit("20/minute")
async def add_deck(request: Request, code: str, db: AsyncSession = Depends(get_db),
                   learner: Principal = Depends(require_learner)):
    deck = fc.DECKS.get(code)
    if deck is None or deck not in fc.decks_for_grade(grade_of(learner)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deck not found.")
    have = set((await db.execute(
        select(Flashcard.front).where(Flashcard.user_id == learner.id, Flashcard.front.in_(deck.fronts))
    )).scalars())
    new = [(op, a, b) for op, a, b in deck.sums if ws.format_sum(op, a, b) not in have]
    today = kid_family.today()
    for (op, a, b), due in zip(new, fc.new_card_due_dates(len(new), today)):
        db.add(Flashcard(
            user_id=learner.id, kind="sum", front=ws.format_sum(op, a, b), answer=ws.answer_of(op, a, b),
            skill=ws.classify(op, a, b), source=f"deck:{deck.code}", box=1, due_on=due,
        ))
    try:
        await db.commit()
    except IntegrityError as exc:   # a double tap: the other request added them
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Deck is being added already.") from exc
    return AddDeckOut(added=len(new), due_today=await _due_count(db, learner.id, today))


# --- Nhẩm nhanh: one-minute timed rounds (app/kids/drill.py) -------------------------------------------------------
class DrillDeckOut(BaseModel):
    code: str
    title: str
    size: int
    best: Optional[int] = None
    rounds: int = 0


class DrillFactOut(BaseModel):
    q: str
    a: int


class DrillRoundOut(BaseModel):
    deck: str
    title: str
    seconds: int
    slow_ms: int
    items: List[DrillFactOut]


class DrillAnswerIn(BaseModel):
    q: str = Field(..., max_length=40)
    given: str = Field("", max_length=32)
    ms: int = Field(..., ge=0, le=10 * 60 * 1000)


class DrillFinishIn(BaseModel):
    answers: List[DrillAnswerIn] = Field(..., max_length=drill.MAX_ANSWERS)


class DrillMissOut(BaseModel):
    q: str
    a: int


class DrillResultOut(BaseModel):
    correct: int
    answered: int
    best_before: Optional[int] = None
    new_best: bool
    message: str
    missed: List[DrillMissOut]
    slow: List[str]


def _drill_deck(code: str, learner: Principal) -> fc.Deck:
    deck = drill.deck_for(code, grade_of(learner))
    if deck is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deck not found.")
    return deck


@router.get("/drill/decks", response_model=List[DrillDeckOut])
async def drill_decks(db: AsyncSession = Depends(get_db), learner: Principal = Depends(require_learner)):
    stats = {deck: (best, rounds) for deck, best, rounds in (await db.execute(
        select(DrillRun.deck, func.max(DrillRun.correct), func.count(DrillRun.id))
        .where(DrillRun.user_id == learner.id).group_by(DrillRun.deck)
    )).all()}
    return [DrillDeckOut(code=d.code, title=d.title, size=len(d.sums), best=stats.get(d.code, (None, 0))[0],
                         rounds=stats.get(d.code, (None, 0))[1])
            for d in fc.decks_for_grade(grade_of(learner))]


@router.post("/drill/{code}/start", response_model=DrillRoundOut)
@limiter.limit("30/minute")
async def drill_start(request: Request, code: str, learner: Principal = Depends(require_learner)):
    deck = _drill_deck(code, learner)
    return DrillRoundOut(deck=deck.code, title=deck.title, seconds=drill.ROUND_SECONDS, slow_ms=drill.SLOW_MS,
                         items=[DrillFactOut(**it) for it in drill.build_round(deck)])


@router.post("/drill/{code}/finish", response_model=DrillResultOut)
@limiter.limit("20/minute")
async def drill_finish(request: Request, code: str, payload: DrillFinishIn, db: AsyncSession = Depends(get_db),
                       learner: Principal = Depends(require_learner)):
    deck = _drill_deck(code, learner)
    try:
        result = drill.score(deck, [drill.Answer(a.q, parse_given(a.given), a.ms) for a in payload.answers])
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    best_before = (await db.execute(
        select(func.max(DrillRun.correct)).where(DrillRun.user_id == learner.id, DrillRun.deck == deck.code)
    )).scalar_one_or_none()
    new_best = bool(result.answered) and result.correct > 0 and (best_before is None or result.correct > best_before)
    if result.answered:
        db.add(DrillRun(user_id=learner.id, deck=deck.code, correct=result.correct, answered=result.answered))
    if new_best:
        await kid_family.add_stars(db, learner.id)
    for s in result.answers:
        if s.given is None:   # skipped / blank: not an attempt
            continue
        diagnosis = None if s.correct else mistakes.diagnose(s.op, s.a, s.b, s.given)
        db.add(SkillAttempt(
            user_id=learner.id, skill=ws.classify(s.op, s.a, s.b), question=s.q, given=s.given, expected=s.expected,
            is_correct=s.correct, error_code=diagnosis.code if diagnosis else None, source="drill",
        ))
    await db.commit()
    if result.missed:
        await _cards_from_mistakes(db, learner.id, {
            q: (a, ws.classify(*ws.parse_sum(q))) for q, a in result.missed})
    if result.slow:
        await _cards_for_slow_facts(db, learner.id, result.slow)
    return DrillResultOut(
        correct=result.correct, answered=result.answered, best_before=best_before,
        new_best=new_best,
        message=drill.message(result.correct, best_before),
        missed=[DrillMissOut(q=q, a=a) for q, a in result.missed], slow=result.slow,
    )


async def _cards_for_slow_facts(db: AsyncSession, user_id: uuid.UUID, fronts: List[str]) -> None:
    """A fact answered right but slowly gets a review card due tomorrow, unless it already has one."""
    have = set((await db.execute(
        select(Flashcard.front).where(Flashcard.user_id == user_id, Flashcard.front.in_(fronts))
    )).scalars())
    tomorrow = kid_family.today() + timedelta(days=1)
    for front in fronts:
        if front in have:
            continue
        op, a, b = ws.parse_sum(front)
        db.add(Flashcard(user_id=user_id, kind="sum", front=front, answer=ws.answer_of(op, a, b),
                         skill=ws.classify(op, a, b), source="drill", box=1, due_on=tomorrow))
    try:
        await db.commit()
    except IntegrityError:   # created by a parallel request: it exists, which is all we need
        await db.rollback()


# --- Achievements (app/kids/rewards.py) -------------------------------------------------------------------------
class AchievementOut(BaseModel):
    code: str
    kind: str
    goal: int
    bonus: int
    emoji: str
    name: str
    earned: bool


class RewardsOut(BaseModel):
    stars: int
    streak: int
    best_combo: int
    current_combo: int
    achievements: List[AchievementOut]
    new: List[AchievementOut]


@router.get("/rewards", response_model=RewardsOut)
@limiter.limit("60/minute")
async def rewards_get(request: Request, db: AsyncSession = Depends(get_db),
                      learner: Principal = Depends(require_learner)):
    """Streak, right-in-a-row runs and achievements; an achievement reached since the last call is recorded now and
    its bonus stars added (listed in ``new`` once, for the kids screen to celebrate)."""
    return RewardsOut(**await rewards.summary(db, learner))
