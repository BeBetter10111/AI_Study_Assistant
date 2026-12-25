"""Background AI work of practice tests (blueprint, then paper), run inside the API process.

Like ``app.practice.authoring.jobs``: with ``LLM_BACKEND=vllm`` the model lives in the API process, so the work
cannot go to a Celery worker. The model calls run in a thread (``run_in_threadpool``) and wait for a system-wide LLM
slot, so a teacher's request never takes the GPU from pupils who are studying. The state is in the ``class_exams``
row (``status``, ``job_error``): the web page polls it. A job cut short by a restart is put back
(``recover_interrupted``) and the teacher can start it again.
"""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
import uuid
from typing import Callable, Dict, Optional, Set, Tuple

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.core.database as coredb
from app.models.models import ClassExam, ClassExamAdvice, SchoolClass
from app.school import advice, curriculum, generation, paper
from app.school import blueprint as bp

logger = logging.getLogger(__name__)

_tasks: Set[asyncio.Task] = set()
_llm_factory: Optional[Callable[[], generation.LLM]] = None
# Questions written so far by a running paper job: exam id → (done, total). In memory: the job runs in this process.
_progress: Dict[uuid.UUID, Tuple[int, int]] = {}


def progress_of(exam_id: uuid.UUID) -> Optional[Tuple[int, int]]:
    return _progress.get(exam_id)


def llm() -> generation.LLM:
    if _llm_factory is not None:
        return _llm_factory()
    from app.practice.authoring.jobs import default_llm

    return default_llm()


def set_llm_factory(factory: Optional[Callable[[], generation.LLM]]) -> None:
    """Tests swap in a fake model."""
    global _llm_factory
    _llm_factory = factory


