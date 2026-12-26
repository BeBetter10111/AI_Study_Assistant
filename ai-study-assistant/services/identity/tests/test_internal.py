"""The private API and the events the other services rely on."""
import uuid

import pytest
from asa_common.principal import Principal
from sqlalchemy import select

import app.api.internal as internal
import app.core.database as coredb
from app.config import settings
from app.core.passwords import pwd_context
from app.models import EventOutbox, User
from tests.accounts import INTERNAL, bearer, link, make_class, register


@pytest.fixture(autouse=True)
def _no_limits(no_rate_limit):
    yield


async def _principal(client, headers):
    res = await client.post("/internal/v1/principal", headers=INTERNAL,
                            json={"token": headers["Authorization"].split()[1]})
    assert res.status_code == 200, res.text
    return res.json()


async def _events():
    async with coredb.async_session() as db:
        return [(e.type, e.payload) for e in (await db.scalars(select(EventOutbox)))]


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
async def test_internal_routes_need_the_service_token(app_client, headers):
    assert (await app_client.post("/internal/v1/principal", headers=headers, json={"token": "x"})).status_code == 403
    assert (await app_client.get("/internal/v1/classes", headers=headers)).status_code == 403


async def test_principal_describes_the_account_and_its_family(app_client):
    admin, _ = await register(app_client, "admin", role="Admin")
    parent, parent_id = await register(app_client, "mom")
    cls, students = await make_class(app_client, admin, pupils=2)
    for student in students:
        assert (await link(app_client, parent_id, cls, student)).status_code == 200
    everyone = {parent_id, *(s["id"] for s in students)}

    data = await _principal(app_client, parent)
    assert data["valid"] and set(data["principal"]["family_ids"]) == everyone
    child = bearer((await app_client.post(f"/api/family/children/{students[0]['id']}/session",
                                          headers=parent)).json()["access_token"])
    kid = Principal.model_validate((await _principal(app_client, child))["principal"])
    assert str(kid.parent_id) == parent_id and str(kid.school_class_id) == cls["id"] and kid.grade_level == 1
    assert {str(i) for i in kid.family_ids} == everyone
    alone = (await _principal(app_client, admin))["principal"]
    assert alone["role"] == "Admin" and alone["family_ids"] == [alone["id"]]
    assert "hashed_password" not in data["principal"] and "email" not in data["principal"]


async def test_unusable_tokens_are_invalid_not_an_error(app_client):
    parent, _ = await register(app_client, "mom")
    device = (await app_client.post("/api/family/device", headers=parent)).json()["device_token"]
    assert await _principal(app_client, bearer("garbage")) == {"valid": False}
    assert await _principal(app_client, bearer(device)) == {"valid": False}


async def test_users_by_id_leaves_out_unknown_ones(app_client):
    _, uid = await register(app_client, "mom")
    res = await app_client.post("/internal/v1/users", headers=INTERNAL, json={"ids": [uid, str(uuid.uuid4())]})
    assert [(u["id"], u["username"]) for u in res.json()["users"]] == [(uid, "mom")]


async def test_linking_a_child(app_client, monkeypatch):
    monkeypatch.setattr(settings, "kid_pin_max_failures", 3)
    monkeypatch.setattr(settings, "family_max_children", 1)
    admin, _ = await register(app_client, "admin", role="Admin")
    _, mom = await register(app_client, "mom")
    _, dad = await register(app_client, "dad2")
    cls, (a, b, c) = await make_class(app_client, admin, pupils=3)
    assert (await link(app_client, mom, {"join_code": "ZZZZZZ"}, a)).status_code == 404
    assert (await link(app_client, mom, cls, {"id": "nope"})).status_code == 404
    assert (await link(app_client, mom, cls, a)).status_code == 200
    assert (await link(app_client, mom, cls, a)).status_code == 200          # again: harmless
    assert (await link(app_client, dad, cls, a)).status_code == 409          # one parent only
    assert (await link(app_client, mom, cls, b)).status_code == 409          # the family is full

    for _ in range(3):
        res = await link(app_client, dad, cls, c, pin="0000")
        assert res.status_code == 401 and res.headers["X-Rejected"] == "user"
    assert (await link(app_client, dad, cls, c)).status_code == 423          # locked, as at the class sign-in

    res = await app_client.post(f"/api/admin/school/students/{a['id']}/unlink-parent", headers=admin)
    assert res.json()["parent_linked"] is False
    assert (await link(app_client, dad, cls, a)).status_code == 200


