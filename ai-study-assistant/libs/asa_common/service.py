"""The FastAPI application every public service starts from: CORS, JSON errors, rate limits, health, background tasks."""
import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Awaitable, Callable, Iterable, Optional, Tuple
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text

from asa_common.config import settings
from asa_common.internal import Rejected, ServiceUnavailable
from asa_common.rate_limiter import limiter
from asa_common.request_limits import UploadSizeLimitMiddleware

logger = logging.getLogger(__name__)
_LOCAL_HOSTS = ("localhost", "127.0.0.1")


def expand_local_origins(origins: list[str]) -> list[str]:
    """For each development origin (localhost / 127.0.0.1), add its counterpart: browsers treat them as different
    origins, and a site opened under the other name would have every request blocked by CORS."""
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
            alt = f"{parts.scheme}://{other}" + (f":{port}" if port else "")
            if alt not in expanded:
                expanded.append(alt)
    return expanded


class UnhandledErrorMiddleware:
    """Turn an unhandled exception into a JSON 500 that sits *inside* CORS.

    Starlette's own ServerErrorMiddleware is outside CORSMiddleware, so its 500 has no Access-Control-Allow-Origin
    header: the browser blocks it and the web app only sees "Network Error".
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
            logger.exception("Unhandled error on %s %s", scope.get("method"), scope.get("path"))
            await JSONResponse(
                {"detail": f"Internal server error ({type(exc).__name__}). Check the backend logs."}, status_code=500,
            )(scope, receive, send)


async def _rate_limited(_request: Request, exc: RateLimitExceeded) -> JSONResponse:
    try:
        headers = {"Retry-After": str(int(exc.limit.limit.get_expiry()))}
    except Exception:  # noqa: BLE001 - Do not let a secondary error break the 429 response.
        headers = {}
    return JSONResponse({"detail": "Too many requests. Please slow down and try again later."}, 429, headers)


async def _unavailable(_request: Request, exc: ServiceUnavailable) -> JSONResponse:
    return JSONResponse({"detail": "The service is temporarily unavailable. Please try again in a few seconds."},
                        503, {"Retry-After": "5"})


async def _rejected(_request: Request, exc: Rejected) -> JSONResponse:
    return JSONResponse({"detail": exc.detail}, exc.status_code)


def create_app(
    title: str,
    *,
    engine: Callable,
    startup: Optional[Callable[[], Awaitable[None]]] = None,
    background: Iterable[Callable[[], Awaitable[None]]] = (),
    upload_limits: Iterable[Tuple[str, int]] = (),
) -> FastAPI:
    """``engine``: returns the service's async engine (looked up on every call, so tests can replace it).
    ``startup`` runs before the service accepts requests and may refuse to start by raising.
    ``background`` coroutines run until shutdown. ``upload_limits``: (path regular expression, max body bytes)."""

    @asynccontextmanager
    async def lifespan(_app):
        if startup is not None:
            await startup()
        tasks = [asyncio.create_task(job()) for job in background]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(title=title, version="1.0.0", lifespan=lifespan)
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limited)
    app.add_exception_handler(ServiceUnavailable, _unavailable)
    app.add_exception_handler(Rejected, _rejected)

    # add_middleware puts each new layer OUTSIDE the previous ones: size limits, then JSON errors, then CORS.
    for pattern, max_body_bytes in upload_limits:
        app.add_middleware(UploadSizeLimitMiddleware, pattern=pattern, max_body_bytes=max_body_bytes)
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=expand_local_origins([o.strip() for o in settings.allowed_origins.split(",") if o.strip()]),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Accept"],
        expose_headers=["Content-Disposition"],
    )

    @app.get("/health")
    async def health(response: Response):
        try:
            async with engine().connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Health check: database unreachable (%s)", type(exc).__name__)
            response.status_code = 503
            return {"status": "degraded", "service": title, "checks": {"database": "unreachable"}}
        return {"status": "ok", "service": title, "checks": {"database": "ok"}}

    return app
