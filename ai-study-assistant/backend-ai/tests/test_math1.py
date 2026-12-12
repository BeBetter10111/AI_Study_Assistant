"""Toán lớp 1 by choosing: the generated items are right, each is read aloud, and the bank is served for lớp 1."""
import re
import uuid

import pytest

from app.api.security.rate_limiter import limiter
from app.kids import grammar, math1, phonics, reading, skill_report, spelling, tv_practice

PW = "firstpassword1"


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)


def test_bank_shape():
    assert {t.code for t in math1.BANK.topics_for_grade(1)} == {
        "m1_dem", "m1_so_sanh", "m1_tach_gop", "m1_lien_sau", "m1_doc_so", "m1_hinh", "m1_xem_gio", "m1_ngay_tuan"}
    assert math1.BANK.topics_for_grade(2) == []
    others = set(phonics.TOPICS) | set(spelling.TOPICS) | set(grammar.TOPICS) | set(reading.TOPICS)
    assert not set(math1.TOPICS) & others
    for t in math1.TOPICS.values():
        assert len(t.items) >= 12, t.code
        assert len({it.text for it in t.items}) == len(t.items)
    for it in math1.ITEMS.values():
        assert len(it.id) <= 40 and it.answer in it.options and len(set(it.options)) == len(it.options) >= 3
        said = math1.BANK.say_for(it)
        assert said and "_" not in said and "[[" not in said, it.id


def test_items_are_built_the_same_way_every_time():
    # Stored answers refer to ids: building again must give the same item for each id.
    topics, _ = math1._build()
    assert {it.id: (it.text, it.answer) for t in topics for it in t.items} == {
        i: (it.text, it.answer) for i, it in math1.ITEMS.items()}


@pytest.mark.parametrize("n, words", [
    (0, "không"), (5, "năm"), (10, "mười"), (11, "mười một"), (14, "mười bốn"), (15, "mười lăm"),
    (20, "hai mươi"), (21, "hai mươi mốt"), (24, "hai mươi tư"), (25, "hai mươi lăm"), (55, "năm mươi lăm"),
    (70, "bảy mươi"), (99, "chín mươi chín"), (100, "một trăm"),
])
def test_read_number(n, words):
    assert math1.read_number(n) == words


def test_answers_are_right():
    for it in math1.TOPICS["m1_dem"].items:
        assert len(re.findall(r"\S", it.text.replace("️", "").replace(" ", ""))) == int(it.answer), it.id
    for it in math1.TOPICS["m1_so_sanh"].items:
        a, b = (int(x) for x in it.text.split(" _ "))
        assert it.answer == (">" if a > b else "<" if a < b else "="), it.id
    for it in math1.TOPICS["m1_tach_gop"].items:
        nums = [int(x) for x in re.findall(r"\d+", it.text)]
        assert int(it.answer) == (nums[0] - nums[1] if "gồm" in it.text else nums[0] + nums[1]), it.id
    for it in math1.TOPICS["m1_lien_sau"].items:
        n = int(re.findall(r"\d+", it.text)[0])
        assert int(it.answer) == (n + 1 if "liền sau" in it.text else n - 1), it.id
    for it in math1.TOPICS["m1_doc_so"].items:
        assert it.answer == math1.read_number(int(it.text))
    for it in math1.TOPICS["m1_xem_gio"].items:
        hour = re.findall(r"clock:(\d+)", it.text)[0]
        assert it.answer == f"{hour} giờ"
    for it in math1.TOPICS["m1_hinh"].items:
        kind = re.match(r"\[\[shape:(\w+):", it.text).group(1)
        assert it.answer == math1.SHAPES[kind]
    days = math1.DAYS
    for it in math1.TOPICS["m1_ngay_tuan"].items[:-1]:
        today = days.index(re.match(r"Hôm nay là (.+?)\.", it.text).group(1))
        assert it.answer == days[(today + (1 if "Ngày mai" in it.text else -1)) % 7], it.id


def test_parent_report_labels_math_skills():
    report = skill_report.build([("m1_xem_gio", False, "math_concept", True, 3), ("m1_xem_gio", True, None, True, 1)])
    line = report.skills[0]
    assert line.label == "Toán 1: xem giờ đúng" and line.top_mistake["label"] == "đọc nhầm kim giờ, kim phút"


async def _register(client, name, grade):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    await client.patch("/api/auth/me", headers=headers, json={"grade_level": grade})
    uid = (await client.get("/api/auth/me", headers=headers)).json()["id"]
    return headers, uuid.UUID(uid)


async def test_session_and_marking(app_client):
    headers, _ = await _register(app_client, "kidm1", 1)
    assert len((await app_client.get("/api/kids/math/topics", headers=headers)).json()) == 8
    session = (await app_client.post("/api/kids/math/start", headers=headers, json={})).json()
    items = session["items"]
    assert len(items) == tv_practice.SESSION_SIZE and all(it["say"] and not it["listen"] for it in items)
    answers = [{"id": it["id"], "given": it["answer"]} for it in items]
    answers[0]["given"] = next(o for o in items[0]["options"] if o != items[0]["answer"])
    result = (await app_client.post("/api/kids/math/finish", headers=headers, json={"answers": answers})).json()
    assert result["correct"] == tv_practice.SESSION_SIZE - 1 and result["missed"][0]["id"] == items[0]["id"]
    again = (await app_client.post("/api/kids/math/start", headers=headers, json={})).json()
    assert items[0]["id"] in {it["id"] for it in again["items"]}


async def test_math_is_for_lop1(app_client):
    headers, _ = await _register(app_client, "kidm2", 2)
    assert (await app_client.get("/api/kids/math/topics", headers=headers)).json() == []


def test_picture_tokens_hold_no_gap_or_mark():
    # "_" is an item's gap and "*" a marked word: a token holding one was cut in two on screen ("chu_nhat").
    for it in math1.ITEMS.values():
        for token in re.findall(r"\[\[.*?\]\]", it.text):
            assert "_" not in token and "*" not in token, it.id
        assert it.text.count("_") == ("_" in re.sub(r"\[\[.*?\]\]", "", it.text)), it.id


def test_every_shape_is_asked_including_thoi_and_bau_duc():
    kinds = {re.match(r"\[\[shape:(\w+):", it.text).group(1) for it in math1.TOPICS["m1_hinh"].items}
    assert kinds == set(math1.SHAPES) == {"tron", "vuong", "tamgiac", "chunhat", "thoi", "bauduc"}
    for it in math1.TOPICS["m1_hinh"].items:      # each choice is a shape the web app can draw and name
        assert set(it.options) <= set(math1.SHAPES.values()) and len(it.options) == 4
