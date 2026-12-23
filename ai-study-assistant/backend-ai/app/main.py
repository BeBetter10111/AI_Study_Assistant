import asyncio
import logging
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.api.endpoints import (
    auth,
    chat,
    conversations,
    documents,
    exams,
    family,
    kids_practice,
    kids_vietnamese,
    kids_writing,
    lecturer,
    practice,
    practice_admin,
    quiz,
    school,
    school_admin,
    speech,
    teacher,
)
from app.api.security.rate_limiter import limiter
from app.config import settings
from app.core import conversation_store
from app.core import database as coredb
from app.core.database import engine
from app.core.llm_engine import llm_engine
from app.core.request_limits import UploadSizeLimitMiddleware
from app.core.schema import ensure_schema
from app.core.security_check import enforce_jwt_secret
from app.document_index.catalog import dispatch_forever
from app.practice.authoring import jobs as authoring_jobs
from app.rag import vector_store as vs
from app.school import jobs as school_jobs
from app.school import photo as school_photo

logger = logging.getLogger(__name__)

_LOCAL_HOSTS = ("localhost", "127.0.0.1")


def _expand_local_origins(origins: list[str]) -> list[str]:
    """For each development origin (localhost / 127.0.0.1), add its counterpart origin.

    Browsers treat ``http://localhost:5173`` and ``http://127.0.0.1:5173`` as
    TWO different origins. If .env lists only localhost but the site is opened
    using 127.0.0.1, all requests are blocked by CORS and axios only reports "Network Error".
    Production origins (real domains) are not affected.
    """
    expanded = list(origins)
    for origin in origins:
        try:
            parts = urlsplit(origin)
            host, port = parts.hostname, parts.port
        except ValueError:
            continue
        if host not in _LOCAL_HOSTS:
            continue
        for other in _LOCAL_HOSTS:
            if other == host:
                continue
            alt = f"{parts.scheme}://{other}" + (f":{port}" if port else "")
            if alt not in expanded:
                expanded.append(alt)
    return expanded


# CORS origin list — parsed from the settings value at startup.
ALLOWED_ORIGINS = _expand_local_origins(
    [o.strip() for o in settings.allowed_origins.split(",") if o.strip()]
)


