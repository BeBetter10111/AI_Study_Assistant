"""Learning from mistakes on generated worksheets: record each answer per skill, explain the mistake, practise again.

``POST /api/kids/worksheet/check`` receives the answers a learner typed into a worksheet (app/kids/worksheet.py)
and, for each one:

1. recomputes the right answer from the sum itself (the client's copy is never trusted) and records the attempt
   with its skill in ``skill_attempts``;
2. for a wrong answer, diagnoses the mistake (app/kids/mistakes.py) and returns a hint about the step to fix;
3. returns a new sum of the same skill to practise again — or of the next easier skill when the learner's previous
   answer on that skill was wrong too (two misses in a row: step back before moving on).

The web app still marks ✅/❌ instantly on its own; this call adds the hint and the extra sum, and when it fails
the worksheet keeps working as before.
"""
import random
import uuid
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db
from app.api.security.rate_limiter import limiter
from app.kids import grade_of
from app.kids import mistakes
from app.kids import worksheet as ws
from app.models.models import SkillAttempt, User

router = APIRouter()

MAX_ITEMS = 20
_MAX_GIVEN_DIGITS = 12


class CheckItem(BaseModel):
    q: str = Field(..., max_length=40)
    given: str = Field(..., max_length=32)
    source: Literal["worksheet", "retry"] = "worksheet"


class CheckRequest(BaseModel):
    items: List[CheckItem] = Field(..., min_length=1, max_length=MAX_ITEMS)


class ErrorOut(BaseModel):
    code: str
    hint: str


class RetryOut(BaseModel):
    q: str
    a: int
    s: str
    easier: bool


class ResultOut(BaseModel):
    q: str
    correct: bool
    skill: str
    skill_label: str
    error: Optional[ErrorOut] = None
    retry: Optional[RetryOut] = None


class CheckResponse(BaseModel):
    results: List[ResultOut]


async def require_learner(current_user: User = Depends(get_current_user)) -> User:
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
                          learner: User = Depends(require_learner)):
    parsed = []
    for item in payload.items:
        sum_ = ws.parse_sum(item.q)
        if sum_ is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"Not a worksheet sum: {item.q!r}")
        parsed.append((item, *sum_))

    skills = {ws.classify(op, a, b) for _, op, a, b in parsed}
    last_wrong = await _last_result_by_skill(db, learner.id, skills)
    rng = random.Random()
    shown = {ws.format_sum(op, a, b) for _, op, a, b in parsed}

    results: List[ResultOut] = []
    for item, op, a, b in parsed:
        q = ws.format_sum(op, a, b)
        skill = ws.classify(op, a, b)
        expected = ws.answer_of(op, a, b)
        given = parse_given(item.given)
        diagnosis = mistakes.diagnose(op, a, b, given)
        correct = diagnosis is None

        retry = None
        if not correct:
            target = ws.easier_skill(skill) if last_wrong.get(skill) else skill
            extra = ws.generate_for_skill(target, rng, avoid=shown)
            shown.add(extra["q"])
            retry = RetryOut(q=extra["q"], a=extra["a"], s=extra["s"], easier=target != skill)

        if given is not None:   # an unreadable entry is not an attempt
            db.add(SkillAttempt(
                user_id=learner.id, skill=skill, question=q, given=given, expected=expected, is_correct=correct,
                error_code=None if correct else diagnosis.code, source=item.source,
            ))
            last_wrong[skill] = not correct

        results.append(ResultOut(
            q=q, correct=correct, skill=skill, skill_label=ws.skill_label(skill),
            error=None if correct else ErrorOut(code=diagnosis.code, hint=diagnosis.hint),
            retry=retry,
        ))
    await db.commit()
    return CheckResponse(results=results)
