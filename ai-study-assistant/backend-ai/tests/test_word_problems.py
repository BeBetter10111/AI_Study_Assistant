"""Toán có lời văn: generated story problems, their diagnosis (wrong operation) and the check endpoint."""
import json
import random
import re

import pytest

from app.api.security.rate_limiter import limiter
from app.kids import adaptive
from app.kids import skill_report
from app.kids import word_problems as wp
from app.kids import worksheet as ws

PW = "firstpassword1"


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)


# --- requests --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("q", ["Cho em 5 bài toán có lời văn", "luyện toán đố phép nhân", "ra 3 bài toán lời văn nhé",
                               "cho em bài đố về phép trừ"])
def test_requests(q):
    assert wp.is_request(q) and adaptive.wants_worksheet(q)


@pytest.mark.parametrize("q", ["bài toán có lời văn này giải sao ạ", "Lan có 5 quả táo, cho bạn 2 quả. Hỏi còn mấy quả?",
                               "em làm bài toán có lời văn này"])
def test_not_requests(q):
    assert not wp.is_request(q)


# --- generation ------------------------------------------------------------------------------------------------------
def test_every_template_renders_a_right_answer_and_solution():
    rng = random.Random(0)
    for t in wp.TEMPLATES.values():
        for grade in (2, 3, 4):
            item = wp.problem(t, grade, rng)
            op, a, b = ws.parse_sum(item["q"])
            assert op == t.op and t.fits(a, b)
            assert item["a"] == ws.answer_of(op, a, b) and item["s"] == ws.classify(op, a, b)
            assert "{" not in item["w"] and str(a) in item["w"] and str(b) in item["w"]
            sol = t.solution(a, b)
            assert sol[1] == f"{item['q']} = {item['a']} ({t.unit})"
            assert sol[2] == f"Đáp số: {item['a']} {t.unit}."


@pytest.mark.parametrize("grade,limit", [(1, 100), (2, 100), (3, 1000), (5, 10000)])
def test_numbers_suit_the_grade(grade, limit):
    for seed in range(40):
        for it in wp.generate("cho em 8 bài toán có lời văn", grade, random.Random(seed)):
            a, _, b = it["q"].split(" ")
            assert max(int(a), int(b), it["a"]) <= limit


def test_grade_1_gets_only_addition_and_subtraction():
    ops = {ws.parse_sum(it["q"])[0] for seed in range(20)
           for it in wp.generate("cho em 8 bài toán có lời văn", 1, random.Random(seed))}
    assert ops == {"add", "sub"}


def test_count_operation_and_varied_stories():
    items = wp.generate("cho em 3 bài toán có lời văn phép chia", 3, random.Random(5))
    assert len(items) == 3 and all(ws.parse_sum(it["q"])[0] == "div" for it in items)
    assert len({it["k"] for it in items}) == 3                      # three different stories
    assert len(wp.generate("cho em bài toán đố", 2, random.Random(1))) == wp.DEFAULT_COUNT


def test_reply_shows_stories_not_sums():
    text = wp.reply("cho em 4 bài toán có lời văn", 2)
    items = json.loads(re.search(r"<!--ws:(\[.*?\])-->", text, re.S).group(1))
    visible = text.split("<!--ws:")[0]
    for it in items:
        assert it["w"] in visible and it["k"] in wp.TEMPLATES and it["u"]
        assert it["q"] not in visible


# --- diagnosis -------------------------------------------------------------------------------------------------------
def test_wrong_operation_explains_the_key_words():
    t = wp.TEMPLATES["sub_left"]
    d = wp.diagnose(t, 15, 7, 22)
    assert d.code == "word_operation" and "còn lại" in d.hint and "8" not in d.hint
    assert wp.diagnose(wp.TEMPLATES["mul_boxes"], 5, 4, 9).code == "word_operation"
    assert wp.diagnose(wp.TEMPLATES["div_share"], 12, 3, 36).code == "word_operation"


def test_right_operation_wrong_sum_gets_the_column_hint():
    d = wp.diagnose(wp.TEMPLATES["add_more"], 27, 15, 32)
    assert d.code == "forgot_carry" and d.hint.startswith("Em chọn đúng phép tính rồi!")


def test_right_answer_and_unreadable_answer():
    t = wp.TEMPLATES["add_total"]
    assert wp.diagnose(t, 27, 15, 42) is None
    assert wp.diagnose(t, 27, 15, None).code == "not_a_number"


def test_parent_report_names_the_mistake():
    report = skill_report.build([("sub_borrow_100", False, "word_operation", True, 3),
                                 ("sub_borrow_100", True, None, True, 1)])
    line = report.skills[0]
    assert line.top_mistake["label"] == "chọn sai phép tính khi giải toán có lời văn" and line.top_mistake["tip"]
    assert "lời văn" in report.highlights[0]


# --- endpoint --------------------------------------------------------------------------------------------------------
async def _register(client, name, grade):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    await client.patch("/api/auth/me", headers=headers, json={"grade_level": grade})
    return headers


def _check(client, headers, *items):
    return client.post("/api/kids/worksheet/check", headers=headers, json={"items": [
        {"q": q, "given": g, "source": "word", "k": k} for q, g, k in items]})


async def test_story_answer_right_gets_the_bai_giai(app_client):
    headers = await _register(app_client, "kidw1", 2)
    res = (await _check(app_client, headers, ("15 − 7", "8", "sub_left"))).json()["results"][0]
    assert res["correct"] and res["solution"] == ["Mẹ còn lại số quả trứng là:", "15 − 7 = 8 (quả)",
                                                  "Đáp số: 8 quả."]


async def test_story_wrong_operation_then_retry_story_and_example(app_client):
    headers = await _register(app_client, "kidw2", 2)
    first = (await _check(app_client, headers, ("15 − 7", "22", "sub_left"))).json()["results"][0]
    assert first["error"]["code"] == "word_operation" and first["solution"] is None
    retry = first["retry"]
    assert retry["k"] == "sub_left" and retry["w"] and retry["u"] == "quả"
    op, a, b = ws.parse_sum(retry["q"])
    assert op == "sub" and retry["a"] == a - b and str(a) in retry["w"]
    assert first["example"] is None

    second = (await _check(app_client, headers, (retry["q"], str(a + b), "sub_left"))).json()["results"][0]
    ex = second["example"]
    assert ex and ex["steps"][0] == "Mẹ còn lại số quả trứng là:" and ex["steps"][-1].startswith("Đáp số:")

    # A wrong operation is not a review card: a bare sum would not train choosing the operation.
    cards = (await app_client.get("/api/kids/cards/today", headers=headers)).json()
    assert cards["total"] == 0


async def test_story_with_unknown_or_mismatched_template_is_rejected(app_client):
    headers = await _register(app_client, "kidw3", 2)
    assert (await _check(app_client, headers, ("15 − 7", "8", "nope"))).status_code == 422
    assert (await _check(app_client, headers, ("15 − 7", "8", "add_more"))).status_code == 422


async def test_chat_answers_a_story_sheet(app_client):
    headers = await _register(app_client, "kidw4", 2)
    res = await app_client.post("/api/chat/query", headers=headers,
                                json={"question": "cho em 3 bài toán có lời văn", "history": []})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["intent"] == ws.INTENT
    items = json.loads(re.search(r"<!--ws:(\[.*?\])-->", body["answer"], re.S).group(1))
    assert len(items) == 3 and all(it["w"] for it in items)