class UnhandledErrorMiddleware:
    """Turn an unhandled exception into a JSON 500 that sits *inside* CORS.

    Starlette places ServerErrorMiddleware at the OUTERMOST layer, outside
    CORSMiddleware, so an unexpected 500 error (DB/Redis failure, bug...) is returned
    WITHOUT an Access-Control-Allow-Origin header. The browser blocks that response
    and axios only sees "Network Error" — hiding the real error. This middleware catches the error
    in the inner layer so CORS still attaches the header, letting the frontend read the 500 and the backend
    log the full traceback.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def tracking_send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception as exc:
            if response_started:
                raise  # Headers have already been sent; the response can no longer be changed to 500.
            logger.exception(
                "Unhandled error on %s %s", scope.get("method"), scope.get("path")
            )
            # Include the error type (without exposing its content/details) for quick diagnosis; for example,
            # "(ProgrammingError)" may indicate a database schema mismatch. The full traceback is in the backend log.
            response = JSONResponse(
                {"detail": f"Internal server error ({type(exc).__name__}). Check the backend logs."},
                status_code=500,
            )
            await response(scope, receive, send)


@asynccontextmanager
async def lifespan(_app):
    # Fail fast: with a default/weak JWT_SECRET, anyone can forge tokens. This must run BEFORE anything else.
    enforce_jwt_secret(settings.jwt_secret, settings.app_env)
    index_enabled = settings.index_service_url or settings.index_jobs_enabled or settings.index_relay_enabled
    if index_enabled and not settings.index_service_token:
        raise RuntimeError("Set INDEX_SERVICE_TOKEN before enabling the document index service")

    # A pre-existing database may lack columns/tables required by the current code (Postgres only runs the
    # migrations itself when the volume is empty) -> user queries raise UndefinedColumnError and login returns 500.
    if settings.auto_migrate_schema:
        try:
            await ensure_schema(engine)
        except Exception:
            logger.exception("Automatic schema upgrade failed; the API may return 500 errors")

    # Clean up old empty conversations (created by opening "New chat" without sending a message).
    # Cleanup must not prevent startup.
    try:
        async with coredb.async_session() as session:
            removed = await conversation_store.purge_stale_empty(session, settings.empty_conversation_ttl_s)
            await session.commit()
        if removed:
            logger.info("Removed %d stale empty conversation(s).", removed)
    except Exception:  # noqa: BLE001
        logger.warning("Could not purge stale empty conversations", exc_info=True)

    # Problem-generation jobs run on a thread inside this process: any job left queued/running by a previous
    # process can never finish, so mark it failed (the board can simply generate again).
    try:
        async with coredb.async_session() as session:
            interrupted = await authoring_jobs.recover_interrupted(session)
        if interrupted:
            logger.warning("Marked %d interrupted problem-generation job(s) as failed.", interrupted)
    except Exception:  # noqa: BLE001
        logger.warning("Could not recover problem-generation jobs", exc_info=True)
    # Same for the AI steps of class practice tests (app/school/jobs.py): put them back so the teacher can retry.
    try:
        async with coredb.async_session() as session:
            interrupted = await school_jobs.recover_interrupted(session)
        if interrupted:
            logger.warning("Reset %d interrupted practice-test AI job(s).", interrupted)
    except Exception:  # noqa: BLE001
        logger.warning("Could not recover practice-test AI jobs", exc_info=True)
    try:
        async with coredb.async_session() as session:
            interrupted = await school_photo.recover_interrupted(session)
        if interrupted:
            logger.warning("Reading %d interrupted exam paper(s) again.", interrupted)
    except Exception:  # noqa: BLE001
        logger.warning("Could not recover exam papers", exc_info=True)

    def _warm():
        try:
            if not settings.index_service_url:
                vs._get_embedding_model().encode("warmup")
                rr = vs._get_reranker()
                if rr:
                    rr.predict([("warmup", "warmup")])
            llm_engine.generate_rag_response("hi", "Reply with one word.", max_tokens=1)
        except Exception:
            logger.warning("Warmup failed, continuing without it", exc_info=True)
    warmup_task = asyncio.create_task(run_in_threadpool(_warm))
    tasks = [warmup_task, asyncio.create_task(school_photo.purge_forever())]
    if settings.index_jobs_enabled or settings.index_relay_enabled:
        tasks.append(asyncio.create_task(dispatch_forever()))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

app = FastAPI(title="AI Study Assistant", version="0.1.0", lifespan=lifespan)

# Rate limiter — must be attached before routers are mounted.
# Returns HTTP 429 with Retry-After when a limit is exceeded.
app.state.limiter = limiter


def _retry_after_seconds(exc: RateLimitExceeded) -> int | None:
    """Length of the rate-limit window (seconds). slowapi has NO ``retry_after`` attribute
    (the old code used getattr, so the Retry-After header was never sent)."""
    try:
        return int(exc.limit.limit.get_expiry())
    except Exception:  # noqa: BLE001 - Do not let a secondary error break the 429 response.
        return None


@app.exception_handler(RateLimitExceeded)
async def _rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    retry_after = _retry_after_seconds(exc)
    headers = {"Retry-After": str(retry_after)} if retry_after else {}
    return JSONResponse(
        status_code=429,
        content={"detail": "Too many requests. Please slow down and try again later."},
        headers=headers,
    )

# Order matters: add_middleware places each new layer on the OUTSIDE, so
# UnhandledErrorMiddleware must be added BEFORE CORS to remain INSIDE CORS.
# Reject oversized upload bodies BEFORE Starlette writes them to disk. Add this BEFORE
# UnhandledErrorMiddleware (so it stays INSIDE it) to avoid treating its internal exception as HTTP 500;
# CORS remains outside, so the 413 response still includes CORS headers.
app.add_middleware(
    UploadSizeLimitMiddleware,
    path="/api/documents/upload",
    max_body_bytes=documents.MAX_UPLOAD_SIZE_BYTES + 1024 * 1024,  # +1 MB for multipart overhead.
)
# Audio uploads for speaking practice are small; reject oversized bodies before Starlette spools them to disk.
for _speech_path in ("/api/speech/transcribe", "/api/speech/practice"):
    app.add_middleware(
        UploadSizeLimitMiddleware,
        path=_speech_path,
        max_body_bytes=settings.stt_max_audio_mb * 1024 * 1024 + 1024 * 1024,
    )
# Photos of a practice test done on paper (pupil: …/photos, teacher: …/papers).
app.add_middleware(
    UploadSizeLimitMiddleware,
    pattern=r"/api/(?:school/exams/[^/]+/photos|teacher/exams/[^/]+/papers)",
    max_body_bytes=school_photo.MAX_BODY_BYTES,
)
app.add_middleware(UnhandledErrorMiddleware)

# CORS — explicit allow-list instead of wildcard "*".
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,       # allow cookies / Authorization headers
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
    expose_headers=["Content-Disposition"],
)

app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(documents.router, prefix="/api/documents", tags=["documents"])
app.include_router(chat.router, prefix="/api/chat", tags=["chat"])
app.include_router(conversations.router, prefix="/api/conversations", tags=["conversations"])
app.include_router(quiz.router, prefix="/api/quiz", tags=["quiz"])
app.include_router(exams.router, prefix="/api/exams", tags=["exams"])
app.include_router(lecturer.router, prefix="/api/lecturer", tags=["lecturer"])
app.include_router(speech.router, prefix="/api/speech", tags=["speech"])
app.include_router(family.router, prefix="/api/family", tags=["family"])
app.include_router(kids_practice.router, prefix="/api/kids", tags=["kids"])
app.include_router(kids_vietnamese.router, prefix="/api/kids", tags=["kids"])
app.include_router(kids_writing.router, prefix="/api/kids", tags=["kids"])
app.include_router(practice.router, prefix="/api/practice", tags=["practice"])
app.include_router(practice_admin.router, prefix="/api/practice/admin", tags=["practice-admin"])
app.include_router(school_admin.router, prefix="/api/admin/school", tags=["school-admin"])
app.include_router(teacher.router, prefix="/api/teacher", tags=["teacher"])
app.include_router(school.router, prefix="/api/school", tags=["school"])

@app.get("/health")
async def health(response: Response, db: AsyncSession = Depends(get_db)):
    checks = {"database": "ok"}
    is_healthy = True
    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:  
        checks["database"] = f"unreachable: {exc}"
        is_healthy = False

    if not is_healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {"status": "ok" if is_healthy else "degraded", "checks": checks}
