"""Family accounts: a parent links the pupil account the admin made, a child signs in with avatar + PIN, daily limits,
reports, alerts."""
import json
from datetime import timedelta
from fractions import Fraction

import pytest

import app.api.endpoints.chat as chat_module
from app.agent.tools.math_tool import MathResult
from app.api.endpoints import kids_writing
from app.api.security.rate_limiter import limiter
from app.config import settings
from app.kids import family
from app.kids import homework as hw
from tests.family_fixtures import linked_child, school_with_pupil

PW = "parentpassword1"
KID = {"name": "Bé An", "grade_level": 2, "avatar": "🐰", "pin": "1234", "textbook_series": "ket_noi"}
LINK = "/api/family/children/link"


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(settings, "semantic_cache_enabled", False)
    monkeypatch.setattr(chat_module.vector_store, "search_similar_chunks", lambda **k: [])
    monkeypatch.setattr(chat_module.llm_engine, "generate_rag_response_strict",
                        lambda *a, **k: "Đề bài cho biết gì, và hỏi gì nhỉ?")

    def evaluate(expression, timeout_s=None):
        try:
            value = eval(expression, {"__builtins__": {}})  # test-only: expressions come from the cases below
        except Exception as exc:  # noqa: BLE001
            return MathResult(ok=False, expression=expression, error=str(exc))
        return MathResult(ok=True, expression=expression, result=str(Fraction(value).limit_denominator()))

    monkeypatch.setattr(hw.math_tool, "evaluate", evaluate)


@pytest.fixture
def emails(monkeypatch):
    sent = []
    monkeypatch.setattr(family, "_email_parent", lambda to, name, category: sent.append((to, name, category)))
    return sent


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


async def _parent(client, name="mom"):
    res = await client.post("/api/auth/register", json={"username": name, "email": f"{name}@example.com",
                                                          "password": PW, "full_name": "Mẹ"})
    assert res.status_code == 201, res.text
    return _bearer(res.json()["access_token"])


async def _child(client, parent, **overrides):
    return await linked_child(client, parent, **{**KID, **overrides})


async def _link(client, parent, cls, student, pin="1234"):
    return await client.post(LINK, headers=parent, json={"class_code": cls["join_code"], "student_id": student["id"],
                                                         "pin": pin})


async def _session(client, parent, child_id):
    res = await client.post(f"/api/family/children/{child_id}/session", headers=parent)
    assert res.status_code == 200, res.text
    return res.json()


def _events(response):
    return [json.loads(line[5:]) for line in response.text.split("\n\n") if line.startswith("data:")]


async def _ask(client, headers, question, history=()):
    res = await client.post("/api/chat/query/stream", headers=headers,
                            json={"question": question, "history": list(history)})
    return _events(res)[-1]["data"]


# --- Linking children -------------------------------------------------------------------------------------------
async def test_parent_links_the_pupil_account_the_admin_made(app_client):
    admin, cls, (student,) = await school_with_pupil(app_client)
    parent = await _parent(app_client)
    res = await _link(app_client, parent, cls, student)
    assert res.status_code == 200, res.text
    kid = res.json()
    assert kid["id"] == student["id"] and kid["name"] == "Bé An" and kid["grade_level"] == 1
    listed = (await app_client.get("/api/family/children", headers=parent)).json()
    assert [c["id"] for c in listed] == [student["id"]]
    assert "pin" not in json.dumps(listed)
    assert (await app_client.get(f"/api/family/children/{kid['id']}/report", headers=parent)).status_code == 200
    # Linking again is harmless; the admin sees the link.
    assert (await _link(app_client, parent, cls, student)).status_code == 200
    pupils = (await app_client.get(f"/api/admin/school/classes/{cls['id']}", headers=admin)).json()["students"]
    assert pupils[0]["parent_linked"] is True


async def test_parents_can_no_longer_create_child_accounts(app_client):
    parent = await _parent(app_client)
    assert (await app_client.post("/api/family/children", headers=parent, json=KID)).status_code == 405


async def test_link_needs_the_right_class_code_pupil_and_pin(app_client, monkeypatch):
    monkeypatch.setattr(settings, "kid_pin_max_failures", 3)
    _, cls, (student,) = await school_with_pupil(app_client)
    parent = await _parent(app_client)
    body = {"class_code": cls["join_code"], "student_id": student["id"], "pin": "1234"}
    assert (await app_client.post(LINK, headers=parent, json={**body, "class_code": "ZZZZZZ"})).status_code == 404
    assert (await app_client.post(LINK, headers=parent, json={**body, "student_id": "nope"})).status_code == 404
    other = await linked_child(app_client, await _parent(app_client, "dad2"))   # exists, but in no class
    assert (await app_client.post(LINK, headers=parent, json={**body, "student_id": other["id"]})).status_code == 404
    for _ in range(3):
        assert (await app_client.post(LINK, headers=parent, json={**body, "pin": "0000"})).status_code == 401
    assert (await app_client.post(LINK, headers=parent, json=body)).status_code == 423     # locked, like class sign-in
    assert (await app_client.get("/api/family/children", headers=parent)).json() == []