async def test_only_the_parent_changes_the_limit_or_unlinks(app_client):
    admin, _ = await register(app_client, "admin", role="Admin")
    _, mom = await register(app_client, "mom")
    _, dad = await register(app_client, "dad2")
    cls, (student,) = await make_class(app_client, admin)
    await link(app_client, mom, cls, student)
    url = f"/internal/v1/children/{student['id']}"
    assert (await app_client.patch(url, headers=INTERNAL, json={"parent_id": dad, "daily_limit_min": 20})
            ).status_code == 404
    res = await app_client.patch(url, headers=INTERNAL, json={"parent_id": mom, "daily_limit_min": 20})
    assert res.json()["daily_limit_min"] == 20
    assert (await app_client.delete(url, headers=INTERNAL, params={"parent_id": dad})).status_code == 404
    assert (await app_client.delete(url, headers=INTERNAL, params={"parent_id": mom})).status_code == 200
    left = await app_client.get("/internal/v1/children", headers=INTERNAL, params={"parent_id": mom})
    assert left.json() == {"children": []}
    async with coredb.async_session() as db:
        pupil = await db.get(User, uuid.UUID(student["id"]))
        assert pupil.parent_id is None and pupil.daily_limit_min is None      # the account itself stays


async def test_safety_mail_goes_to_the_parent_only(app_client, monkeypatch):
    sent = []
    monkeypatch.setattr(internal, "send_safety_alert_email", lambda *a: sent.append(a))
    admin, _ = await register(app_client, "admin", role="Admin")
    _, mom = await register(app_client, "mom")
    cls, (linked, alone) = await make_class(app_client, admin, pupils=2)
    await link(app_client, mom, cls, linked)
    for student in (linked, alone):
        await app_client.post("/internal/v1/safety-mail", headers=INTERNAL,
                              json={"child_id": student["id"], "label": "Buồn bã", "when": "10:00"})
    assert sent == [("mom@example.com", "Bé 1", "Buồn bã", "10:00")]


async def test_classes_can_be_filtered(app_client):
    admin, _ = await register(app_client, "admin", role="Admin")
    teacher, teacher_id = await register(app_client, "teacher", role="Teacher")
    a, _ = await make_class(app_client, admin, "1A", 1, pupils=2, teacher_id=teacher_id)
    b, _ = await make_class(app_client, admin, "2A", 2)

    async def names(**params):
        res = await app_client.get("/internal/v1/classes", headers=INTERNAL, params=params)
        return [(c["name"], len(c["students"])) for c in res.json()["classes"]]
    assert await names() == [("1A", 2), ("2A", 1)]
    assert await names(teacher_id=teacher_id) == [("1A", 2)]
    assert await names(class_id=b["id"]) == await names(grade=2) == [("2A", 1)]
    assert await names(school_year="1999") == []


async def test_deleting_accounts_and_classes_is_announced(app_client):
    admin, _ = await register(app_client, "admin", role="Admin")
    _, teacher_id = await register(app_client, "teacher", role="Teacher")
    cls, (student,) = await make_class(app_client, admin, teacher_id=teacher_id)
    url = "/api/admin/school"
    assert (await app_client.delete(f"{url}/classes/{cls['id']}", headers=admin)).status_code == 409   # has a pupil
    assert await _events() == []
    for path in (f"students/{student['id']}", f"teachers/{teacher_id}", f"classes/{cls['id']}"):
        assert (await app_client.delete(f"{url}/{path}", headers=admin)).status_code == 204
    assert await _events() == [("user.deleted", {"user_id": student["id"]}), ("user.deleted", {"user_id": teacher_id}),
                               ("class.deleted", {"class_id": cls["id"]})]


async def test_command_line_scripts(app_client, monkeypatch, capsys):
    from scripts import create_admin, set_role

    monkeypatch.setenv("ADMIN_PASSWORD", "a-long-password")
    args = type("Args", (), {"full_name": "Quản trị"})
    assert await create_admin.save(args, "boss", "boss@example.com") == 0
    await register(app_client, "lan")
    assert await set_role.set_role("LAN", "Teacher") == 0 and await set_role.set_role("nobody", "Admin") == 1
    async with coredb.async_session() as db:
        found = {u.username: u for u in await db.scalars(select(User))}
    assert found["boss"].role == "Admin" and pwd_context.verify("a-long-password", found["boss"].hashed_password)
    assert found["lan"].role == "Teacher"
    capsys.readouterr()
