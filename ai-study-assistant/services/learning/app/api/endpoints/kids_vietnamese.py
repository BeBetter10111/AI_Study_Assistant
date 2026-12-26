"""Tiếng Việt practice for school learners: học vần (``phonics``, lớp 1, app/kids/phonics.py), chính tả (``spelling``, app/kids/spelling.py) and luyện từ và câu
(``words``, app/kids/grammar.py), both run by app/kids/tv_practice.py, and đọc hiểu (``reading``,
app/kids/reading.py): a passage with its questions, marked and stored the same way. Toán lớp 1 by choosing
(``math``: đếm, so sánh, tách / gộp số, hình, xem giờ… app/kids/math1.py) runs on the same engine, so it is served
here too, and so does Tiếng Anh (``english``: hear a word, pick its picture — app/kids/english.py), with

``GET  /api/kids/english/words``    the words of the topics the learner is taught, as picture cards (Học từ).

``GET  /api/kids/reading/passages`` the passages up to the learner's grade, with the last result of each;
``POST /api/kids/reading/start``    one passage (the one asked for, or the next one to read) with its questions;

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

from asa_common.education import grade_of
from asa_common.principal import Principal
from asa_common.rate_limiter import limiter
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.api.endpoints.kids_practice import require_learner
from app.config import settings
from app.kids import elo, english, grammar, math1, phonics, reading, spelling
from app.kids import family as kid_family
from app.kids import tv_practice as tv
from app.models import SkillAttempt

router = APIRouter()

BANKS = {"english": english.BANK, "math": math1.BANK, "phonics": phonics.BANK, "spelling": spelling.BANK, "words": grammar.BANK, "reading": reading.BANK}
BankName = Literal["english", "math", "phonics", "spelling", "words"]            # topic-based sessions
AnyBank = Literal["english", "math", "phonics", "spelling", "words", "reading"]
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
    say: Optional[str] = None     # to read aloud with the item (a child who cannot read yet), if any
    listen: bool = False          # the text is only heard: show its picture, not its words
    meaning: Optional[str] = None # Tiếng Anh: the word's meaning in Vietnamese


class PassageOut(BaseModel):
    id: str
    title: str
    grade: int
    questions: int
    last_correct: Optional[int]   # of the latest reading of the passage; None if never read
    last_total: Optional[int]


class ReadingItemOut(ItemOut):
    evidence: Optional[str]       # the sentence of the passage that answers it, for a detail question


class ReadingStartIn(BaseModel):
    passage: Optional[str] = Field(default=None, max_length=40)


class ReadingOut(BaseModel):
    id: str
    title: str
    grade: int
    text: str
    items: List[ReadingItemOut]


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


def _latest_results(history: List[tuple]) -> dict:
    """passage id -> (correct, answered) over its latest reading (the answers stored together, newest first)."""
    out, open_pid, seen = {}, None, set()
    for _, item_id, ok in history:
        pid = item_id.split(":", 1)[0]
        if pid in out and pid != open_pid:
            continue
        if pid != open_pid:
            open_pid, seen = pid, set()
            out[pid] = [0, 0]
        if item_id in seen:      # a question met again: an older reading has started
            open_pid = None
            continue
        seen.add(item_id)
        out[pid][0] += ok
        out[pid][1] += 1
    return out


@router.get("/reading/passages", response_model=List[PassageOut])
async def reading_passages(db: AsyncSession = Depends(get_db), learner: Principal = Depends(require_learner)):
    latest = _latest_results(await _history(db, learner.id, reading.BANK))
    return [PassageOut(id=p.id, title=p.title, grade=p.grade, questions=len(p.questions),
                       last_correct=latest.get(p.id, (None, None))[0], last_total=latest.get(p.id, (None, None))[1])
            for p in reading.passages_for_grade(grade_of(learner))]


@router.post("/reading/start", response_model=ReadingOut)
@limiter.limit("30/minute")
async def reading_start(request: Request, payload: ReadingStartIn, db: AsyncSession = Depends(get_db),
                        learner: Principal = Depends(require_learner)):
    allowed = {p.id: p for p in reading.passages_for_grade(grade_of(learner))}
    if payload.passage is not None:
        passage = allowed.get(payload.passage)
        if passage is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Passage not found.")
    else:
        passage = reading.choose(grade_of(learner), await _history(db, learner.id, reading.BANK))
    rng = random.Random()
    return ReadingOut(id=passage.id, title=passage.title, grade=passage.grade, text=passage.text, items=[
        ReadingItemOut(id=q.id, topic=q.skill, ask=None, text=q.text, options=tv.shuffled_options(q, rng),
                       answer=q.answer, rule=reading.BANK.rule_for(q.skill), evidence=ev)
        for q, ev in zip(passage.questions, passage.evidence)])


class WordOut(BaseModel):
    word: str
    picture: str
    meaning: str


class WordTopicOut(BaseModel):
    code: str
    title: str
    words: List[WordOut]


@router.get("/english/words", response_model=List[WordTopicOut])
async def english_words(learner: Principal = Depends(require_learner)):
    return [WordTopicOut(code=t.code, title=t.title,
                         words=[WordOut(word=w.word, picture=w.picture, meaning=w.meaning) for w in t.words])
            for t in english.word_topics_for_grade(grade_of(learner))]


@router.get("/{bank_name}/topics", response_model=List[TopicOut])
async def tv_topics(bank_name: BankName, db: AsyncSession = Depends(get_db),
                    learner: Principal = Depends(require_learner)):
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
                   learner: Principal = Depends(require_learner)):
    bank = BANKS[bank_name]
    rng = random.Random()
    grade = grade_of(learner)
    history = await _history(db, learner.id, bank)
    pool = [it for t in bank.topics_for_grade(grade) if payload.topic in (None, t.code) for it in t.items]
    draw_rng = rng if settings.kid_thompson_enabled else None
    predict = await elo.predictor(db, learner.id, bank.name, pool, draw_rng) if pool else None
    try:
        items = bank.build_session(grade, payload.topic, history, rng, predict=predict)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found.") from exc
    title = bank.topics[payload.topic].title if payload.topic else "Trộn các bài"
    return SessionOut(topic=payload.topic, title=title, items=[ItemOut(
        id=it.id, topic=it.skill, ask=bank.ask_for(it.skill), text=it.text,
        options=tv.shuffled_options(it, rng), answer=it.answer, rule=bank.rule_for_item(it),
        say=bank.say_for(it), listen=bank.listen_for(it.skill), meaning=bank.meaning_for(it),
    ) for it in items])


@router.post("/{bank_name}/finish", response_model=ResultOut)
@limiter.limit("20/minute")
async def tv_finish(request: Request, bank_name: AnyBank, payload: FinishIn, db: AsyncSession = Depends(get_db),
                    learner: Principal = Depends(require_learner)):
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
    star = bank.earns_star(sum(m.correct for m in answered), len(marked))
    if star:
        await kid_family.add_stars(db, learner.id)
    await db.commit()
    await elo.record(db, learner.id, bank.name, [(m.item.skill, m.item.id, m.correct) for m in answered])

    correct = sum(m.correct for m in answered)
    missed, seen = [], set()
    for m in marked:
        if not m.correct and m.item.id not in seen:
            seen.add(m.item.id)
            missed.append(MissOut(id=m.item.id, text=m.item.text, full=m.item.full, given=m.given,
                                  answer=m.item.answer, rule=bank.rule_for_item(m.item)))
    total = len(marked)
    return ResultOut(correct=correct, total=total, message=bank.message(correct, total),
                     star=star, missed=missed)
