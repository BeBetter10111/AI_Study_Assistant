"""What every service does with callers: identity outages, bad tokens, private routes, limits per user."""
import uuid

import httpx
import pytest
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import create_async_engine

from asa_common import internal
from asa_common.config import settings
from asa_common.principal import Principal, get_current_user, require_admin
from asa_common.rate_limiter import limiter
from asa_common.service import create_app

UID = uuid.uuid4()


@limiter.limit("3/minute")
async def limited(request: Request, user: Principal = Depends(get_current_user)):
    return {}


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(settings._target(), "study_token", "study-secret")
    monkeypatch.setattr(internal.identity, "transport", None)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    app = create_app("test", engine=lambda: engine)

    @app.get("/me")
    async def me(user: Principal = Depends(get_current_user)):
        return {"id": str(user.id)}

    @app.get("/admin")
    async def admin(user: Principal = Depends(require_admin)):
        return {}

    app.get("/limited")(limited)

    @app.get("/boom")
    async def boom():
        raise KeyError("x")

    @app.get("/internal/v1/x", dependencies=[Depends(internal.require_service("study"))])
    async def private():
        return {}

    return app


def _identity(monkeypatch, handler):
    monkeypatch.setattr(internal.identity, "transport", httpx.MockTransport(handler))


def _valid(request):
    import json
    token = json.loads(request.content)["token"]
    if token == "bad":
        return httpx.Response(200, json={"valid": False})
    uid = UID if token == "a" else uuid.uuid5(UID, token)
    return httpx.Response(200, json={"valid": True, "principal": {"id": str(uid), "username": token, "role": "Student"}})


def _client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


async def test_valid_and_invalid_tokens(app, monkeypatch):
    _identity(monkeypatch, _valid)
    async with _client(app) as c:
        assert (await c.get("/me", headers=_auth("a"))).json() == {"id": str(UID)}
        assert (await c.get("/me", headers=_auth("bad"))).status_code == 401
        assert (await c.get("/me")).status_code == 401
        assert (await c.get("/admin", headers=_auth("a"))).status_code == 403


@pytest.mark.parametrize("failure", ["down", "error", "refused"])
async def test_identity_outage_is_503_never_401(app, monkeypatch, failure):
    """A 401 would make the web app sign the user out."""
    def handler(request):
        if failure == "down":
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(500 if failure == "error" else 403)      # 403: wrong service token

    _identity(monkeypatch, handler)
    async with _client(app) as c:
        res = await c.get("/me", headers={**_auth("a"), "Origin": "http://localhost:5173"})
    assert res.status_code == 503 and res.headers["access-control-allow-origin"] == "http://localhost:5173"


async def test_private_routes_need_the_service_token(app):
    async with _client(app) as c:
        assert (await c.get("/internal/v1/x")).status_code == 403
        assert (await c.get("/internal/v1/x", headers=_auth("wrong"))).status_code == 403
        assert (await c.get("/internal/v1/x", headers=_auth("study-secret"))).status_code == 200


async def test_rate_limit_counts_per_user(app, monkeypatch):
    _identity(monkeypatch, _valid)
    async with _client(app) as c:
        # Without Redis the first request is counted by both the main and the fallback counter, hence no exact count.
        answers = [await c.get("/limited", headers=_auth("u1")) for _ in range(5)]
        blocked = answers[-1]
        assert answers[0].status_code == 200 and blocked.status_code == 429 and blocked.headers["retry-after"] == "60"
        assert (await c.get("/limited", headers=_auth("u2"))).status_code == 200


async def test_health_and_unhandled_errors_are_json(app):
    async with _client(app) as c:
        assert (await c.get("/health")).json()["status"] == "ok"
        res = await c.get("/boom", headers={"Origin": "http://localhost:5173"})
    assert res.status_code == 500 and "KeyError" in res.json()["detail"]
    assert "access-control-allow-origin" in res.headers


async def test_refusals_of_another_service_keep_their_status_and_message(monkeypatch):
    monkeypatch.setattr(internal.identity, "transport",
                        httpx.MockTransport(lambda r: httpx.Response(409, json={"detail": "Lớp đã đủ."})))
    with pytest.raises(internal.Rejected) as err:
        await internal.identity.post("/x")
    assert (err.value.status_code, err.value.detail) == (409, "Lớp đã đủ.")
