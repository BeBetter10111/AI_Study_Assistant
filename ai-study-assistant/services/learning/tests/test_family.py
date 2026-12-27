"""The parent's side of a child account: linking, daily limit, report, alerts. Turns and safety events of the chat come
from the study service as events."""
import json
import uuid
from datetime import timedelta

import pytest
from asa_common.events import CHILD_SAFETY, CHILD_TURN, SAFETY_MAIL
from sqlalchemy import select

import app.core.database as coredb
from app.api.endpoints import kids_writing
from app.config import settings
from app.kids import family
from app.models import EventOutbox, SafetyAlert
from tests.family_fixtures import PW, linked_child, school_with_pupil
from tests.family_fixtures import bearer as _bearer

KID = {"name": "Bé An", "grade_level": 2, "avatar": "🐰", "pin": "1234", "textbook_series": "ket_noi"}
LINK = "/api/family/children/link"
SAD, HURT = family.CATEGORY_LABELS["self_harm"], family.CATEGORY_LABELS["abuse"]
TOKEN = {"Authorization": "Bearer test-learning-token"}


@pytest.fixture(autouse=True)
def _no_limits(no_rate_limit):
    yield


async def _parent(client, name="mom"):
    res = await client.post("/api/auth/register", json={"username": name, "email": f"{name}@example.com",
                                                        "password": PW, "full_name": "Mẹ"})
    return _bearer(res.json()["access_token"])


async def _child(client, parent, **overrides):
    return await linked_child(client, parent, **{**KID, **overrides})


async def _session(client, parent, child_id):
    res = await client.post(f"/api/family/children/{child_id}/session", headers=parent)
    assert res.status_code == 200, res.text
    return res.json()


async def _report(client, parent, kid):
    res = await client.get(f"/api/family/children/{kid['id']}/report", headers=parent)
    assert res.status_code == 200, res.text
    return res.json()


async def _start(client, kid, question="", limit=None):
    res = await client.post("/internal/v1/chat/start", headers=TOKEN, json={
        "id": kid["id"], "grade": 2, "daily_limit_min": limit, "question": question})
    assert res.status_code == 200, res.text
    return res.json()


# --- Linking children -------------------------------------------------------------------------------------------
async def test_parent_links_and_unlinks_a_pupil(app_client):
    cls, student = await school_with_pupil(app_client)
    parent, other = await _parent(app_client), await _parent(app_client, "dad2")
    body = {"class_code": cls["join_code"], "student_id": student["id"], "pin": "1234"}
    wrong = await app_client.post(LINK, headers=parent, json={**body, "pin": "0000"})
    assert wrong.status_code == 401 and "PIN" in wrong.json()["detail"]
    assert (await app_client.post(LINK, headers=parent, json={**body, "class_code": "ZZZZZZ"})).status_code == 404

    res = await app_client.post(LINK, headers=parent, json=body)
    assert res.status_code == 200, res.text
    assert res.json()["id"] == student["id"] and res.json()["name"] == "Bé An" and res.json()["grade_level"] == 1
    listed = (await app_client.get("/api/family/children", headers=parent)).json()
    assert [c["id"] for c in listed] == [student["id"]] and "pin" not in json.dumps(listed)
    assert (await app_client.post(LINK, headers=other, json=body)).status_code == 409
    await _report(app_client, parent, student)

    assert (await app_client.delete(f"/api/family/children/{student['id']}", headers=parent)).status_code == 204
    assert (await app_client.get("/api/family/children", headers=parent)).json() == []


async def test_school_learner_and_child_cannot_manage_children(app_client):
    res = await app_client.post("/api/auth/register", json={"username": "pupil", "email": "p@example.com",
                                                            "password": PW, "grade_level": 4})
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])
    for headers in (_bearer(res.json()["access_token"]), child):
        assert (await app_client.get("/api/family/children", headers=headers)).status_code == 403


async def test_parents_can_no_longer_create_child_accounts(app_client):
    parent = await _parent(app_client)
    assert (await app_client.post("/api/family/children", headers=parent, json=KID)).status_code == 405


