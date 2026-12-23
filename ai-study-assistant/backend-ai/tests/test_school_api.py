"""Primary-school classes over the API: admin → teacher/class/pupils, AI test flow, pupil sign-in and statistics."""
import uuid

import pytest

import app.core.database as coredb
from app.config import settings
from app.models.models import User
from app.school import jobs
from tests.test_school_paper import fake_llm

PW = "hunter22!"


@pytest.fixture(autouse=True)
def _fake_model(no_rate_limit):
    jobs.set_llm_factory(lambda: fake_llm())
    yield
    jobs.set_llm_factory(None)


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


async def _exam(client, teacher, **overrides):
    body = {"title": "Ôn tập cuối học kì II", "subject": "toan", "term": "cuoi_hk2", "mode": "ai", "n_questions": 10,
            **overrides}
    res = await client.post("/api/teacher/exams", headers=teacher, json=body)
    assert res.status_code == 201, res.text
    await jobs.drain()
    res = await client.get(f"/api/teacher/exams/{res.json()['id']}", headers=teacher)
    return res.json()


async def test_admin_manages_teachers_classes_and_pupils(app_client):
    admin, teacher, cls, t = await _school(app_client)
    me = await app_client.get("/api/auth/me", headers=teacher)
    assert me.json()["role"] == "Teacher"
    mine = (await app_client.get("/api/teacher/class", headers=teacher)).json()
    assert mine["name"] == "1A" and mine["student_count"] == 3 and mine["ai_subjects"] == ["toan", "tieng_viet"]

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


async def test_roles_are_enforced(app_client):
    admin, teacher, cls, _ = await _school(app_client)
    parent = await _register(app_client, "parent")
    pupil, _ = await _pupil(app_client, cls)
    for headers in (parent, pupil, teacher):
        assert (await app_client.get("/api/admin/school/classes", headers=headers)).status_code == 403
    for headers in (parent, pupil, admin):
        assert (await app_client.get("/api/teacher/class", headers=headers)).status_code == 403
    for headers in (parent, teacher):
        assert (await app_client.get("/api/school/exams", headers=headers)).status_code == 403


async def test_pupil_cannot_change_their_own_profile(app_client):
    _, _, cls, _ = await _school(app_client)
    pupil, _ = await _pupil(app_client, cls)
    me = (await app_client.get("/api/auth/me", headers=pupil)).json()
    assert me["grade_level"] == 1 and me["school_class_id"] == cls["id"]
    res = await app_client.patch("/api/auth/me", headers=pupil, json={"grade_level": 9})
    assert res.status_code == 403


async def test_wrong_pin_and_wrong_class_code(app_client):
    _, _, cls, _ = await _school(app_client)
    prof = (await app_client.post("/api/school/class-login/profiles", json={"class_code": cls["join_code"]})).json()
    sid = prof["students"][0]["id"]
    bad = await app_client.post("/api/school/class-login", json={"class_code": cls["join_code"], "student_id": sid,
                                                                 "pin": "9999"})
    assert bad.status_code == 401
    assert (await app_client.post("/api/school/class-login/profiles", json={"class_code": "ZZZZZZ"})).status_code == 404


