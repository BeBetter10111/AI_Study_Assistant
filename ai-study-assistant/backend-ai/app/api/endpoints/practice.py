"""Practice room — API for members.

    GET  /problems                         published problems + my status
    GET  /problems/{slug}                  problem, sample cases, status, last submitted code
    POST /problems/{slug}/submissions      submit -> 202 (judged in the background on the `practice` queue)
    GET  /problems/{slug}/submissions      submission history for this problem
    GET  /submissions/{id}                 result, free diagnosis, opened hints, reward
    POST /submissions/{id}/hints           open hint level N (SSE: steps -> result)
    GET  /me/stats · /me/level · /badges   streak, level (RL) + suggested next problem, badges
    WS   /ws                               realtime events (send {"token": ...} as the first message)
"""

import asyncio
import json
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import InvalidToken, get_current_user, get_db, is_admin, user_from_token
from app.api.security.rate_limiter import limiter
from app.config import settings
from app.core import database as coredb
from app.core.concurrency import gate
from app.core.streaming import HEARTBEAT, SSE_KEEPALIVE, Done, run_with_heartbeat
from app.document_index import client as index_client
from app.models.models import (
    HintRequest,
    Problem,
    ProblemTest,
    Submission,
    User,
    UserBadge,
    UserProblemSolve,
)
from app.practice import events, gamification, hints, materials
from app.practice import level as practice_level
from app.practice.checker import VERDICT_LABELS

logger = logging.getLogger(__name__)
router = APIRouter()

PENDING = ("queued", "running")
PENDING_WINDOW_S = 300
NO_HINT_VERDICTS = ("AC", "SE")


# ------------------------------------------------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------------------------------------------------

def _topics(problem: Problem) -> List[str]:
    return [t for t in (problem.topics or "").split(",") if t]


def _loads(raw: Optional[str], default: Any = None) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


