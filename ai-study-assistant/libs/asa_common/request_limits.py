"""Block OVERSIZED upload requests before they are read.

Starlette parses multipart and writes the ENTIRE body to a temp file BEFORE the endpoint function is called, so checking
the size inside the endpoint is too late: a 20 GB request has already consumed 20 GB of disk. This middleware sits outermost
and rejects early — by the ``Content-Length`` header if present, and if the client sends chunked (no header)
it counts bytes as they arrive and cuts off past the limit.
"""
from __future__ import annotations

import re
from typing import Optional

from starlette.responses import JSONResponse


class _TooLarge(Exception):
    pass


class UploadSizeLimitMiddleware:
    def __init__(self, app, path: str = "", max_body_bytes: int = 0, pattern: Optional[str] = None):
        """Limit one ``path``, or every path that fully matches the regular expression ``pattern``."""
        self.app = app
        self.pattern = re.compile(pattern or re.escape(path.rstrip("/")))
        self.max_body_bytes = max_body_bytes

    def _detail(self) -> str:
        return f"Request body exceeds the maximum upload size of {self.max_body_bytes // (1024 * 1024)}MB."

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "POST" or \
                not self.pattern.fullmatch(scope.get("path", "").rstrip("/")):
            await self.app(scope, receive, send)
            return

        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > self.max_body_bytes:
            await JSONResponse({"detail": self._detail()}, status_code=413)(scope, receive, send)
            return

        received = 0
        started = False

        async def counting_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_body_bytes:
                    raise _TooLarge
            return message

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except _TooLarge:
            if not started:
                await JSONResponse({"detail": self._detail()}, status_code=413)(scope, receive, send)