async def test_ai_blueprint_rejected_three_times_falls_back_to_the_teacher(app_client):
    _, teacher, _, _ = await _school(app_client)
    exam = await _exam(app_client, teacher)
    assert exam["status"] == "blueprint_ready" and exam["ai_tries_used"] == 1 and exam["can_reject"]
    bp = exam["blueprint"]
    assert bp["errors"] == [] and bp["matrix"]["total"]["points"] == 10.0
    assert sum(s["count"] for s in bp["spec"]) == bp["matrix"]["total"]["count"] == 10

    for expected_used in (2, 3):
        res = await app_client.post(f"/api/teacher/exams/{exam['id']}/blueprint/reject", headers=teacher,
                                    json={"note": "Thêm câu về đo độ dài"})
        assert res.status_code == 200, res.text
        await jobs.drain()
        exam = (await app_client.get(f"/api/teacher/exams/{exam['id']}", headers=teacher)).json()
        assert exam["status"] == "blueprint_ready" and exam["ai_tries_used"] == expected_used

    res = await app_client.post(f"/api/teacher/exams/{exam['id']}/blueprint/reject", headers=teacher, json={})
    exam = res.json()
    assert exam["status"] == "draft" and exam["ai_tries_left"] == 0 and exam["blueprint"] is not None
    assert len(exam["reject_notes"]) == 3
    again = await app_client.post(f"/api/teacher/exams/{exam['id']}/blueprint/generate", headers=teacher)
    assert again.status_code == 409

    # The teacher writes it, starting from the last proposal.
    rows = [{k: r[k] for k in ("outcome", "level", "count")} for r in exam["blueprint"]["rows"]]
    res = await app_client.put(f"/api/teacher/exams/{exam['id']}/blueprint", headers=teacher, json={"rows": rows})
    assert res.status_code == 200 and res.json()["blueprint"]["errors"] == []
    res = await app_client.post(f"/api/teacher/exams/{exam['id']}/blueprint/approve", headers=teacher)
    assert res.json()["status"] == "blueprint_approved"


async def test_out_of_scope_teacher_blueprint_cannot_be_approved(app_client):
    _, teacher, _, _ = await _school(app_client)
    exam = await _exam(app_client, teacher, mode="manual", term="giua_hk1")
    assert exam["status"] == "draft"
    res = await app_client.put(f"/api/teacher/exams/{exam['id']}/blueprint", headers=teacher, json={"rows": [
        {"outcome": "T1.SO.09", "level": "M1", "count": 4}]})           # phạm vi 100 before it is taught
    assert any("phạm vi" in e for e in res.json()["blueprint"]["errors"])
    res = await app_client.post(f"/api/teacher/exams/{exam['id']}/blueprint/approve", headers=teacher)
    assert res.status_code == 422


async def test_full_flow_pupils_take_the_test_and_the_teacher_sees_statistics(app_client):
    _, teacher, cls, _ = await _school(app_client)
    exam = await _exam(app_client, teacher)
    eid = exam["id"]
    await app_client.post(f"/api/teacher/exams/{eid}/blueprint/approve", headers=teacher)
    res = await app_client.post(f"/api/teacher/exams/{eid}/paper/generate", headers=teacher)
    assert res.json()["status"] == "generating"
    await jobs.drain()
    exam = (await app_client.get(f"/api/teacher/exams/{eid}", headers=teacher)).json()
    assert exam["status"] == "paper_ready" and exam["check"]["ok"], exam["check"]
    assert len(exam["items"]) == 10 and all(it.get("guide") for it in exam["items"])

    pupil, _ = await _pupil(app_client, cls)
    assert (await app_client.get("/api/school/exams", headers=pupil)).json() == []      # not published yet

    # A teacher edit that breaks the key blocks publishing until fixed.
    items = exam["items"]
    broken = [dict(it) for it in items]
    target = next(it for it in broken if it["type"] == "mcq")
    target["answer"] = len(target["options"])          # points at no option
    res = await app_client.put(f"/api/teacher/exams/{eid}/paper", headers=teacher, json={"items": broken})
    assert not res.json()["check"]["ok"]
    assert (await app_client.post(f"/api/teacher/exams/{eid}/publish", headers=teacher)).status_code == 422
    res = await app_client.put(f"/api/teacher/exams/{eid}/paper", headers=teacher, json={"items": items})
    assert res.json()["check"]["ok"]
    assert (await app_client.post(f"/api/teacher/exams/{eid}/publish", headers=teacher)).json()["status"] == \
        "published"

    listed = (await app_client.get("/api/school/exams", headers=pupil)).json()
    assert listed[0]["id"] == eid and listed[0]["open"] and listed[0]["questions"] == 10
    shown = (await app_client.get(f"/api/school/exams/{eid}", headers=pupil)).json()
    assert all("answer" not in it and "guide" not in it for it in shown["items"])

    perfect = {str(it["no"]): it["answer"] for it in items}
    res = await app_client.post(f"/api/school/exams/{eid}/submit", headers=pupil, json={"answers": perfect})
    assert res.status_code == 200 and res.json()["score"] == 10 and res.json()["first"]
    res = await app_client.post(f"/api/school/exams/{eid}/submit", headers=pupil, json={"answers": {}})
    assert res.json()["score"] == 0 and not res.json()["first"]

    pupil2, _ = await _pupil(app_client, cls, 1)
    await app_client.post(f"/api/school/exams/{eid}/submit", headers=pupil2, json={"answers": {}})

    st = (await app_client.get(f"/api/teacher/exams/{eid}/stats", headers=teacher)).json()
    assert st["summary"]["class_size"] == 3 and st["summary"]["done"] == 2
    assert st["summary"]["average"] == 5.0           # first attempts: 10 and 0
    assert st["summary"]["average_best"] == 5.0
    assert {b["code"]: b["count"] for b in st["bands"]}["9_10"] == 1
    assert [lv["level"] for lv in st["levels"]] == ["M1", "M2", "M3"]
    table = (await app_client.get("/api/teacher/stats/students", headers=teacher)).json()
    assert table["exams"][0]["id"] == eid and len(table["rows"]) == 3

    await app_client.post(f"/api/teacher/exams/{eid}/close", headers=teacher)
    res = await app_client.post(f"/api/school/exams/{eid}/submit", headers=pupil, json={"answers": perfect})
    assert res.status_code == 409

    doc = await app_client.get(f"/api/teacher/exams/{eid}/export", headers=teacher)
    assert doc.status_code == 200 and doc.content[:2] == b"PK"


