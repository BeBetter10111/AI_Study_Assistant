"""Private HTTP calls between services: one bearer token per called service, short timeouts, no retries.

The gateway never forwards ``/internal/*``, so these paths are reachable only inside the Compose network.
"""
import asyncio
import logging
import secrets
from typing import Any, Callable, Dict, Optional

import httpx
from fastapi import Header, HTTPException

from asa_common.config import settings

logger = logging.getLogger(__name__)


class ServiceUnavailable(RuntimeError):
    """The other service did not answer, or answered with an error. ``service.create_app`` maps it to HTTP 503."""

    def __init__(self, service: str):
        super().__init__(f"{service} is temporarily unavailable")
        self.service = service


class Rejected(Exception):
    """The other service refused the request for a reason meant for the user (4xx with ``detail``)."""

    def __init__(self, status_code: int, detail: Any):
        super().__init__(str(detail))
        self.status_code, self.detail = status_code, detail


class InternalClient:
    def __init__(self, name: str):
        self.name = name
        self.transport: Optional[httpx.AsyncBaseTransport] = None    # tests plug the other app, or a fake, in here
        self._client: Optional[httpx.AsyncClient] = None
        self._bound: Any = None

    def _http(self) -> httpx.AsyncClient:
        # A client belongs to one event loop; keep one per loop so connections are reused between requests.
        bound = (asyncio.get_running_loop(), self.transport)
        if self._client is None or self._bound != bound:
            self._client = httpx.AsyncClient(
                base_url=getattr(settings, f"{self.name}_url"), transport=self.transport, trust_env=False,
                timeout=settings.internal_timeout_s,
            )
            self._bound = bound
        return self._client

    async def request(self, method: str, path: str, json: Any = None, params: Optional[Dict] = None,
                      timeout: Optional[float] = None) -> Dict:
        try:
            response = await self._http().request(
                method, path, json=json, params=params,
                headers={"Authorization": f"Bearer {getattr(settings, f'{self.name}_token')}"},
                timeout=timeout or settings.internal_timeout_s,
            )
            if response.status_code in (404, 409, 422, 423, 429) or (
                    response.status_code == 401 and response.headers.get("X-Rejected") == "user"):
                raise Rejected(response.status_code, _detail(response))
            response.raise_for_status()
            return response.json() if response.content else {}
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("%s %s on %s failed (%s)", method, path, self.name, type(exc).__name__)
            raise ServiceUnavailable(self.name) from exc

    async def get(self, path: str, **kwargs) -> Dict:
        return await self.request("GET", path, **kwargs)

    async def post(self, path: str, json: Any = None, **kwargs) -> Dict:
        return await self.request("POST", path, json=json, **kwargs)


def _detail(response: httpx.Response) -> Any:
    try:
        return response.json().get("detail")
    except (ValueError, AttributeError):
        return "Request refused."


identity = InternalClient("identity")
study = InternalClient("study")
learning = InternalClient("learning")


def require_service(name: str) -> Callable:
    """Dependency for the ``/internal`` routes of service ``name``: the caller must present that service's token."""

    async def check(authorization: str = Header(default="")) -> None:
        token = getattr(settings, f"{name}_token")
        if not token or not secrets.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
            raise HTTPException(status_code=403, detail="Invalid service credentials.")

    return check
