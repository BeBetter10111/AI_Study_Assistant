"""Tiếng Việt practice for school learners. For now: chính tả (app/kids/spelling.py).

``GET  /api/kids/spelling/topics``  the topics the learner's grade has been taught, with their recent accuracy;
``POST /api/kids/spelling/start``   a session: missed words again first, then weak topics, then the rest;
``POST /api/kids/spelling/finish``  marks the answers here (the client's marks are not trusted) and stores each one in
                                    ``skill_attempts`` (skill ``tv_*``, question = item id, given / expected = option
                                    index), so the next session and the parent's skill report see it.
"""
import random
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.api.endpoints.kids_practice import require_learner
from app.api.security.rate_limiter import limiter
from app.kids import grade_of
from app.kids import spelling
from app.models.models import SkillAttempt, User

router = APIRouter()

HISTORY_DAYS = 60
HISTORY_ROWS = 600


class SpellingTopicOut(BaseModel):
    code: str
    title: str
    grade: int
    size: int
    answered: int            # within the last spelling.WINDOW answers of the topic
    accuracy: Optional[int]
    weak: bool


class SpellingItemOut(BaseModel):
    id: str
    topic: str
    text: str                # with one "_" gap
    options: List[str]
    answer: str
    rule: str


class SpellingStartIn(BaseModel):
    topic: Optional[str] = Field(default=None, max_length=32)


class SpellingSessionOut(BaseModel):
    topic: Optional[str]
    title: str
    items: List[SpellingItemOut]


class SpellingAnswerIn(BaseModel):
    id: str = Field(max_length=40)
    given: Optional[str] = Field(default=None, max_length=40)


class SpellingFinishIn(BaseModel):
    answers: List[SpellingAnswerIn] = Field(max_length=spelling.SESSION_SIZE * 2)


class SpellingMissOut(BaseModel):
    id: str
    text: str
    full: str                # the phrase written correctly
    given: Optional[str]
    answer: str
    rule: str


class SpellingResultOut(BaseModel):
    correct: int
    total: int
    message: str
    star: bool
    missed: List[SpellingMissOut]


async def _history(db: AsyncSession, user_id) -> List[tuple]:
    """(skill, item id, is_correct) of the learner's recent spelling answers, newest first."""
    since = datetime.now(timezone.utc) - timedelta(days=HISTORY_DAYS)
    rows = (await db.execute(
        select(SkillAttempt.skill, SkillAttempt.question, SkillAttempt.is_correct)
        .where(SkillAttempt.user_id == user_id, SkillAttempt.skill.in_(list(spelling.TOPICS)),
               SkillAttempt.created_at >= since)
        .order_by(SkillAttempt.created_at.desc())
        .limit(HISTORY_ROWS)
    )).all()
    return [(skill, question, bool(ok)) for skill, question, ok in rows]


@router.get("/spelling/topics", response_model=List[SpellingTopicOut])
async def spelling_topics(db: AsyncSession = Depends(get_db), learner: User = Depends(require_learner)):
    states = spelling.topic_states(await _history(db, learner.id))
    out = []
    for t in spelling.topics_for_grade(grade_of(learner)):
        st = states.get(t.code)
        out.append(SpellingTopicOut(
            code=t.code, title=t.title, grade=t.grade, size=len(t.items), answered=st.answered if st else 0,
            accuracy=st.accuracy if st else None, weak=bool(st and st.weak),
        ))
    return out


@router.post("/spelling/start", response_model=SpellingSessionOut)
@limiter.limit("30/minute")
async def spelling_start(request: Request, payload: SpellingStartIn, db: AsyncSession = Depends(get_db),
                         learner: User = Depends(require_learner)):
    rng = random.Random()
    try:
        items = spelling.build_session(grade_of(learner), payload.topic, await _history(db, learner.id), rng)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found.") from exc
    title = spelling.TOPICS[payload.topic].title if payload.topic else "Trộn các bài"
    return SpellingSessionOut(topic=payload.topic, title=title, items=[SpellingItemOut(
        id=it.id, topic=it.skill, text=it.text, options=spelling.shuffled_options(it, rng), answer=it.answer,
        rule=spelling.rule_for(it.skill),
    ) for it in items])


@router.post("/spelling/finish", response_model=SpellingResultOut)
@limiter.limit("20/minute")
async def spelling_finish(request: Request, payload: SpellingFinishIn, db: AsyncSession = Depends(get_db),
                          learner: User = Depends(require_learner)):
    try:
        marked = spelling.mark((a.id, a.given) for a in payload.answers)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    answered = [m for m in marked if m.given is not None]   # skipped: not an attempt
    for m in answered:
        given = m.item.index_of(m.given)
        db.add(SkillAttempt(
            user_id=learner.id, skill=m.item.skill, question=m.item.id, given=given if given is not None else -1,
            expected=m.item.index_of(m.item.answer), is_correct=m.correct,
            error_code=None if m.correct else spelling.ERROR_CODE, source="spelling",
        ))
    await db.commit()

    correct = sum(m.correct for m in answered)
    missed, seen = [], set()
    for m in marked:
        if not m.correct and m.item.id not in seen:
            seen.add(m.item.id)
            missed.append(SpellingMissOut(id=m.item.id, text=m.item.text, full=m.item.full, given=m.given,
                                          answer=m.item.answer, rule=spelling.rule_for(m.item.skill)))
    total = len(marked)
    return SpellingResultOut(correct=correct, total=total, message=spelling.message(correct, total),
                             star=spelling.earns_star(correct, total), missed=missed)