async def test_teacher_cannot_open_another_class_exam(app_client):
    admin, teacher, _, _ = await _school(app_client)
    exam = await _exam(app_client, teacher)
    await app_client.post("/api/admin/school/teachers", headers=admin,
                          json={"email": "thay.binh@example.com", "full_name": "Trần Bình", "password": PW})
    t2 = [t for t in (await app_client.get("/api/admin/school/teachers", headers=admin)).json()
          if t["email"] == "thay.binh@example.com"][0]
    await app_client.post("/api/admin/school/classes", headers=admin, json={"name": "1B", "grade": 1,
                                                                            "teacher_id": t2["id"]})
    other = await _login(app_client, "thay.binh@example.com")
    assert (await app_client.get(f"/api/teacher/exams/{exam['id']}", headers=other)).status_code == 404


async def test_ai_failure_does_not_use_up_a_try(app_client):
    _, teacher, _, _ = await _school(app_client)

    def broken(prompt, schema, temperature):
        raise RuntimeError("model down")
    jobs.set_llm_factory(lambda: broken)
    exam = await _exam(app_client, teacher)
    assert exam["status"] == "draft" and exam["ai_tries_used"] == 0 and exam["job_error"]
    jobs.set_llm_factory(lambda: fake_llm())
    res = await app_client.post(f"/api/teacher/exams/{exam['id']}/blueprint/generate", headers=teacher)
    assert res.status_code == 200
    await jobs.drain()
    exam = (await app_client.get(f"/api/teacher/exams/{exam['id']}", headers=teacher)).json()
    assert exam["status"] == "blueprint_ready" and exam["ai_tries_used"] == 1