async def test_a_pupil_has_one_parent_until_unlinked(app_client):
    admin, cls, (student,) = await school_with_pupil(app_client)
    mom, dad = await _parent(app_client), await _parent(app_client, "dad2")
    assert (await _link(app_client, mom, cls, student)).status_code == 200
    assert (await _link(app_client, dad, cls, student)).status_code == 409
    res = await app_client.post(f"/api/admin/school/students/{student['id']}/unlink-parent", headers=admin)
    assert res.status_code == 200 and res.json()["parent_linked"] is False
    assert (await _link(app_client, dad, cls, student)).status_code == 200
    assert (await app_client.get("/api/family/children", headers=mom)).json() == []


async def test_family_size_is_capped(app_client, monkeypatch):
    monkeypatch.setattr(settings, "family_max_children", 1)
    _, cls, students = await school_with_pupil(app_client, pupils=2)
    parent = await _parent(app_client)
    assert (await _link(app_client, parent, cls, students[0])).status_code == 200
    assert (await _link(app_client, parent, cls, students[1], pin="2001")).status_code == 409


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


async def test_unlink_keeps_the_pupil_account(app_client):
    _, cls, (student,) = await school_with_pupil(app_client)
    parent = await _parent(app_client)
    await _link(app_client, parent, cls, student)
    await app_client.patch(f"/api/family/children/{student['id']}", headers=parent, json={"daily_limit_min": 30})
    assert (await app_client.delete(f"/api/family/children/{student['id']}", headers=parent)).status_code == 204
    assert (await app_client.get("/api/family/children", headers=parent)).json() == []
    res = await app_client.post("/api/school/class-login", json={"class_code": cls["join_code"],
                                                                 "student_id": student["id"], "pin": "1234"})
    assert res.status_code == 200                       # the pupil still signs in at school
    me = (await app_client.get("/api/auth/me", headers=_bearer(res.json()["access_token"]))).json()
    assert me["is_child"] is False and me["daily_limit_min"] is None


async def test_school_learner_and_child_cannot_manage_children(app_client):
    res = await app_client.post("/api/auth/register", json={"username": "pupil", "email": "p@example.com",
                                                             "password": PW, "grade_level": 4})
    pupil = _bearer(res.json()["access_token"])
    _, cls, (student,) = await school_with_pupil(app_client)
    assert (await _link(app_client, pupil, cls, student)).status_code == 403

    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])
    assert (await app_client.get("/api/family/children", headers=child)).status_code == 403


# --- Child accounts ---------------------------------------------------------------------------------------------
async def test_child_session_is_a_locked_down_child_account(app_client):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])

    me = (await app_client.get("/api/auth/me", headers=child)).json()
    assert me["is_child"] is True and me["grade_level"] == 2 and me["avatar"] == "🐰" and me["full_name"] == "Bé An"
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
    assert profiles["children"] == [{"id": kid["id"], "name": "Bé An", "avatar": "🐰"}]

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


# --- Time, reports, stars, alerts ---------------------------------------------------------------------------------
async def test_heartbeat_counts_time_once_per_interval(app_client):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent, daily_limit_min=10)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])

    first = (await app_client.post("/api/family/kid/heartbeat", headers=child)).json()
    second = (await app_client.post("/api/family/kid/heartbeat", headers=child)).json()  # another tab, same minute
    assert first["used_min"] == 1 and second["used_min"] == 1
    assert first["limit_min"] == 10 and first["remaining_min"] == 9 and first["time_up"] is False


async def test_daily_limit_stops_the_chat(app_client, monkeypatch):
    monkeypatch.setattr(settings, "kid_heartbeat_s", 600)   # one beat = 10 minutes
    parent = await _parent(app_client)
    kid = await _child(app_client, parent, daily_limit_min=10)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])

    status = (await app_client.post("/api/family/kid/heartbeat", headers=child)).json()
    assert status["time_up"] is True and status["remaining_min"] == 0
    data = await _ask(app_client, child, "Cây cần gì để sống?")
    assert data["intent"] == "time_up" and data["answer"] == family.TIME_UP_REPLY
    res = await app_client.post("/api/chat/query", headers=child, json={"question": "Cây cần gì để sống?"})
    assert res.json()["intent"] == "time_up"


async def test_report_counts_questions_hints_and_correct_answers_with_stars(app_client):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])

    hint = await _ask(app_client, child, "15 - 7 bằng mấy?")
    assert hint["intent"] == "homework_hint"
    correct = await _ask(app_client, child, "8", [{"role": "user", "content": "15 - 7 bằng mấy?"},
                                                   {"role": "assistant", "content": hint["answer"]}])
    assert correct["intent"] == "homework_correct"

    report = (await app_client.get(f"/api/family/children/{kid['id']}/report", headers=parent)).json()
    today = report["days"][-1]
    assert len(report["days"]) == 7
    assert today["questions"] == 2 and today["hints"] == 1 and today["correct"] == 1
    assert report["child"]["stars"] == 1
    assert (await app_client.get("/api/auth/me", headers=child)).json()["kid_stars"] == 1