async def test_other_parent_cannot_see_or_change_a_child(app_client):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    other = await _parent(app_client, "dad2")
    assert (await app_client.get(f"/api/family/children/{kid['id']}/report", headers=other)).status_code == 404
    assert (await app_client.patch(f"/api/family/children/{kid['id']}", headers=other,
                                   json={"daily_limit_min": 30})).status_code == 404
    assert (await app_client.delete(f"/api/family/children/{kid['id']}", headers=other)).status_code == 404
    assert (await app_client.get("/api/family/children", headers=other)).json() == []


async def test_parent_sets_only_the_daily_limit(app_client):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    res = await app_client.patch(f"/api/family/children/{kid['id']}", headers=parent,
                                 json={"name": "An", "grade_level": 3, "daily_limit_min": 30, "pin": "9999"})
    assert res.status_code == 200
    assert res.json()["daily_limit_min"] == 30 and res.json()["name"] == "Bé An" and res.json()["grade_level"] == 2
    res = await app_client.patch(f"/api/family/children/{kid['id']}", headers=parent, json={"daily_limit_min": 0})
    assert res.json()["daily_limit_min"] is None
    for bad in (5, 500):
        res = await app_client.patch(f"/api/family/children/{kid['id']}", headers=parent, json={"daily_limit_min": bad})
        assert res.status_code == 422


async def test_heartbeat_counts_time_once_per_interval(app_client):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent, daily_limit_min=10)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])

    first = (await app_client.post("/api/family/kid/heartbeat", headers=child)).json()
    second = (await app_client.post("/api/family/kid/heartbeat", headers=child)).json()  # another tab, same minute
    assert first["used_min"] == 1 and second["used_min"] == 1
    assert first["limit_min"] == 10 and first["remaining_min"] == 9 and first["time_up"] is False


# --- What the study service asks before a child's question is answered ---------------------------------------------
async def test_daily_limit_stops_the_chat(app_client, monkeypatch):
    monkeypatch.setattr(settings, "kid_heartbeat_s", 600)   # one beat = 10 minutes
    parent = await _parent(app_client)
    kid = await _child(app_client, parent, daily_limit_min=10)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])
    assert (await _start(app_client, kid, "Cây cần gì để sống?", limit=10)) == {"intent": None, "answer": None}

    status = (await app_client.post("/api/family/kid/heartbeat", headers=child)).json()
    assert status["time_up"] is True and status["remaining_min"] == 0
    # Time first: a worksheet request is refused too.
    assert await _start(app_client, kid, "Cho em 5 bài tính cộng", limit=10) == {
        "intent": "time_up", "answer": family.TIME_UP_REPLY}
    assert (await _start(app_client, kid, "Cho em 5 bài tính cộng"))["intent"] == "homework_worksheet"      # no limit


async def test_chat_start_needs_the_service_token(app_client):
    assert (await app_client.post("/internal/v1/chat/start", json={})).status_code == 403


# --- Reports, stars, alerts ---------------------------------------------------------------------------------------
async def test_report_counts_questions_hints_and_correct_answers_with_stars(app_client, accounts, recent_questions):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    recent_questions[kid["id"]] = [{"text": "15 - 7 bằng mấy?", "at": "2026-12-01T10:00:00Z"}]
    for intent in ("homework_hint", "homework_correct"):
        await accounts.on_event(CHILD_TURN, {"user_id": kid["id"], "intent": intent})

    report = await _report(app_client, parent, kid)
    today = report["days"][-1]
    assert len(report["days"]) == 7
    assert today["questions"] == 2 and today["hints"] == 1 and today["correct"] == 1
    assert report["child"]["stars"] == 1
    assert [q["text"] for q in report["recent_questions"]] == ["15 - 7 bằng mấy?"]
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])
    assert (await app_client.get("/api/family/kid/status", headers=child)).json()["stars"] == 1


