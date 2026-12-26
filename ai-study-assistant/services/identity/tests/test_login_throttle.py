"""Per-account soft lock of the login."""
import asyncio

import pytest
from asa_common.rate_limiter import limiter

import app.api.endpoints.auth as auth_module
from app.config import settings
from app.core.login_throttle import LoginThrottle

PW = "firstpassword1"


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)


async def _login(client, name="alice"):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    assert res.status_code == 201, res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    me = await client.get("/api/auth/me", headers=headers)
    return headers, me.json()["id"]


@pytest.fixture
def throttle(monkeypatch):
    fakeredis = pytest.importorskip("fakeredis")
    server = fakeredis.FakeServer()
    t = LoginThrottle(client_factory=lambda: fakeredis.FakeAsyncRedis(server=server))
    monkeypatch.setattr(auth_module, "login_throttle", t)
    monkeypatch.setattr(settings, "login_fail_threshold", 3)
    monkeypatch.setattr(settings, "login_fail_window_s", 600)
    monkeypatch.setattr(settings, "login_soft_lock_interval_s", 2)
    return t


async def _try_login(client, identifier, password):
    return await client.post("/api/auth/login", json={"identifier": identifier, "password": password})


async def test_under_the_threshold_nothing_is_throttled(app_client, throttle):
    await _login(app_client)
    for _ in range(2):
        assert (await _try_login(app_client, "alice", "wrong-password")).status_code == 401
    assert (await _try_login(app_client, "alice", PW)).status_code == 200


async def test_soft_lock_allows_one_attempt_per_interval_and_never_checks_blocked_ones(app_client, throttle):
    await _login(app_client)
    for _ in range(3):                                                     # Reach the threshold.
        assert (await _try_login(app_client, "alice", "wrong-password")).status_code == 401

    assert (await _try_login(app_client, "alice", "wrong-again")).status_code == 401   # First allowed attempt.
    blocked = await _try_login(app_client, "alice", PW)                    # Correct password, BUT currently blocked.
    assert blocked.status_code == 429                                      # => No correctness oracle when blocked.
    assert 1 <= int(blocked.headers["retry-after"]) <= 2
    assert "Too many failed attempts" in blocked.json()["detail"]

    await asyncio.sleep(2.1)
    ok = await _try_login(app_client, "alice", PW)                         # After the wait period, the account owner can log in.
    assert ok.status_code == 200
    for _ in range(4):                                                     # A successful login clears the counter.
        assert (await _try_login(app_client, "alice", PW)).status_code == 200


async def test_throttle_is_per_account_and_ignores_case_and_spaces(app_client, throttle):
    await _login(app_client, "alice")
    await _login(app_client, "bobby")
    for ident in ("alice", "ALICE", "  Alice "):                            # Same account despite different casing/spacing.
        await _try_login(app_client, ident, "wrong-password")
    await _try_login(app_client, "alice", "wrong-password")                  # Allowed attempt.
    assert (await _try_login(app_client, "Alice", PW)).status_code == 429
    assert (await _try_login(app_client, "bobby", PW)).status_code == 200    # Another account is unaffected.


async def test_unknown_accounts_are_throttled_the_same_way(app_client, throttle):
    for _ in range(3):
        assert (await _try_login(app_client, "ghost", "whatever-pass")).status_code == 401
    await _try_login(app_client, "ghost", "whatever-pass")
    assert (await _try_login(app_client, "ghost", "whatever-pass")).status_code == 429   # Do not reveal which accounts exist.


async def test_throttle_works_without_redis_and_can_be_disabled(app_client, monkeypatch):
    class Broken:
        async def get(self, *a, **k):
            raise ConnectionError("redis is down")

        def pipeline(self, *a, **k):
            raise ConnectionError("redis is down")

    t = LoginThrottle(client_factory=Broken)
    monkeypatch.setattr(auth_module, "login_throttle", t)
    monkeypatch.setattr(settings, "login_fail_threshold", 2)
    monkeypatch.setattr(settings, "login_soft_lock_interval_s", 30)
    await _login(app_client)
    for _ in range(2):
        assert (await _try_login(app_client, "alice", "wrong-password")).status_code == 401
    await _try_login(app_client, "alice", "wrong-password")
    assert (await _try_login(app_client, "alice", PW)).status_code == 429     # Still protected when Redis is unavailable.

    monkeypatch.setattr(settings, "login_fail_threshold", 0)                 # 0 = disabled.
    assert (await _try_login(app_client, "alice", PW)).status_code == 200
