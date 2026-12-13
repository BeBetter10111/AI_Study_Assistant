"""Admin search across classes and the semester ranking (app/api/endpoints/school_admin.py, app/school/stats.py)."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

import app.core.database as coredb
from app.api.endpoints.school_admin import SEARCH_LIMIT, fold
from app.models.models import ClassExam, ClassExamAttempt
from app.school import stats
from tests.test_school_api import PW, _bearer, _register

T0 = datetime(2026, 10, 1, tzinfo=timezone.utc)


# --- pure ranking ---------------------------------------------------------------------------------------------------
def _attempt(exam, pupil, score, minutes):
    return {"exam_id": exam, "student_id": pupil, "score": score, "submitted_at": T0 + timedelta(minutes=minutes)}


def test_average_uses_first_attempts_only():
    exams = [{"id": "e1"}, {"id": "e2"}]
    attempts = [_attempt("e1", "a", 4, 0), _attempt("e1", "a", 10, 5),   # retake does not count
                _attempt("e2", "a", 8, 1), _attempt("e1", "b", 9, 2)]
    avg = stats.pupil_averages(exams, attempts)
    assert avg == {"a": {"average": 6.0, "taken": 2}, "b": {"average": 9.0, "taken": 1}}


def test_ties_share_a_rank_and_stay_in_the_top():
    entries = [{"name": n, "average": a, "taken": 1} for n, a in
               (("An", 9.0), ("Bình", 8.0), ("Chi", 7.0), ("Dung", 7.0), ("Em", 6.0))]
    top = stats.top_ranked(entries, 3)
    assert [(e["name"], e["rank"]) for e in top] == [("An", 1), ("Bình", 2), ("Chi", 3), ("Dung", 3)]
    two = stats.top_ranked([{"name": "X", "average": 5.0, "taken": 1}, {"name": "Y", "average": 5.0, "taken": 1},
                            {"name": "Z", "average": 4.0, "taken": 1}], 1)
    assert [e["rank"] for e in two] == [1, 1]


def test_ranking_per_class_and_overall():
    classes = [{"id": "c1", "name": "1A"}, {"id": "c2", "name": "1B"}]
    exams = [{"id": "e1", "class_id": "c1"}, {"id": "e2", "class_id": "c2"}]
    pupils = [{"id": p, "name": p, "class_id": c} for p, c in (("a", "c1"), ("b", "c1"), ("n", "c1"), ("x", "c2"))]
    attempts = [_attempt("e1", "a", 7, 0), _attempt("e1", "b", 9, 0), _attempt("e2", "x", 8, 0)]
    out = stats.semester_ranking(classes, exams, pupils, attempts, top=3)
    assert [(e["name"], e["rank"]) for e in out["overall"]] == [("b", 1), ("x", 2), ("a", 3)]
    first = out["classes"][0]
    assert first["name"] == "1A" and first["assigned"] == 1 and first["ranked"] == 2   # "n" took nothing
    assert [e["name"] for e in first["top"]] == ["b", "a"] and first["top"][0]["class_name"] == "1A"


def test_fold_ignores_case_and_accents():
    assert fold("Lê Hải") == "le hai" and fold("ĐỨC") == "duc"


# --- endpoints -------------------------------------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _no_limits(no_rate_limit):
    yield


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


async def _exams(class_ids, pupils):
    """1A: HK1 toán (Lê Hải 9 then 10, Chí Hải 7), HK1 tiếng Việt (Lê Hải 6), a draft (Văn Quy 10), HK2 (Văn Quy 10);
    1B: HK1 toán (Hải Đăng 8)."""
    async with coredb.async_session() as s:
        def exam(cls, term, subject="toan", status="published"):
            e = ClassExam(id=uuid.uuid4(), class_id=uuid.UUID(class_ids[cls]), subject=subject, term=term,
                          status=status, title=f"{cls} {term} {subject}")
            s.add(e)
            return e

        def took(e, name, score, minutes=0):
            s.add(ClassExamAttempt(exam_id=e.id, student_id=uuid.UUID(pupils[name]), score=score,
                                   submitted_at=T0 + timedelta(minutes=minutes)))

        math1 = exam("1A", "giua_hk1")
        viet1 = exam("1A", "cuoi_hk1", "tieng_viet")
        draft = exam("1A", "cuoi_hk1", status="draft")
        hk2 = exam("1A", "giua_hk2")
        math1b = exam("1B", "cuoi_hk1", status="closed")
        await s.flush()
        took(math1, "Lê Hải", 9), took(math1, "Lê Hải", 10, 5), took(math1, "Chí Hải", 7)
        took(viet1, "Lê Hải", 6), took(draft, "Văn Quy", 10), took(hk2, "Văn Quy", 10)
        took(math1b, "Hải Đăng", 8)
        await s.commit()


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


async def test_semester_ranking(app_client):
    admin, ids, pupils = await _setup(app_client)
    await _exams(ids, pupils)

    hk1 = (await app_client.get("/api/admin/school/rankings", headers=admin,
                                params={"school_year": "2026-2027", "semester": 1, "grade": 1})).json()
    assert hk1["exams"] == 3                                    # the draft and HK2 tests are left out
    overall = [(e["name"], e["average"], e["rank"]) for e in hk1["overall"]]
    assert overall == [("Hải Đăng", 8.0, 1), ("Lê Hải", 7.5, 2), ("Chí Hải", 7.0, 3)]   # Lê Hải: (9 + 6) / 2
    a1 = next(c for c in hk1["classes"] if c["name"] == "1A")
    assert a1["assigned"] == 2 and a1["ranked"] == 2            # Văn Quy took no HK1 test
    assert a1["top"][0]["taken"] == 2 and a1["top"][0]["assigned"] == 2

    maths = (await app_client.get("/api/admin/school/rankings", headers=admin,
                                  params={"semester": 1, "grade": 1, "subject": "toan"})).json()
    assert [(e["name"], e["average"]) for e in maths["overall"]] == [("Lê Hải", 9.0), ("Hải Đăng", 8.0),
                                                                    ("Chí Hải", 7.0)]
    hk2 = (await app_client.get("/api/admin/school/rankings", headers=admin, params={"semester": 2})).json()
    assert [e["name"] for e in hk2["overall"]] == ["Văn Quy"]
    top1 = (await app_client.get("/api/admin/school/rankings", headers=admin,
                                 params={"semester": 1, "grade": 1, "top": 1})).json()
    assert [e["name"] for e in top1["overall"]] == ["Hải Đăng"]
    assert {c["name"] for c in hk1["classes"]} == {"1A", "1B"}  # grade 1 only


async def test_teacher_score_table_by_semester(app_client):
    admin, ids, pupils = await _setup(app_client)
    t = await app_client.post("/api/admin/school/teachers", headers=admin,
                              json={"email": "gv@example.com", "full_name": "Cô Mai", "password": PW})
    await app_client.patch(f"/api/admin/school/classes/{ids['1A']}", headers=admin, json={"teacher_id": t.json()["id"]})
    await _exams(ids, pupils)
    res = await app_client.post("/api/auth/login", json={"identifier": "gv@example.com", "password": PW})
    teacher = _bearer(res.json()["access_token"])
    every = (await app_client.get("/api/teacher/stats/students", headers=teacher)).json()
    hk1 = (await app_client.get("/api/teacher/stats/students", headers=teacher, params={"semester": 1})).json()
    hk2 = (await app_client.get("/api/teacher/stats/students", headers=teacher, params={"semester": 2})).json()
    assert len(every["exams"]) == 3 and len(hk1["exams"]) == 2 and len(hk2["exams"]) == 1