def _start(coro) -> None:
    task = asyncio.get_running_loop().create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def drain() -> None:
    """Wait for every running job (tests)."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)


def settings_of(exam: ClassExam) -> dict:
    try:
        return json.loads(exam.settings_json or "{}")
    except ValueError:
        return {}


def submit_blueprint(exam_id: uuid.UUID) -> None:
    _start(_run_blueprint(exam_id))


def submit_paper(exam_id: uuid.UUID) -> None:
    _start(_run_paper(exam_id))


async def _load(session: AsyncSession, exam_id: uuid.UUID):
    exam = await session.get(ClassExam, exam_id)
    cls = await session.get(SchoolClass, exam.class_id) if exam else None
    return exam, cls


async def _run_blueprint(exam_id: uuid.UUID) -> None:
    async with coredb.async_session() as session:
        exam, cls = await _load(session, exam_id)
        if exam is None or exam.status != "blueprint_pending":
            return
        opts = settings_of(exam)
        scope = curriculum.scope(cls.grade, exam.subject, exam.term)
        notes = json.loads(exam.reject_notes_json or "[]")
        previous = json.loads(exam.blueprint_json) if exam.blueprint_json else None
        subj = curriculum.subject(cls.grade, exam.subject)
        grade, term = cls.grade, exam.term
    try:
        rows, changes = await run_in_threadpool(
            generation.make_blueprint, llm(), grade=grade, subject_title=subj.title, term=term, scope=scope,
            n=int(opts.get("n", 10)), mix=opts.get("mix") or bp.DEFAULT_MIX, notes=notes, previous=previous)
    except Exception as exc:  # noqa: BLE001 - recorded for the teacher; the try is not used up
        message = str(exc) if isinstance(exc, generation.GenerationError) else "AI gặp lỗi khi lập ma trận."
        logger.warning("Blueprint job for exam %s failed: %s", exam_id, exc, exc_info=True)
        async with coredb.async_session() as session:
            exam = await session.get(ClassExam, exam_id)
            if exam is not None and exam.status == "blueprint_pending":
                exam.status = "blueprint_ready" if exam.blueprint_json else "draft"
                exam.job_error = message + " Thầy/cô bấm “Tạo lại” để thử lần nữa (không tính vào số lần)."
                await session.commit()
        return
    async with coredb.async_session() as session:
        exam = await session.get(ClassExam, exam_id)
        if exam is None or exam.status != "blueprint_pending":
            return
        exam.blueprint_json = json.dumps(rows, ensure_ascii=False)
        exam.blueprint_tries = (exam.blueprint_tries or 0) + 1
        exam.status = "blueprint_ready"
        exam.job_error = None
        opts = settings_of(exam)
        opts["blueprint_notes"] = changes
        opts["blueprint_by"] = "ai"
        exam.settings_json = json.dumps(opts, ensure_ascii=False)
        await session.commit()


async def _run_paper(exam_id: uuid.UUID) -> None:
    async with coredb.async_session() as session:
        exam, cls = await _load(session, exam_id)
        if exam is None or exam.status != "generating":
            return
        rows = json.loads(exam.blueprint_json or "[]")
        grade = cls.grade
        subj = curriculum.subject(cls.grade, exam.subject)
        passage = settings_of(exam).get("passage")
    def tell(done: int, total: int) -> None:
        _progress[exam_id] = (done, total)

    try:
        # A new draw each time: "Sinh đề" again gives a different paper.
        items = await run_in_threadpool(generation.make_paper, llm(), grade=grade, subject_title=subj.title,
                                        rows=rows, passage=passage, seed=secrets.randbits(64), progress=tell)
        report = paper.check(items, rows)
    except Exception:  # noqa: BLE001 - recorded for the teacher
        _progress.pop(exam_id, None)
        logger.warning("Paper job for exam %s failed", exam_id, exc_info=True)
        async with coredb.async_session() as session:
            exam = await session.get(ClassExam, exam_id)
            if exam is not None and exam.status == "generating":
                exam.status = "blueprint_approved"
                exam.job_error = "AI gặp lỗi khi sinh đề. Thầy/cô bấm “Sinh đề” để thử lại."
                await session.commit()
        return
    _progress.pop(exam_id, None)
    async with coredb.async_session() as session:
        exam = await session.get(ClassExam, exam_id)
        if exam is None or exam.status != "generating":
            return
        exam.paper_json = json.dumps({"passage": passage, "items": items}, ensure_ascii=False)
        exam.check_json = json.dumps(report, ensure_ascii=False)
        exam.status = "paper_ready"
        exam.job_error = None
        await session.commit()


# --- advice for the teacher (app/school/advice.py) -------------------------------------------------------------------
_advice_task: Optional[asyncio.Task] = None
_advice_wanted = False


def submit_advice() -> None:
    """Have the model word every waiting advice, one pupil at a time (a whole class hands in at once)."""
    global _advice_task, _advice_wanted
    _advice_wanted = True
    loop = asyncio.get_running_loop()
    if _advice_task is None or _advice_task.done() or _advice_task.get_loop() is not loop:
        _advice_task = loop.create_task(_run_advice())
        _tasks.add(_advice_task)
        _advice_task.add_done_callback(_tasks.discard)


async def _run_advice() -> None:
    global _advice_wanted
    while _advice_wanted:
        _advice_wanted = False
        while await _word_next_advice():
            pass


async def _word_next_advice() -> bool:
    async with coredb.async_session() as session:
        row = (await session.execute(select(ClassExamAdvice.id, ClassExamAdvice.facts_json)
                                     .where(ClassExamAdvice.status == "pending")
                                     .order_by(ClassExamAdvice.created_at).limit(1))).first()
    if row is None:
        return False
    text = None
    try:
        facts = json.loads(row.facts_json)
        out = await run_in_threadpool(llm(), advice.prompt(facts), advice.AdviceText, 0.4)
        text = advice.accept(out.get("nhan_xet"), facts)
        if text is None:
            logger.info("Advice %s: the model's text was refused, the rule-based one stays", row.id)
    except Exception as exc:  # noqa: BLE001 - the rule-based text stays
        logger.warning("Advice %s: the model failed: %s", row.id, exc)
    async with coredb.async_session() as session:
        saved = await session.get(ClassExamAdvice, row.id)
        if saved is not None:
            saved.status = "ready"
            if text is not None:
                saved.wording, saved.source = text, "ai"
            await session.commit()
    return True


async def recover_interrupted(db: AsyncSession) -> int:
    """After a restart: put jobs that were running back to the step before, with a note."""
    n = 0
    for status, back_with, back_without in (("blueprint_pending", "blueprint_ready", "draft"),
                                            ("generating", "blueprint_approved", "blueprint_approved")):
        rows = (await db.execute(select(ClassExam).where(ClassExam.status == status))).scalars().all()
        for exam in rows:
            exam.status = back_with if exam.blueprint_json else back_without
            exam.job_error = "Việc tạo bằng AI bị gián đoạn do máy chủ khởi động lại. Thầy/cô hãy thử lại."
            n += 1
    await db.commit()
    if (await db.execute(select(ClassExamAdvice.id).where(ClassExamAdvice.status == "pending").limit(1))).first():
        submit_advice()
    return n


__all__ = ["drain", "recover_interrupted", "set_llm_factory", "submit_advice", "submit_blueprint", "submit_paper"]
