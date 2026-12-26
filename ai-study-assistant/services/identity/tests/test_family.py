"""Child accounts and sign-in on a family device."""
import pytest

from app.config import settings
from tests.accounts import PW, link, make_class, register
from tests.accounts import bearer as _bearer


@pytest.fixture(autouse=True)
def _no_limits(no_rate_limit):
    yield


async def _parent(client, name="mom"):
    return (await register(client, name, full_name="Mẹ"))[0]


async def _child(client, parent):
    admin, _ = await register(client, "admin", role="Admin")
    cls, (student,) = await make_class(client, admin)
    parent_id = (await client.get("/api/auth/me", headers=parent)).json()["id"]
    res = await link(client, parent_id, cls, student)
    assert res.status_code == 200, res.text
    return res.json()


async def _session(client, parent, child_id):
    res = await client.post(f"/api/family/children/{child_id}/session", headers=parent)
    assert res.status_code == 200, res.text
    return res.json()


async def test_child_session_is_a_locked_down_child_account(app_client):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])

    me = (await app_client.get("/api/auth/me", headers=child)).json()
    assert me["is_child"] is True and me["grade_level"] == 1 and me["avatar"] == "🐰" and me["full_name"] == "Bé 1"
    # The child cannot change their own grade (or anything else) and has no password to change.
    assert (await app_client.patch("/api/auth/me", headers=child, json={"grade_level": 9})).status_code == 403
    res = await app_client.post("/api/auth/change-password", headers=child, json={
        "current_password": "x", "new_password": "newpassword1", "confirm_password": "newpassword1"})
    assert res.status_code == 403
    parent_me = (await app_client.get("/api/auth/me", headers=parent)).json()
    assert parent_me["is_child"] is False


async def test_child_cannot_use_password_login_or_password_reset(app_client):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    me = (await app_client.get("/api/auth/me",
                               headers=_bearer((await _session(app_client, parent, kid["id"]))["access_token"]))).json()
    res = await app_client.post("/api/auth/login", json={"identifier": me["username"], "password": "anything"})
    assert res.status_code == 401
    assert me["email"].endswith(".invalid")


async def test_pin_sign_in_on_a_family_device(app_client):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    device = (await app_client.post("/api/family/device", headers=parent)).json()["device_token"]

    profiles = (await app_client.post("/api/family/device/profiles", json={"device_token": device})).json()
    assert profiles["parent_name"] == "Mẹ"
    assert profiles["children"] == [{"id": kid["id"], "name": "Bé 1", "avatar": "🐰"}]

    res = await app_client.post("/api/family/child-login",
                                json={"device_token": device, "child_id": kid["id"], "pin": "1234"})
    assert res.status_code == 200
    me = (await app_client.get("/api/auth/me", headers=_bearer(res.json()["access_token"]))).json()
    assert me["id"] == kid["id"]


async def test_device_token_is_not_an_access_token(app_client):
    parent = await _parent(app_client)
    device = (await app_client.post("/api/family/device", headers=parent)).json()["device_token"]
    assert (await app_client.get("/api/auth/me", headers=_bearer(device))).status_code == 401
    res = await app_client.post("/api/family/device/profiles", json={"device_token": "not-a-real-token-at-all"})
    assert res.status_code == 401


async def test_wrong_pins_lock_the_profile(app_client, monkeypatch):
    monkeypatch.setattr(settings, "kid_pin_max_failures", 3)
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    device = (await app_client.post("/api/family/device", headers=parent)).json()["device_token"]
    body = {"device_token": device, "child_id": kid["id"]}

    for _ in range(3):
        assert (await app_client.post("/api/family/child-login", json={**body, "pin": "0000"})).status_code == 401
    # Locked now: even the right PIN waits (the school admin can set a new PIN).
    assert (await app_client.post("/api/family/child-login", json={**body, "pin": "1234"})).status_code == 423


async def test_device_of_another_family_cannot_sign_in_a_child(app_client):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    other = await _parent(app_client, "dad2")
    device = (await app_client.post("/api/family/device", headers=other)).json()["device_token"]
    res = await app_client.post("/api/family/child-login",
                                json={"device_token": device, "child_id": kid["id"], "pin": "1234"})
    assert res.status_code == 404


async def test_parent_unlock_needs_the_parent_password(app_client):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])
    assert (await app_client.post("/api/family/kid/unlock", headers=child,
                                  json={"password": "wrong-password"})).status_code == 401
    res = await app_client.post("/api/family/kid/unlock", headers=child, json={"password": PW})
    assert res.status_code == 200
    me = (await app_client.get("/api/auth/me", headers=_bearer(res.json()["access_token"]))).json()
    assert me["username"] == "mom"
