"""Tiếng Việt practice for school learners: chính tả (``spelling``, app/kids/spelling.py) and luyện từ và câu
(``words``, app/kids/grammar.py), both run by app/kids/tv_practice.py.

``GET  /api/kids/{bank}/topics``  the topics the learner's grade is taught, with their recent accuracy;
``POST /api/kids/{bank}/start``   a session: missed items again first, then weak topics, then the rest;
``POST /api/kids/{bank}/finish``  marks the answers here (the client's marks are not trusted) and stores each one in
                                  ``skill_attempts`` (skill ``tv_*``, question = item id, given / expected = option
                                  index, -1 for a choice that is not an option), so the next session and the
                                  parent's skill report see it.
"""
import random
from datetime import datetime, timedelta, timezone
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.api.endpoints.kids_practice import require_learner
from app.api.security.rate_limiter import limiter
from app.kids import grade_of
from app.kids import grammar, spelling
from app.kids import tv_practice as tv
from app.models.models import SkillAttempt, User

router = APIRouter()

BANKS = {"spelling": spelling.BANK, "words": grammar.BANK}
BankName = Literal["spelling", "words"]
HISTORY_DAYS = 60
HISTORY_ROWS = 600


class TopicOut(BaseModel):
    code: str
    title: str
    grade: int
    size: int
    answered: int            # within the last tv_practice.WINDOW answers of the topic
    accuracy: Optional[int]
    weak: bool


class ItemOut(BaseModel):
    id: str
    topic: str
    ask: Optional[str]       # the question, when the text alone does not say it
    text: str                # with one "_" gap, or a *marked* word, or neither
    options: List[str]
    answer: str
    rule: str


class StartIn(BaseModel):
    topic: Optional[str] = Field(default=None, max_length=32)


class SessionOut(BaseModel):
    topic: Optional[str]
    title: str
    items: List[ItemOut]


class AnswerIn(BaseModel):
    id: str = Field(max_length=40)
    given: Optional[str] = Field(default=None, max_length=40)


class FinishIn(BaseModel):
    answers: List[AnswerIn] = Field(max_length=tv.SESSION_SIZE * 2)


class MissOut(BaseModel):
    id: str
    text: str
    full: str                # written right: the gap filled, or "text → answer"
    given: Optional[str]
    answer: str
    rule: str


class ResultOut(BaseModel):
    correct: int
    total: int
    message: str
    star: bool
    missed: List[MissOut]


async def _history(db: AsyncSession, user_id, bank: tv.Bank) -> List[tuple]:
    """(skill, item id, is_correct) of the learner's recent answers in this bank, newest first."""
    since = datetime.now(timezone.utc) - timedelta(days=HISTORY_DAYS)
    rows = (await db.execute(
        select(SkillAttempt.skill, SkillAttempt.question, SkillAttempt.is_correct)
        .where(SkillAttempt.user_id == user_id, SkillAttempt.skill.in_(list(bank.topics)),
               SkillAttempt.created_at >= since)
        .order_by(SkillAttempt.created_at.desc())
        .limit(HISTORY_ROWS)
    )).all()
    return [(skill, question, bool(ok)) for skill, question, ok in rows]


@router.get("/{bank_name}/topics", response_model=List[TopicOut])
async def tv_topics(bank_name: BankName, db: AsyncSession = Depends(get_db),
                    learner: User = Depends(require_learner)):
    bank = BANKS[bank_name]
    states = tv.topic_states(await _history(db, learner.id, bank))
    out = []
    for t in bank.topics_for_grade(grade_of(learner)):
        st = states.get(t.code)
        out.append(TopicOut(
            code=t.code, title=t.title, grade=t.grade, size=len(t.items), answered=st.answered if st else 0,
            accuracy=st.accuracy if st else None, weak=bool(st and st.weak),
        ))
    return out


@router.post("/{bank_name}/start", response_model=SessionOut)
@limiter.limit("30/minute")
async def tv_start(request: Request, bank_name: BankName, payload: StartIn, db: AsyncSession = Depends(get_db),
                   learner: User = Depends(require_learner)):
    bank = BANKS[bank_name]
    rng = random.Random()
    try:
        items = bank.build_session(grade_of(learner), payload.topic, await _history(db, learner.id, bank), rng)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found.") from exc
    title = bank.topics[payload.topic].title if payload.topic else "Trộn các bài"
    return SessionOut(topic=payload.topic, title=title, items=[ItemOut(
        id=it.id, topic=it.skill, ask=bank.ask_for(it.skill), text=it.text,
        options=tv.shuffled_options(it, rng), answer=it.answer, rule=bank.rule_for(it.skill),
    ) for it in items])


@router.post("/{bank_name}/finish", response_model=ResultOut)
@limiter.limit("20/minute")
async def tv_finish(request: Request, bank_name: BankName, payload: FinishIn, db: AsyncSession = Depends(get_db),
                    learner: User = Depends(require_learner)):
    bank = BANKS[bank_name]
    try:
        marked = bank.mark((a.id, a.given) for a in payload.answers)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    answered = [m for m in marked if m.given is not None]   # skipped: not an attempt
    for m in answered:
        given = m.item.index_of(m.given)
        db.add(SkillAttempt(
            user_id=learner.id, skill=m.item.skill, question=m.item.id, given=given if given is not None else -1,
            expected=m.item.index_of(m.item.answer), is_correct=m.correct,
            error_code=None if m.correct else bank.error_code, source=bank.name,
        ))
    await db.commit()

    correct = sum(m.correct for m in answered)
    missed, seen = [], set()
    for m in marked:
        if not m.correct and m.item.id not in seen:
            seen.add(m.item.id)
            missed.append(MissOut(id=m.item.id, text=m.item.text, full=m.item.full, given=m.given,
                                  answer=m.item.answer, rule=bank.rule_for(m.item.skill)))
    total = len(marked)
    return ResultOut(correct=correct, total=total, message=bank.message(correct, total),
                     star=bank.earns_star(correct, total), missed=missed)