async def _visible_problem(db: AsyncSession, slug: str, user: User) -> Problem:
    problem = (await db.execute(select(Problem).where(Problem.slug == slug))).scalar_one_or_none()
    # Drafts are visible to the board only (so they can test them before publishing).
    if problem is None or (problem.status != "published" and not is_admin(user)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Problem not found.")
    return problem


async def _owned_submission(db: AsyncSession, submission_id: str, user: User) -> Submission:
    try:
        sid = uuid.UUID(submission_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid submission id.") from exc
    sub = await db.get(Submission, sid)
    if sub is None or sub.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")
    return sub


async def _max_hint_level(db: AsyncSession, user_id, problem_id) -> int:
    value = (await db.execute(
        select(func.max(HintRequest.level)).where(HintRequest.user_id == user_id, HintRequest.problem_id == problem_id)
    )).scalar()
    return int(value or 0)


def enqueue_judge(submission_id: str) -> None:
    """Push the judging job onto the `practice` queue. Split out as a function so tests can replace it."""
    from app.worker.practice_tasks import task_judge_submission

    task_judge_submission.apply_async(args=[submission_id], queue=settings.practice_queue)


# ------------------------------------------------------------------------------------------------------------
# Problems
# ------------------------------------------------------------------------------------------------------------

class ProblemItem(BaseModel):
    slug: str
    title: str
    difficulty: str
    topics: List[str]
    my_status: str            # solved | attempted | new
    solvers: int


@router.get("/problems", response_model=List[ProblemItem])
async def list_problems(
    difficulty: Optional[str] = Query(default=None, pattern=r"^(easy|medium|hard)$"),
    topic: Optional[str] = Query(default=None, max_length=40),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(Problem).where(Problem.status == "published")
    if difficulty:
        query = query.where(Problem.difficulty == difficulty)
    problems = (await db.execute(query.order_by(Problem.published_at, Problem.title))).scalars().all()
    if topic:
        problems = [p for p in problems if topic.lower() in _topics(p)]

    solved = set((await db.execute(
        select(UserProblemSolve.problem_id).where(UserProblemSolve.user_id == current_user.id))).scalars())
    attempted = set((await db.execute(
        select(Submission.problem_id).where(Submission.user_id == current_user.id).distinct())).scalars())
    solver_counts = dict((await db.execute(
        select(UserProblemSolve.problem_id, func.count()).group_by(UserProblemSolve.problem_id))).all())
    order = {"easy": 0, "medium": 1, "hard": 2}
    problems.sort(key=lambda p: (order.get(p.difficulty, 3), p.published_at or p.created_at, p.title))
    return [
        ProblemItem(slug=p.slug, title=p.title, difficulty=p.difficulty, topics=_topics(p),
                    my_status="solved" if p.id in solved else "attempted" if p.id in attempted else "new",
                    solvers=int(solver_counts.get(p.id, 0)))
        for p in problems
    ]


class Sample(BaseModel):
    input: str
    output: str


class ProblemDetail(BaseModel):
    slug: str
    title: str
    difficulty: str
    topics: List[str]
    statement_md: str
    input_format: str
    output_format: str
    constraints_md: str
    time_limit_ms: int
    memory_mb: int
    status: str
    samples: List[Sample]
    solved: bool
    hints_used: int
    last_code: Optional[str] = None
    level: str             # the learner's current practice level (RL), to compare with this problem


@router.get("/problems/{slug}", response_model=ProblemDetail)
async def get_problem(slug: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    problem = await _visible_problem(db, slug, current_user)
    samples = (await db.execute(
        select(ProblemTest).where(ProblemTest.problem_id == problem.id, ProblemTest.is_sample.is_(True))
        .order_by(ProblemTest.idx))).scalars().all()
    solved = await db.get(UserProblemSolve, (current_user.id, problem.id)) is not None
    hints_used = await _max_hint_level(db, current_user.id, problem.id)
    last_code = (await db.execute(
        select(Submission.code).where(Submission.user_id == current_user.id, Submission.problem_id == problem.id)
        .order_by(Submission.created_at.desc()).limit(1))).scalar_one_or_none()
    return ProblemDetail(
        slug=problem.slug, title=problem.title, difficulty=problem.difficulty, topics=_topics(problem),
        statement_md=problem.statement_md, input_format=problem.input_format, output_format=problem.output_format,
        constraints_md=problem.constraints_md, time_limit_ms=problem.time_limit_ms, memory_mb=problem.memory_mb,
        status=problem.status, samples=[Sample(input=s.input, output=s.expected_output) for s in samples],
        solved=solved, hints_used=hints_used, last_code=last_code,
        level=(await practice_level.current_level(db, current_user.id))["level"],
    )


# ------------------------------------------------------------------------------------------------------------
# Submissions
# ------------------------------------------------------------------------------------------------------------

class SubmitRequest(BaseModel):
    code: str = Field(min_length=1)
    language: str = Field(default="python", pattern=r"^python$")


class SubmitResponse(BaseModel):
    submission_id: str
    status: str


@router.post("/problems/{slug}/submissions", response_model=SubmitResponse, status_code=status.HTTP_202_ACCEPTED)
@limiter.limit("12/minute")
async def submit(request: Request, slug: str, payload: SubmitRequest, db: AsyncSession = Depends(get_db),
                 current_user: User = Depends(get_current_user)):
    if not payload.code.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Code cannot be empty.")
    if len(payload.code.encode("utf-8")) > settings.practice_max_code_bytes:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail=f"Code is larger than {settings.practice_max_code_bytes // 1024} KB.")
    problem = await _visible_problem(db, slug, current_user)
    # Only recent pending submissions count: one stuck in "queued" (worker crashed) must not block the user forever.
    since = datetime.now(timezone.utc) - timedelta(seconds=PENDING_WINDOW_S)
    pending = (await db.execute(
        select(func.count()).select_from(Submission)
        .where(Submission.user_id == current_user.id, Submission.status.in_(PENDING),
               Submission.created_at >= since))).scalar() or 0
    if pending >= settings.practice_max_pending_submissions:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, headers={"Retry-After": "3"},
                            detail="You already have a submission waiting to be judged. Wait for the result before submitting again.")

    sub = Submission(user_id=current_user.id, problem_id=problem.id, language=payload.language, code=payload.code)
    db.add(sub)
    await db.commit()
    try:
        enqueue_judge(str(sub.id))
    except Exception as exc:  # noqa: BLE001 - broker down: do not leave a submission queued forever
        logger.error("Could not enqueue submission %s: %s", sub.id, exc)
        sub.status, sub.verdict = "error", "SE"
        await db.commit()
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="The judging system is temporarily not accepting submissions. Please try again later.") from exc
    return SubmitResponse(submission_id=str(sub.id), status=sub.status)


class SubmissionItem(BaseModel):
    id: str
    status: str
    verdict: Optional[str]
    passed: int
    total: int
    time_ms: Optional[int]
    created_at: Optional[str]


@router.get("/problems/{slug}/submissions", response_model=List[SubmissionItem])
async def my_submissions(slug: str, db: AsyncSession = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    problem = await _visible_problem(db, slug, current_user)
    rows = (await db.execute(
        select(Submission).where(Submission.user_id == current_user.id, Submission.problem_id == problem.id)
        .order_by(Submission.created_at.desc()).limit(20))).scalars().all()
    return [SubmissionItem(id=str(s.id), status=s.status, verdict=s.verdict, passed=s.passed, total=s.total,
                           time_ms=s.time_ms, created_at=s.created_at.isoformat() if s.created_at else None)
            for s in rows]


def _free_diagnosis(diagnosis: Optional[Dict]) -> Optional[Dict]:
    """The free-to-view part of the diagnosis: summary + type of failing test. The error line / counterexample sits behind the hint levels."""
    if not diagnosis:
        return None
    return {"category": diagnosis.get("category"), "headline": diagnosis.get("headline"),
            "failed_tags": diagnosis.get("failed_tags") or {}}


async def _read_hint(hint: HintRequest, diagnosis: Dict) -> dict:
    content, source = hint.content, hint.source
    if index_client.scoped_reads_enabled() and hint.level <= 2:
        sources = hint.index_sources or {}
        if sources:
            current = await index_client.published(hint.user_id, policy="owner", candidates=sources)
            stale = current != sources
        else:
            stale = materials.CITATION_HEADING in content
        if stale:
            content, source = hints.template_hint(diagnosis, hint.level), "template"
    return {"level": hint.level, "name": hints.LEVEL_NAMES.get(hint.level, ""), "content": content, "source": source}


@router.get("/submissions/{submission_id}")
async def get_submission(submission_id: str, db: AsyncSession = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    sub = await _owned_submission(db, submission_id, current_user)
    problem = await db.get(Problem, sub.problem_id)
    results = _loads(sub.results_json, {}) or {}
    unlocked = (await db.execute(
        select(HintRequest).where(HintRequest.submission_id == sub.id).order_by(HintRequest.level))).scalars().all()
    problem_level = await _max_hint_level(db, current_user.id, sub.problem_id)
    sub_level = max((h.level for h in unlocked), default=0)
    can_hint = sub.status == "done" and sub.verdict not in NO_HINT_VERDICTS
    diagnosis = _loads(sub.diagnosis_json, {}) or {}
    return {
        "id": str(sub.id),
        "problem": {"slug": problem.slug, "title": problem.title} if problem else None,
        "language": sub.language,
        "code": sub.code,
        "status": sub.status,
        "verdict": sub.verdict,
        "verdict_label": VERDICT_LABELS.get(sub.verdict or "", ""),
        "passed": sub.passed,
        "total": sub.total,
        "time_ms": sub.time_ms,
        "memory_kb": sub.memory_kb,
        "tests": results.get("tests", []),
        "compile_message": results.get("compile_message") or "",
        "compile_line": results.get("compile_line"),
        "diagnosis": _free_diagnosis(_loads(sub.diagnosis_json)),
        "reward": _loads(sub.reward_json),
        "hints": [await _read_hint(hint, diagnosis) for hint in unlocked],
        "next_hint_level": (min(hints.MAX_LEVEL, max(problem_level, sub_level) + 1)
                            if can_hint and sub_level < hints.MAX_LEVEL else None),
        "created_at": sub.created_at.isoformat() if sub.created_at else None,
    }


# ------------------------------------------------------------------------------------------------------------
# Hints (SSE)
# ------------------------------------------------------------------------------------------------------------

class HintRequestBody(BaseModel):
    level: int = Field(ge=1, le=hints.MAX_LEVEL)


def _sse(payload: Dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _llm_call(prompt: str, system_prompt: str) -> str:
    from app.core.llm_engine import llm_engine

    return llm_engine.generate_rag_response_strict(prompt, system_prompt, temperature=0.3,
                                                   max_tokens=settings.practice_hint_max_tokens)


@router.post("/submissions/{submission_id}/hints")
@limiter.limit("20/minute")
async def request_hint(request: Request, submission_id: str, payload: HintRequestBody,
                       db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    sub = await _owned_submission(db, submission_id, current_user)
    if sub.status != "done" or sub.verdict in NO_HINT_VERDICTS:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Hints are available for failed submissions.")
    level = payload.level
    existing = (await db.execute(
        select(HintRequest).where(HintRequest.submission_id == sub.id, HintRequest.level == level))
    ).scalar_one_or_none()
    problem = await db.get(Problem, sub.problem_id)
    if existing is None:
        sub_level = (await db.execute(
            select(func.max(HintRequest.level)).where(HintRequest.submission_id == sub.id))).scalar() or 0
        allowed = max(await _max_hint_level(db, current_user.id, sub.problem_id), int(sub_level)) + 1
        if level > allowed:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail=f"Open hint level {allowed} first.")

    diagnosis = _loads(sub.diagnosis_json, {}) or {}
    previous = []
    if existing is None:
        prior = (await db.scalars(
            select(HintRequest).where(HintRequest.submission_id == sub.id, HintRequest.level < level)
            .order_by(HintRequest.level)
        )).all()
        previous = [(await _read_hint(hint, diagnosis))["content"] for hint in prior]
    heartbeat_s = settings.sse_heartbeat_s if settings.sse_heartbeat_s > 0 else None
    user_id, problem_id = current_user.id, sub.problem_id

    async def events_stream():
        def step(step_id: str, label: str, state: str, detail: Optional[str] = None, ms: Optional[int] = None):
            return _sse({"type": "step", "id": step_id, "label": label, "status": state, "detail": detail, "ms": ms})

        async def result(hint: HintRequest) -> str:
            return _sse({"type": "result", "data": await _read_hint(hint, diagnosis)})

        if existing is not None:
            yield await result(existing)
            return
        yield step("diagnose", "Read the judging result", "done", diagnosis.get("headline"), 0)

        # RAG: passages of the learner's own course documents about the concept behind the mistake (levels 1-2).
        found: List[Dict] = []
        if level <= 2 and settings.practice_material_hints:
            started_m = time.perf_counter()
            yield step("material", "Search your documents", "running")
            try:
                query = materials.build_query(problem.title, problem.topics, diagnosis)
                raw = await materials.search_materials(user_id, query)
                if raw:
                    async with coredb.async_session() as session:
                        found = await materials.attach_filenames(session, user_id, raw)
            except Exception:  # noqa: BLE001 - a hint never fails because of the material search
                logger.warning("Material lookup failed", exc_info=True)
            yield step("material", "Search your documents", "done",
                       f"{len(found)} relevant passages" if found else "No sufficiently relevant passages",
                       round((time.perf_counter() - started_m) * 1000))

        lease = gate.try_acquire_llm() if settings.practice_llm_hints else None
        started = time.perf_counter()
        yield step("write", "Write the hint", "running")
        try:
            produced = None
            async for item in run_with_heartbeat(
                hints.produce_hint,
                problem_title=problem.title, statement=problem.statement_md,
                reference_solution=problem.reference_solution, code=sub.code, diagnosis=diagnosis, level=level,
                previous_hints=previous, llm=_llm_call if lease is not None else None, materials=found,
                interval=heartbeat_s,
            ):
                if item is HEARTBEAT:
                    yield SSE_KEEPALIVE
                elif isinstance(item, Done):
                    produced = item.value
        except Exception as exc:  # noqa: BLE001
            logger.exception("Hint generation failed")
            yield _sse({"type": "error", "detail": f"Couldn't create the hint: {exc}"})
            return
        finally:
            if lease is not None:
                lease.release()
        ms = round((time.perf_counter() - started) * 1000)
        source_label = "AI-phrased from the judging result" if produced.source == "llm" else "Pre-written hint for this error type"
        yield step("write", "Write the hint", "done", source_label, ms)
        guard_detail = "Does not reveal the solution" if produced.source == "llm" else (
            f"AI version blocked ({produced.guard_reason}), using a pre-written hint" if produced.guard_reason
            else "Using a pre-written hint")
        yield step("check", "Check the hint", "done", guard_detail, 0)

        async with coredb.async_session() as session:
            hint = HintRequest(submission_id=sub.id, user_id=user_id, problem_id=problem_id, level=level,
                               content=produced.content, source=produced.source,
                               index_sources=index_client.source_revisions(found))
            session.add(hint)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                hint = (await session.execute(select(HintRequest).where(
                    HintRequest.submission_id == sub.id, HintRequest.level == level))).scalar_one()
        yield await result(hint)

    return StreamingResponse(events_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ------------------------------------------------------------------------------------------------------------
# Stats, RL level, badges
# ------------------------------------------------------------------------------------------------------------

@router.get("/me/stats")
async def my_stats(db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    stats = await gamification.get_stats(db, current_user.id)
    return {**stats, "level": await practice_level.current_level(db, current_user.id)}


@router.get("/me/level")
async def my_level(db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Coding level adjusted by RL + the next problem to try for that level."""
    info = await practice_level.current_level(db, current_user.id)
    return {**info, "recommended": await practice_level.recommend(db, current_user.id, info["level"])}


@router.get("/badges")
async def badge_catalog(db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    earned = dict((await db.execute(
        select(UserBadge.code, UserBadge.awarded_at).where(UserBadge.user_id == current_user.id))).all())
    return [{"code": code, **meta, "earned": code in earned,
             "awarded_at": earned[code].isoformat() if earned.get(code) else None}
            for code, meta in gamification.BADGES.items()]


# ------------------------------------------------------------------------------------------------------------
# WebSocket: live verdicts
# ------------------------------------------------------------------------------------------------------------

WS_AUTH_TIMEOUT_S = 10


@router.websocket("/ws")
async def practice_ws(websocket: WebSocket):
    """Authenticate with the first message ``{"token": "<JWT>"}`` (the token is not put in the URL => it doesn't leak into logs)."""
    await websocket.accept()
    try:
        first = await asyncio.wait_for(websocket.receive_json(), timeout=WS_AUTH_TIMEOUT_S)
        async with coredb.async_session() as session:
            user = await user_from_token(str((first or {}).get("token", "")), session)
    except (asyncio.TimeoutError, InvalidToken, ValueError, WebSocketDisconnect, AttributeError):
        await _close_quietly(websocket, 4401)
        return
    except Exception:  # noqa: BLE001 - e.g. database unavailable: close cleanly, the client falls back to polling
        logger.warning("practice websocket auth failed", exc_info=True)
        await _close_quietly(websocket, 1011)
        return

    import redis.asyncio as aioredis

    client = aioredis.from_url(settings.redis_url)
    pubsub = client.pubsub()
    try:
        await pubsub.subscribe(events.channel_for(user.id))
        await websocket.send_json({"type": "ready"})

        async def pump():
            async for message in pubsub.listen():
                if message.get("type") == "message":
                    data = message["data"]
                    await websocket.send_text(data.decode() if isinstance(data, bytes) else data)

        async def drain():
            while True:
                msg = await websocket.receive_text()  # pings from the client; raises on disconnect
                if msg == "ping":
                    await websocket.send_json({"type": "pong"})

        tasks = [asyncio.create_task(pump()), asyncio.create_task(drain())]
        _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
    except Exception:  # noqa: BLE001 - Redis down / client gone: the frontend falls back to polling
        logger.debug("practice websocket closed", exc_info=True)
    finally:
        try:
            await pubsub.unsubscribe()
            await pubsub.aclose()
            await client.aclose()
        except Exception:  # noqa: BLE001
            pass
        await _close_quietly(websocket, 1000)


async def _close_quietly(websocket: WebSocket, code: int) -> None:
    try:
        await websocket.close(code=code)
    except Exception:  # noqa: BLE001
        pass