async def test_teacher_sees_practice_mastery_per_topic(app_client):
    _, teacher, cls, _ = await _school(app_client, pupils=2)
    empty = (await app_client.get("/api/teacher/stats/mastery", headers=teacher)).json()
    assert empty["topics"] == [] and len(empty["rows"]) == 2

    # Pupil 1 practises one math topic twice, all right; pupil 2 only once (not enough to estimate).
    for index, rounds in ((0, 2), (1, 1)):
        pupil, _ = await _pupil(app_client, cls, index)
        for _ in range(rounds):
            session = (await app_client.post("/api/kids/math/start", headers=pupil, json={"topic": "m1_dem"})).json()
            answers = [{"id": it["id"], "given": it["answer"]} for it in session["items"][:3]]
            await app_client.post("/api/kids/math/finish", headers=pupil, json={"answers": answers})

    table = (await app_client.get("/api/teacher/stats/mastery", headers=teacher)).json()
    assert [t["topic"] for t in table["topics"]] == ["m1_dem"]   # only topics someone has enough answers in
    topic = table["topics"][0]
    assert topic["label"].startswith("Toán") and topic["pupils"] == 1 and topic["weak"] == 0
    cells = {r["name"]: r["cells"][0] for r in table["rows"]}
    assert cells["Bé 1"]["percent"] > 50 and cells["Bé 1"]["answers"] == 6 and cells["Bé 1"]["level"]
    assert cells["Bé 2"] == {"topic": "m1_dem", "percent": None, "answers": 0, "level": None}
    assert topic["average"] == cells["Bé 1"]["percent"]

    pupil, _ = await _pupil(app_client, cls, 0)
    assert (await app_client.get("/api/teacher/stats/mastery", headers=pupil)).status_code == 403


async def test_a_question_with_several_blanks_from_editor_to_score(app_client):
    _, teacher, cls, _ = await _school(app_client)
    exam = await _exam(app_client, teacher)
    eid = exam["id"]
    rows = [{"outcome": o, "level": lv, "count": 1, "item_points": [2.5]} for o, lv in
            (("T1.SO.02", "M2"), ("T1.SO.04", "M1"), ("T1.SO.06", "M3"), ("T1.SO.06", "M2"))]
    res = await app_client.put(f"/api/teacher/exams/{eid}/blueprint", headers=teacher, json={"rows": rows})
    assert res.status_code == 200, res.text
    await app_client.post(f"/api/teacher/exams/{eid}/blueprint/approve", headers=teacher)
    await app_client.post(f"/api/teacher/exams/{eid}/paper/generate", headers=teacher)
    await jobs.drain()
    exam = (await app_client.get(f"/api/teacher/exams/{eid}", headers=teacher)).json()
    many = next(it for it in exam["items"] if it["outcome"] == "T1.SO.04")
    assert many["type"] == "dien_nhieu" and len(many["answer"]) == 5            # 2.5 points: five blanks of 0.5

    many.update(statements=["1 + 1 = ?", "2 + 2 = ?", "3 + 3 = ?", "4 + 4 = ?", "5 + 5 = ?"], answer=[2, 4, 6, 8, 9])
    res = await app_client.put(f"/api/teacher/exams/{eid}/paper", headers=teacher, json={"items": exam["items"]})
    assert not res.json()["check"]["ok"] and "5 + 5 = 9 không đúng" in res.text
    many["answer"][4] = 10
    res = await app_client.put(f"/api/teacher/exams/{eid}/paper", headers=teacher, json={"items": exam["items"]})
    assert res.json()["check"]["ok"], res.json()["check"]
    assert (await app_client.post(f"/api/teacher/exams/{eid}/publish", headers=teacher)).status_code == 200

    pupil, _ = await _pupil(app_client, cls)
    res = await app_client.post(f"/api/school/exams/{eid}/submit", headers=pupil,
                                json={"answers": {str(many["no"]): ["2", "4", None, "8", "1"]}})
    seen = next(it for it in res.json()["items"] if it["no"] == many["no"])
    assert res.json()["score"] == 2 and seen["earned"] == 1.5 and seen["given"] == [2, 4, None, 8, 1] and not seen["correct"]
    stats = (await app_client.get(f"/api/teacher/exams/{eid}/stats", headers=teacher)).json()
    assert next(q for q in stats["questions"] if q["no"] == many["no"])["success"] == 60