async def _mails():
    """The e-mails the identity service is asked to send, oldest first: (child, label)."""
    async with coredb.async_session() as db:
        rows = (await db.scalars(select(EventOutbox).order_by(EventOutbox.created_at))).all()
    for row in rows:
        assert row.type == SAFETY_MAIL and set(row.payload) == {"child_id", "category", "label", "when"}
        assert "muốn chết" not in json.dumps(row.payload, ensure_ascii=False)
    return [(row.payload["child_id"], row.payload["label"]) for row in rows]


@pytest.mark.parametrize("category,label", [("self_harm", SAD), ("abuse", HURT), ("personal_info", None)])
async def test_safety_alert_reaches_the_parent(app_client, accounts, category, label):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    await accounts.on_event(CHILD_SAFETY, {"user_id": kid["id"], "category": category, "linked": True})

    assert (await app_client.get("/api/family/children", headers=parent)).json()[0]["unread_alerts"] == 1
    report = await _report(app_client, parent, kid)
    alert = report["alerts"][0]
    assert alert["category"] == category and alert["serious"] is bool(label) and alert["seen"] is False
    assert report["days"][-1]["safety"] == 1
    assert await _mails() == ([(kid["id"], label)] if label else [])      # serious -> e-mail

    await app_client.post(f"/api/family/children/{kid['id']}/alerts/seen", headers=parent)
    assert (await app_client.get("/api/family/children", headers=parent)).json()[0]["unread_alerts"] == 0


async def test_pupil_without_a_parent_is_counted_but_leaves_no_alert(app_client, accounts):
    await accounts.on_event(CHILD_SAFETY, {"user_id": str(uuid.uuid4()), "category": "self_harm", "linked": False})
    async with coredb.async_session() as db:
        assert (await db.scalars(select(SafetyAlert))).all() == []
    assert await _mails() == []


async def test_the_alert_and_its_mail_are_saved_together_or_not_at_all(app_client):
    async with coredb.async_session() as db:
        await family.add_safety(db, uuid.uuid4(), "abuse", linked=True)
        await db.rollback()
    async with coredb.async_session() as db:
        assert (await db.scalars(select(SafetyAlert))).all() == []
    assert await _mails() == []


async def test_writing_task_alerts_the_parent_once_per_draft(app_client, accounts):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])

    async def send(step, text):
        res = await app_client.post(f"/api/kids/writing/{step}", headers=child,
                                    json={"prompt": "wr_vat_nuoi", "text": text})
        assert res.status_code == 200 and res.json()["safety"], res.text

    sad = "Em buồn lắm. Em muốn chết."
    await send("check", sad)
    await send("check", sad)          # same draft again, then handed in: still one alert
    await send("done", sad)
    data = await _report(app_client, parent, kid)
    assert [a["category"] for a in data["alerts"]] == ["self_harm"] and data["days"][-1]["safety"] == 1
    assert "muốn chết" not in json.dumps(data, ensure_ascii=False)
    assert accounts.mails == [("mom@example.com", "Bé An", SAD)]

    await send("check", "Chú hàng xóm sờ vào người em.")          # another kind of event is a new alert
    assert {a["category"] for a in (await _report(app_client, parent, kid))["alerts"]} == {"self_harm", "abuse"}
    assert [m[2] for m in accounts.mails] == [SAD, HURT]

    await accounts.on_event(CHILD_SAFETY, {"user_id": kid["id"], "category": "self_harm", "linked": True})
    assert [m[2] for m in accounts.mails] == [SAD, HURT, SAD]     # chat always alerts


async def test_writing_alert_repeats_after_the_quiet_time(app_client, accounts, monkeypatch):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])
    monkeypatch.setattr(kids_writing, "ALERT_REPEAT_AFTER", timedelta(microseconds=1))
    for _ in range(2):
        await app_client.post("/api/kids/writing/check", headers=child,
                              json={"prompt": "wr_vat_nuoi", "text": "Em muốn chết."})
    assert len(accounts.mails) == 2
