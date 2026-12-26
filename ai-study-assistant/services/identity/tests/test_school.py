"""Admin: teachers, classes, pupils; class sign-in."""
import uuid

import pytest

import app.core.database as coredb
from app.api.endpoints.school_admin import SEARCH_LIMIT, fold
from app.config import settings
from app.models import User

PW = "hunter22!"


@pytest.fixture(autouse=True)
def _no_limits(no_rate_limit):
    yield


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


async def _register(client, name, role=None):
    res = await client.post("/api/auth/register", json={"username": name, "email": f"{name}@example.com",
                                                        "password": PW})
    assert res.status_code == 201, res.text
    headers = _bearer(res.json()["access_token"])
    if role:
        uid = (await client.get("/api/auth/me", headers=headers)).json()["id"]
        async with coredb.async_session() as s:
            user = await s.get(User, uuid.UUID(uid))
            user.role = role
            await s.commit()
    return headers


async def _login(client, email):
    res = await client.post("/api/auth/login", json={"identifier": email, "password": PW})
    assert res.status_code == 200, res.text
    return _bearer(res.json()["access_token"])


async def _school(client, pupils=3):
    admin = await _register(client, "admin", role="Admin")
    t = await client.post("/api/admin/school/teachers", headers=admin,
                          json={"email": "co.lan@example.com", "full_name": "Nguyễn Thị Lan", "password": PW})
    assert t.status_code == 201, t.text
    c = await client.post("/api/admin/school/classes", headers=admin,
                          json={"name": "1A", "grade": 1, "school_year": "2026-2027", "teacher_id": t.json()["id"]})
    assert c.status_code == 201, c.text
    cls = c.json()
    for i in range(pupils):
        r = await client.post(f"/api/admin/school/classes/{cls['id']}/students", headers=admin,
                              json={"name": f"Bé {i + 1}", "avatar": "🐱", "pin": f"{1000 + i}"})
        assert r.status_code == 201, r.text
    teacher = await _login(client, "co.lan@example.com")
    return admin, teacher, cls, t.json()


async def _pupil(client, cls, index=0):
    prof = await client.post("/api/school/class-login/profiles", json={"class_code": cls["join_code"]})
    assert prof.status_code == 200, prof.text
    student = sorted(prof.json()["students"], key=lambda s: s["name"])[index]
    res = await client.post("/api/school/class-login", json={"class_code": cls["join_code"],
                                                             "student_id": student["id"], "pin": f"{1000 + index}"})
    assert res.status_code == 200, res.text
    return _bearer(res.json()["access_token"]), student


async def test_admin_manages_teachers_classes_and_pupils(app_client):
    admin, teacher, cls, t = await _school(app_client)
    me = await app_client.get("/api/auth/me", headers=teacher)
    assert me.json()["role"] == "Teacher"

    # One teacher ↔ one class.
    other = await app_client.post("/api/admin/school/classes", headers=admin,
                                  json={"name": "1B", "grade": 1, "teacher_id": t["id"]})
    assert other.status_code == 409
    teachers = (await app_client.get("/api/admin/school/teachers", headers=admin)).json()
    assert teachers[0]["class_name"] == "1A"

    # A class with pupils cannot be deleted.
    assert (await app_client.delete(f"/api/admin/school/classes/{cls['id']}", headers=admin)).status_code == 409


async def test_class_is_limited_to_45_pupils(app_client, monkeypatch):
    monkeypatch.setattr(settings, "school_class_max_students", 4)
    admin, _, cls, _ = await _school(app_client, pupils=4)
    res = await app_client.post(f"/api/admin/school/classes/{cls['id']}/students", headers=admin,
                                json={"name": "Bé 5", "avatar": "🐶", "pin": "1234"})
    assert res.status_code == 409
    assert settings.model_fields["school_class_max_students"].default == 45


async def test_wrong_pin_and_wrong_class_code(app_client):
    _, _, cls, _ = await _school(app_client)
    prof = (await app_client.post("/api/school/class-login/profiles", json={"class_code": cls["join_code"]})).json()
    sid = prof["students"][0]["id"]
    bad = await app_client.post("/api/school/class-login", json={"class_code": cls["join_code"], "student_id": sid,
                                                                 "pin": "9999"})
    assert bad.status_code == 401
    assert (await app_client.post("/api/school/class-login/profiles", json={"class_code": "ZZZZZZ"})).status_code == 404


async def test_pupil_cannot_change_their_own_profile(app_client):
    _, _, cls, _ = await _school(app_client)
    pupil, _ = await _pupil(app_client, cls)
    me = (await app_client.get("/api/auth/me", headers=pupil)).json()
    assert me["grade_level"] == 1 and me["school_class_id"] == cls["id"]
    res = await app_client.patch("/api/auth/me", headers=pupil, json={"grade_level": 9})
    assert res.status_code == 403


def test_fold_ignores_case_and_accents():
    assert fold("Lê Hải") == "le hai" and fold("ĐỨC") == "duc"


async def _setup(client):
    admin = await _register(client, "admin", role="Admin")
    ids = {}
    for name, grade in (("1A", 1), ("1B", 1), ("2A", 2)):
        c = await client.post("/api/admin/school/classes", headers=admin,
                              json={"name": name, "grade": grade, "school_year": "2026-2027"})
        assert c.status_code == 201, c.text
        ids[name] = c.json()["id"]
    pupils = {}
    for cls, names in (("1A", ("Lê Hải", "Chí Hải", "Văn Quy")), ("1B", ("Hải Đăng", "Minh")), ("2A", ("Hải Yến",))):
        for i, n in enumerate(names):
            r = await client.post(f"/api/admin/school/classes/{ids[cls]}/students", headers=admin,
                                  json={"name": n, "avatar": "🐱", "pin": f"{2000 + i}"})
            assert r.status_code == 201, r.text
            pupils[n] = r.json()["id"]
    return admin, ids, pupils


async def test_search_finds_pupils_in_every_class(app_client):
    admin, ids, _ = await _setup(app_client)
    res = (await app_client.get("/api/admin/school/students", headers=admin, params={"q": "hai"})).json()
    assert res["total"] == 4
    assert {(p["name"], p["class"]["name"]) for p in res["students"]} == {
        ("Lê Hải", "1A"), ("Chí Hải", "1A"), ("Hải Đăng", "1B"), ("Hải Yến", "2A")}
    assert (await app_client.get("/api/admin/school/students", headers=admin,
                                 params={"q": "HẢI", "grade": 2})).json()["total"] == 1
    one = (await app_client.get("/api/admin/school/students", headers=admin,
                                params={"q": "le hai", "class_id": ids["1A"]})).json()
    assert [p["name"] for p in one["students"]] == ["Lê Hải"]
    every = (await app_client.get("/api/admin/school/students", headers=admin)).json()
    assert every["total"] == 6 and len(every["students"]) <= SEARCH_LIMIT

    teacher = await _register(app_client, "notadmin")
    assert (await app_client.get("/api/admin/school/students", headers=teacher)).status_code == 403
