"""Viết đoạn văn for school learners (app/kids/writing.py): the child writes, the app gives feedback, never the text.

``GET  /api/kids/writing/prompts`` the tasks up to the learner's grade, with how the last hand-in went;
``POST /api/kids/writing/check``   feedback on a draft: the deterministic checks (what to fix, naming the sentence or
                                   word), one praise and up to three questions that help the child add ideas (the LLM,
                                   or the task's guiding questions when it is down or busy). Nothing is stored.
``POST /api/kids/writing/done``    the child hands the paragraph in: the checks again, one ``skill_attempts`` row per
                                   check (skill ``tv_write_*``, question = task id, given = issues found, expected 0),
                                   so the parent's skill report sees them, and a star when every check passes. The text
                                   itself is not stored.

The child's text goes through the child-mode safety screen first: words about self-harm or abuse get the caring
reply (and no feedback on the writing), personal details get a reminder and no model call. As in the chat, the
parent gets an alert (category only); checking the same draft again does not repeat it for ``ALERT_REPEAT_AFTER``.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from asa_common import moderation
from asa_common.concurrency import gate
from asa_common.education import grade_of
from asa_common.llm_engine import llm_engine
from asa_common.principal import Principal
from asa_common.rate_limiter import limiter
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.api.endpoints.kids_practice import require_learner
from app.kids import family as kid_family
from app.kids import writing as wr
from app.models import SkillAttempt

logger = logging.getLogger(__name__)
router = APIRouter()

HISTORY_DAYS = 60
HISTORY_ROWS = 400
MAX_TOKENS = 260
ALERT_REPEAT_AFTER = timedelta(minutes=30)
_SERIOUS = {"self_harm", "abuse", "sexual", "dangerous"}   # no feedback on the writing, only the safety reply


class WritingPromptOut(BaseModel):
    id: str
    title: str
    grade: int
    task: str
    ideas: List[str]
    min_sentences: int
    max_sentences: int
    last_passed: Optional[int]     # checks passed at the latest hand-in; None if never handed in
    checks: int


class WritingIn(BaseModel):
    prompt: str = Field(max_length=40)
    text: str = Field(min_length=1, max_length=wr.MAX_CHARS)


class CheckOut(BaseModel):
    code: str
    title: str
    ok: bool
    notes: List[str]
    tip: str


class FeedbackOut(BaseModel):
    sentences: int
    words: int
    passed: int
    checks: List[CheckOut]
    praise: Optional[str]
    questions: List[str]
    ai: bool                       # the praise and questions come from the model (else from the task)
    safety: Optional[str]          # a safety reply or reminder to show instead of / above the feedback


class DoneOut(BaseModel):
    sentences: int
    passed: int
    total: int
    checks: List[CheckOut]
    message: str
    star: bool
    safety: Optional[str]


def _prompt_for(learner: Principal, prompt_id: str) -> wr.Prompt:
    allowed = {p.id: p for p in wr.prompts_for_grade(grade_of(learner))}
    prompt = allowed.get(prompt_id)
    if prompt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Writing task not found.")
    return prompt


def _checks_out(rv: wr.Review) -> List[CheckOut]:
    return [CheckOut(code=c.code, title=c.title, ok=c.ok, notes=list(c.notes), tip=c.tip) for c in rv.checks]


async def _screen(text: str, learner: Principal) -> Optional[moderation.ModerationResult]:
    flagged = moderation.check_input(text)
    if flagged is not None:   # category only: the child's words are never logged
        logger.warning("Child-safety event: %s (writing) user=%s", flagged.category, learner.id)
        await kid_family.record_safety(learner, flagged.category, ALERT_REPEAT_AFTER)
    return flagged


def _ask_model(prompt: wr.Prompt, text: str, grade: int) -> Tuple[Optional[str], List[str]]:
    """(praise, questions) from the model, safety-checked; (None, []) when it is down or says nothing usable.
    Blocking: run in a thread, holding an LLM slot."""
    try:
        raw = llm_engine.generate_rag_response_strict(
            wr.user_prompt(prompt, text), wr.system_prompt(grade), temperature=0.4, max_tokens=MAX_TOKENS,
        )
    except Exception:  # noqa: BLE001 - the task's own questions still help
        logger.info("Writing feedback: model unavailable, using the task's questions.")
        return None, []
    check = moderation.check_output(raw, text)
    if check.unsafe:
        return None, []
    answer = moderation.strip_cjk(check.answer) if check.has_cjk else check.answer
    return wr.parse_ideas(answer, text)


@router.get("/writing/prompts", response_model=List[WritingPromptOut])
async def writing_prompts(db: AsyncSession = Depends(get_db), learner: Principal = Depends(require_learner)):
    since = datetime.now(timezone.utc) - timedelta(days=HISTORY_DAYS)
    rows = (await db.execute(
        select(SkillAttempt.question, SkillAttempt.is_correct)
        .where(SkillAttempt.user_id == learner.id, SkillAttempt.skill.in_(wr.CHECK_CODES),
               SkillAttempt.created_at >= since)
        .order_by(SkillAttempt.created_at.desc())
        .limit(HISTORY_ROWS)
    )).all()
    latest: Dict[str, List[bool]] = {}
    for question, ok in rows:   # newest first: the first len(CHECK_CODES) rows of a task are its latest hand-in
        seen = latest.setdefault(question, [])
        if len(seen) < len(wr.CHECK_CODES):
            seen.append(bool(ok))
    return [WritingPromptOut(
        id=p.id, title=p.title, grade=p.grade, task=p.task, ideas=list(p.ideas), min_sentences=p.min_sentences,
        max_sentences=p.max_sentences, checks=len(wr.CHECK_CODES),
        last_passed=sum(latest[p.id]) if p.id in latest else None,
    ) for p in wr.prompts_for_grade(grade_of(learner))]


@router.post("/writing/check", response_model=FeedbackOut)
@limiter.limit("10/minute")
async def writing_check(request: Request, payload: WritingIn, learner: Principal = Depends(require_learner)):
    prompt = _prompt_for(learner, payload.prompt)
    flagged = await _screen(payload.text, learner)
    if flagged is not None and flagged.category in _SERIOUS:
        return FeedbackOut(sentences=0, words=0, passed=0, checks=[], praise=None, questions=[], ai=False,
                           safety=flagged.reply)

    rv = wr.review(prompt, payload.text)
    praise, questions, ai = None, [], False
    if flagged is None and wr.ready_for_ideas(prompt, rv):
        lease = gate.try_acquire_llm()
        if lease is not None:          # busy: the task's questions instead of a 429
            try:
                praise, questions = await run_in_threadpool(_ask_model, prompt, payload.text, grade_of(learner))
            finally:
                lease.release()
        ai = bool(praise or questions)
    if wr.ready_for_ideas(prompt, rv):
        fb_praise, fb_questions = wr.fallback_ideas(prompt, rv)
        praise = praise or fb_praise
        questions = questions or fb_questions
    else:
        questions = list(prompt.ideas[:wr.MAX_QUESTIONS])

    return FeedbackOut(sentences=rv.sentences, words=rv.words, passed=rv.passed, checks=_checks_out(rv),
                       praise=praise, questions=questions, ai=ai, safety=flagged.reply if flagged else None)


@router.post("/writing/done", response_model=DoneOut)
@limiter.limit("10/minute")
async def writing_done(request: Request, payload: WritingIn, db: AsyncSession = Depends(get_db),
                       learner: Principal = Depends(require_learner)):
    prompt = _prompt_for(learner, payload.prompt)
    flagged = await _screen(payload.text, learner)
    if flagged is not None and flagged.category in _SERIOUS:
        return DoneOut(sentences=0, passed=0, total=0, checks=[], message="", star=False, safety=flagged.reply)

    rv = wr.review(prompt, payload.text)
    if rv.sentences == 0:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Nothing written yet.")
    for c in rv.checks:
        db.add(SkillAttempt(
            user_id=learner.id, skill=c.code, question=prompt.id, given=len(c.notes), expected=0, is_correct=c.ok,
            error_code=None if c.ok else wr.ERROR_CODE, source="writing",
        ))
    star = wr.earns_star(prompt, rv)
    if star:
        await kid_family.add_stars(db, learner.id)
    await db.commit()
    return DoneOut(sentences=rv.sentences, passed=rv.passed, total=len(rv.checks), checks=_checks_out(rv),
                   message=wr.message(prompt, rv), star=star,
                   safety=flagged.reply if flagged else None)
