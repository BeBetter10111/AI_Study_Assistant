"""Run problem-authoring jobs inside the API process, sequentially (one job at a time) on a background thread.

Why not Celery: with ``LLM_BACKEND=vllm`` the model is embedded right in the API process — a Celery worker would
have to load another copy of the model onto the GPU. Jobs are stored in the ``problem_generation_jobs`` table so status/logs
are not lost; a job in progress when the backend restarts is marked ``failed`` (``recover_interrupted``).

Every LLM call waits for a "slot" within the ``MAX_CONCURRENT_GENERATIONS`` limit shared with chat/quiz/hints, so authoring
problems never takes over the GPU from people who are studying.
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable, Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models.models import Problem, ProblemGenerationJob
from app.practice.authoring.agents import StructuredLLM
from app.practice.authoring.pipeline import PipelineError, ProblemPipeline
from app.practice.judge_client import get_judge_client
from app.practice.problem_io import save_problem

logger = logging.getLogger(__name__)

_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="authoring")
LLM_SLOT_WAIT_S = 600


def _sync_engine():
    from app.worker.tasks import _get_sync_engine

    return _get_sync_engine()


def default_llm() -> StructuredLLM:
    from app.core.concurrency import gate
    from app.core.llm_engine import llm_engine

    def call(prompt, schema, temperature):
        deadline = time.monotonic() + LLM_SLOT_WAIT_S
        lease = gate.try_acquire_llm()
        while lease is None:
            if time.monotonic() > deadline:
                raise RuntimeError("LLM is busy for too long")
            time.sleep(1.0)
            lease = gate.try_acquire_llm()
        try:
            return llm_engine.generate_structured_output(prompt=prompt, schema_class=schema, temperature=temperature)
        finally:
            lease.release()

    return call


def run_job(job_id, *, llm: Optional[StructuredLLM] = None, judge=None,
            engine_factory: Callable = _sync_engine) -> str:
    """Run a job to completion; return the final status. Safe to call directly in tests."""
    with Session(engine_factory()) as session:
        job = session.get(ProblemGenerationJob, job_id)
        if job is None or job.status not in ("queued",):
            return job.status if job else "missing"
        job.status = "running"
        session.commit()

        titles = list(session.execute(select(Problem.title)).scalars())
        pipeline = ProblemPipeline(llm=llm or default_llm(), judge=judge or get_judge_client())
        try:
            result = pipeline.run(job.topic, job.difficulty, avoid_titles=titles)
            problem = save_problem(session, result.spec, result.materialized, status="draft", source="ai",
                                   created_by=job.requested_by, review=result.review)
            job.problem_id = problem.id
            job.status = "succeeded"
            job.log_json = json.dumps(result.log, ensure_ascii=False)
        except Exception as exc:  # noqa: BLE001 - a failed job must be recorded, never crash the thread
            session.rollback()
            job = session.get(ProblemGenerationJob, job_id)
            job.status = "failed"
            job.error = str(exc)[:2000] if isinstance(exc, PipelineError) else f"{type(exc).__name__}: {exc}"[:2000]
            job.log_json = json.dumps(pipeline.last_log, ensure_ascii=False, default=str)
            logger.warning("Problem generation job %s failed: %s", job_id, exc, exc_info=not isinstance(exc, PipelineError))
        job.finished_at = datetime.now(timezone.utc)
        session.commit()
        return job.status


def submit(job_id: uuid.UUID) -> None:
    _executor.submit(run_job, job_id)


async def recover_interrupted(db: AsyncSession) -> int:
    result = await db.execute(
        update(ProblemGenerationJob)
        .where(ProblemGenerationJob.status.in_(("queued", "running")))
        .values(status="failed", error="Interrupted by a backend restart.", finished_at=datetime.now(timezone.utc))
    )
    await db.commit()
    return result.rowcount or 0
