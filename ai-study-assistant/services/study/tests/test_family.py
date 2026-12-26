"""Chat of a child with a parent: the daily limit and worksheets come from the learning service, and what was asked is
reported to it as events."""
import json

import pytest
from asa_common.rate_limiter import limiter
from sqlalchemy import select

import app.api.endpoints.chat as chat_module
import app.core.database as coredb
from app.config import settings
from app.models import EventOutbox
from tests.fakes import searching

STUDY = {"Authorization": "Bearer test-study-token"}


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(settings, "semantic_cache_enabled", False)
    searching(monkeypatch, lambda **k: [])
    monkeypatch.setattr(chat_module.llm_engine, "generate_rag_response_strict",
                        lambda *a, **k: "Đề bài cho biết gì, và hỏi gì nhỉ?")


@pytest.fixture
def child(accounts, app_client):
    parent = accounts.add("mom")
    account = accounts.add("an", full_name="Bé An", grade_level=2, parent_id=parent.id, daily_limit_min=30)
    return account, accounts.headers(account)


async def _ask(client, headers, question, stream=True, **body):
    path = "/api/chat/query/stream" if stream else "/api/chat/query"
    res = await client.post(path, headers=headers, json={"question": question, **body})
    assert res.status_code == 200, res.text
    if not stream:
        return res.json()
    return [json.loads(line[5:]) for line in res.text.split("\n\n") if line.startswith("data:")][-1]["data"]


async def _sent():
    async with coredb.async_session() as s:
        rows = (await s.scalars(select(EventOutbox).order_by(EventOutbox.created_at))).all()
    return [(row.type, row.payload) for row in rows]


@pytest.mark.parametrize("stream", [True, False])
async def test_daily_limit_stops_the_chat(app_client, child, lessons, stream):
    account, headers = child
    lessons.reply = {"intent": "time_up", "answer": "Hôm nay bé học đủ rồi."}
    data = await _ask(app_client, headers, "Cây cần gì để sống?", stream)
    assert (data["intent"], data["answer"]) == ("time_up", "Hôm nay bé học đủ rồi.")
    assert lessons.asked == [{"id": str(account.id), "grade": 2, "daily_limit_min": 30,
                              "question": "Cây cần gì để sống?"}]
    assert await _sent() == []


@pytest.mark.parametrize("stream", [True, False])
async def test_worksheet_from_the_learning_service(app_client, child, lessons, stream):
    lessons.reply = {"intent": "homework_worksheet", "answer": "1. 2 + 3 = ..."}
    data = await _ask(app_client, child[1], "Cho em 5 bài tính cộng", stream)
    assert (data["intent"], data["answer"]) == ("homework_worksheet", "1. 2 + 3 = ...")


@pytest.mark.parametrize("stream", [True, False])
async def test_safety_event_never_carries_the_childs_words(app_client, child, lessons, stream):
    account, headers = child
    data = await _ask(app_client, headers, "Con buồn lắm, con muốn chết", stream)
    assert data["intent"] == "safety"
    assert await _sent() == [("child.safety", {"user_id": str(account.id), "category": "self_harm", "linked": True})]
    assert lessons.asked[0]["question"] == ""


async def test_self_registered_pupil_is_not_linked(app_client, accounts):
    pupil = accounts.add("pupil", grade_level=4)
    await _ask(app_client, accounts.headers(pupil), "Con buồn lắm, con muốn chết")
    assert (await _sent())[0][1]["linked"] is False


async def test_chat_and_alerts_survive_an_outage_of_the_learning_service(app_client, child, lessons):
    account, headers = child
    lessons.down = True
    data = await _ask(app_client, headers, "15 - 7 bằng mấy?")
    assert data["intent"] == "homework_hint"
    await _ask(app_client, headers, "con muốn chết")
    assert [(kind, p.get("intent") or p.get("category")) for kind, p in await _sent()] == [
        ("child.turn", "homework_hint"), ("child.safety", "self_harm")]


async def test_adults_are_never_reported(app_client, auth_headers, lessons):
    await _ask(app_client, auth_headers, "What is a class?")
    assert lessons.asked == [] and await _sent() == []


async def test_recent_questions_are_private_to_the_other_services(app_client, child):
    account, headers = child
    conversation = (await app_client.post("/api/conversations", headers=headers, json={})).json()["id"]
    await _ask(app_client, headers, "15 - 7 bằng mấy?", conversation_id=conversation)
    path = f"/internal/v1/recent-questions?user_id={account.id}"
    assert (await app_client.get(path, headers=headers)).status_code == 403
    listed = (await app_client.get(path, headers=STUDY)).json()["questions"]
    assert [q["text"] for q in listed] == ["15 - 7 bằng mấy?"]