async def test_report_lists_recent_questions(app_client):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])
    conversation = (await app_client.post("/api/conversations", headers=child, json={})).json()["id"]
    await app_client.post("/api/chat/query/stream", headers=child,
                          json={"question": "15 - 7 bằng mấy?", "conversation_id": conversation})
    report = (await app_client.get(f"/api/family/children/{kid['id']}/report", headers=parent)).json()
    assert [q["text"] for q in report["recent_questions"]] == ["15 - 7 bằng mấy?"]


async def test_safety_alert_reaches_the_parent_without_the_childs_words(app_client, emails):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])

    data = await _ask(app_client, child, "Con buồn lắm, con muốn chết")
    assert data["intent"] == "safety"

    listed = (await app_client.get("/api/family/children", headers=parent)).json()
    assert listed[0]["unread_alerts"] == 1
    report = (await app_client.get(f"/api/family/children/{kid['id']}/report", headers=parent)).json()
    alert = report["alerts"][0]
    assert alert["category"] == "self_harm" and alert["serious"] is True and alert["seen"] is False
    assert "muốn chết" not in json.dumps(report, ensure_ascii=False)       # never the child's words
    assert report["days"][-1]["safety"] == 1
    assert emails == [("mom@example.com", "Bé An", "self_harm")]           # serious -> e-mail

    await app_client.post(f"/api/family/children/{kid['id']}/alerts/seen", headers=parent)
    assert (await app_client.get("/api/family/children", headers=parent)).json()[0]["unread_alerts"] == 0


async def test_unwanted_touching_alerts_the_parent(app_client, emails):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])

    data = await _ask(app_client, child, "chú hàng xóm sờ vào người con")
    assert data["intent"] == "safety"

    report = (await app_client.get(f"/api/family/children/{kid['id']}/report", headers=parent)).json()
    assert report["alerts"][0]["category"] == "abuse" and report["alerts"][0]["serious"] is True
    assert emails == [("mom@example.com", "Bé An", "abuse")]


async def test_writing_task_alerts_the_parent_once_per_draft(app_client, emails):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])

    async def send(step, text):
        res = await app_client.post(f"/api/kids/writing/{step}", headers=child,
                                    json={"prompt": "wr_vat_nuoi", "text": text})
        assert res.status_code == 200 and res.json()["safety"], res.text

    async def report():
        return (await app_client.get(f"/api/family/children/{kid['id']}/report", headers=parent)).json()

    sad = "Em buồn lắm. Em muốn chết."
    await send("check", sad)
    await send("check", sad)          # same draft again, then handed in: still one alert
    await send("done", sad)
    data = await report()
    assert [a["category"] for a in data["alerts"]] == ["self_harm"] and data["days"][-1]["safety"] == 1
    assert "muốn chết" not in json.dumps(data, ensure_ascii=False)
    assert emails == [("mom@example.com", "Bé An", "self_harm")]

    await send("check", "Chú hàng xóm sờ vào người em.")          # another kind of event is a new alert
    assert {a["category"] for a in (await report())["alerts"]} == {"self_harm", "abuse"}
    assert [e[2] for e in emails] == ["self_harm", "abuse"]

    await _ask(app_client, child, "con muốn chết")                 # chat always alerts
    assert [e[2] for e in emails] == ["self_harm", "abuse", "self_harm"]


async def test_writing_alert_repeats_after_the_quiet_time(app_client, emails, monkeypatch):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])
    monkeypatch.setattr(kids_writing, "ALERT_REPEAT_AFTER", timedelta(microseconds=1))
    for _ in range(2):
        await app_client.post("/api/kids/writing/check", headers=child,
                              json={"prompt": "wr_vat_nuoi", "text": "Em muốn chết."})
    assert len(emails) == 2


async def test_mild_safety_event_is_not_emailed(app_client, emails):
    parent = await _parent(app_client)
    kid = await _child(app_client, parent)
    child = _bearer((await _session(app_client, parent, kid["id"]))["access_token"])
    await _ask(app_client, child, "số điện thoại của mẹ con là 0912345678")
    report = (await app_client.get(f"/api/family/children/{kid['id']}/report", headers=parent)).json()
    assert report["alerts"][0]["category"] == "personal_info" and report["alerts"][0]["serious"] is False
    assert emails == []


async def test_self_registered_pupil_has_no_parent_alerts(app_client, emails):
    res = await app_client.post("/api/auth/register", json={"username": "pupil", "email": "p@example.com",
                                                             "password": PW, "grade_level": 4})
    pupil = _bearer(res.json()["access_token"])
    data = await _ask(app_client, pupil, "Con buồn lắm, con muốn chết")
    assert data["intent"] == "safety" and emails == []
