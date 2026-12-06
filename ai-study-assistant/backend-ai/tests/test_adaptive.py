"""Adaptive worksheets (weak skills mixed in, step up after mastery), harder skills and worked examples."""
import json
import random
import re
import uuid

import pytest

import app.core.database as coredb
from app.api.security.rate_limiter import limiter
from app.kids import adaptive
from app.kids import examples
from app.kids import worksheet as ws
from app.models.models import SkillAttempt

PW = "firstpassword1"


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)


def _history(**skills):
    """skill=[True, False, ...] newest first -> SkillState map."""
    rows = []
    for skill, answers in skills.items():
        rows += [(skill, ok) for ok in answers]
    return adaptive.states(rows)


def _payload(text):
    return json.loads(re.search(r"<!--ws:(\[.*?\])-->", text, re.S).group(1))


# --- skill states ----------------------------------------------------------------------------------------------------
def test_states_use_the_recent_window_and_streak():
    st = adaptive.states([("add_carry_100", ok) for ok in [True, True, False] + [False] * 20])
    s = st["add_carry_100"]
    assert s.answered == adaptive.WINDOW and s.correct == 2 and s.streak == 2
    assert s.weak and not s.mastered

    st = adaptive.states([("mul_table", True)] * 6)
    assert st["mul_table"].mastered and not st["mul_table"].weak


def test_too_few_answers_is_not_weak():
    assert not _history(add_carry_100=[False, False])["add_carry_100"].weak


# --- harder skills ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("skill,grade,harder", [
    ("add_10", 1, "add_nocarry_20"),
    ("add_nocarry_20", 1, "add_nocarry_100"),
    ("add_nocarry_100", 1, None),              # lớp 1: không nhớ, trong 100
    ("add_nocarry_100", 2, "add_carry_100"),
    ("add_carry_20", 2, "add_carry_100"),
    ("add_carry_1000", 2, None),
    ("add_carry_1000", 3, "add_carry_10000"),
    ("sub_borrow_100", 3, "sub_borrow_1000"),
    ("add_carry_big", 5, None),
    ("mul_table", 2, None),
    ("mul_table", 3, "mul_1digit"),
    ("mul_1digit", 3, None),
    ("div_1digit", 4, "div_2digit"),
])
def test_harder_skill(skill, grade, harder):
    assert ws.harder_skill(skill, grade) == harder


def test_every_harder_skill_can_be_generated():
    for skill in ["add_10", "sub_10", "add_nocarry_20", "sub_noborrow_20", "add_carry_100", "sub_borrow_1000",
                  "mul_table", "mul_1digit", "div_table", "div_1digit"]:
        harder = ws.harder_skill(skill, 5)
        item = ws.generate_for_skill(harder, random.Random(2))
        assert item["s"] == harder


# --- personalised sheets ---------------------------------------------------------------------------------------------
def test_no_history_is_the_plain_sheet():
    q = "cho em 10 bài cộng trừ"
    plan = adaptive.personalize(q, 2, {}, random.Random(4))
    assert plan.items == ws.generate(q, 2, random.Random(4)) and plan.notes == []


def test_weak_skill_takes_a_share_and_keeps_the_operation_mix():
    history = _history(add_carry_100=[False, True, False, False])
    plan = adaptive.personalize("cho em 10 bài tính cộng và trừ", 2, history, random.Random(1))
    weak = [it for it in plan.items if it.get("t") == "weak"]
    assert len(weak) == round(10 * adaptive.WEAK_SHARE)
    assert all(it["s"] == "add_carry_100" for it in weak)
    ops = [ws.parse_sum(it["q"])[0] for it in plan.items]
    assert ops.count("add") == 5 and ops.count("sub") == 5      # still split evenly
    assert len({it["q"] for it in plan.items}) == 10
    assert "cộng có nhớ trong phạm vi 100" in plan.notes[0]
    for it in plan.items:
        assert it["a"] == ws.answer_of(*ws.parse_sum(it["q"]))


def test_weak_skill_of_an_operation_not_asked_for_is_ignored():
    history = _history(mul_table=[False, False, False])
    plan = adaptive.personalize("cho em 5 bài tính cộng", 3, history, random.Random(1))
    assert not any(it.get("t") for it in plan.items)


def test_mastered_skill_steps_up_within_the_grade():
    history = _history(add_carry_100=[True] * 6, sub_borrow_100=[True] * 6)
    plan = adaptive.personalize("cho em 10 bài cộng trừ", 2, history, random.Random(3))
    up = [it for it in plan.items if it.get("t") == "up"]
    assert 1 <= len(up) <= adaptive.MAX_STEP_UPS
    assert all(it["s"] in ("add_carry_1000", "sub_borrow_1000") for it in up)
    assert any("thử thách" in n for n in plan.notes)


def test_step_up_never_goes_past_the_grade():
    history = _history(add_nocarry_100=[True] * 8)
    for seed in range(10):
        plan = adaptive.personalize("cho em 10 bài cộng", 1, history, random.Random(seed))
        assert not any(it.get("t") == "up" for it in plan.items)


def test_review_request_gives_only_weak_skills():
    assert adaptive.is_review_request("Cho em ôn lại những bài em hay sai")
    assert adaptive.is_review_request("luyện phần em còn yếu đi")
    assert not adaptive.is_review_request("em làm bài này bị sai, giải giúp em")
    history = _history(sub_borrow_100=[False, False, True, False], add_carry_100=[True] * 5)
    plan = adaptive.personalize("cho em ôn lại 6 bài em hay sai", 2, history, random.Random(2))
    assert len(plan.items) == 6 and all(it["s"] == "sub_borrow_100" and it["t"] == "weak" for it in plan.items)


def test_review_without_weak_skills_uses_recent_misses_or_says_well_done():
    history = _history(add_carry_100=[True, True, False, True, True])
    plan = adaptive.personalize("ôn lại bài em hay sai", 2, history, random.Random(2))
    assert {it["s"] for it in plan.items} == {"add_carry_100"}

    plan = adaptive.personalize("ôn lại bài em hay sai", 2, _history(add_carry_100=[True] * 5), random.Random(2))
    assert len(plan.items) == ws.DEFAULT_COUNT and "chưa sai" in plan.notes[0]


# --- worked examples -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("op,a,b,last", [
    ("add", 27, 15, "Vậy 27 + 15 = 42."),
    ("add", 95, 8, "Vậy 95 + 8 = 103."),
    ("sub", 503, 128, "Vậy 503 − 128 = 375."),
    ("mul", 236, 4, "Vậy 236 × 4 = 944."),
    ("mul", 4, 3, "4 × 3 nghĩa là 3 lần 4: 4 + 4 + 4 = 12."),
    ("div", 56, 7, "Vậy 56 : 7 = 8."),
    ("div", 618, 6, "Vậy 618 : 6 = 103."),
])
def test_worked_example(op, a, b, last):
    steps = examples.worked_example(op, a, b)
    assert steps[-1] == last


def test_long_division_example_writes_the_zero():
    assert any("viết 0 vào thương" in s for s in examples.worked_example("div", 618, 6))


def test_worked_example_not_covered():
    assert examples.worked_example("mul", 123, 45) is None
    assert examples.worked_example("div", 1320, 12) is None


@pytest.mark.parametrize("skill", ["add_carry_100", "sub_borrow_1000", "add_nocarry_20", "mul_table", "mul_1digit",
                                   "div_table", "div_1digit", "sub_10", "add_carry_10000"])
def test_worked_example_result_is_right_for_generated_sums(skill):
    rng = random.Random(9)
    for _ in range(30):
        it = ws.generate_for_skill(skill, rng)
        steps = examples.worked_example(*ws.parse_sum(it["q"]))
        assert steps and str(it["a"]) in steps[-1]


# --- endpoints -------------------------------------------------------------------------------------------------------
async def _register(client, name, grade):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    await client.patch("/api/auth/me", headers=headers, json={"grade_level": grade})
    return headers, (await client.get("/api/auth/me", headers=headers)).json()["id"]


def _check(client, headers, *items, source="worksheet"):
    return client.post("/api/kids/worksheet/check", headers=headers,
                       json={"items": [{"q": q, "given": g, "source": source} for q, g in items]})


async def test_second_miss_in_a_row_gets_a_worked_example(app_client):
    headers, _ = await _register(app_client, "kidex", 2)
    first = (await _check(app_client, headers, ("27 + 15", "32"))).json()["results"][0]
    assert first["example"] is None                    # first miss: the short hint is enough

    second = (await _check(app_client, headers, ("38 + 47", "75"))).json()["results"][0]
    ex = second["example"]
    assert ex and ex["q"] not in ("27 + 15", "38 + 47", second["retry"]["q"])
    op, a, b = ws.parse_sum(ex["q"])
    assert ws.classify(op, a, b) == "add_carry_100"
    assert ex["steps"][-1].endswith(f"= {ws.answer_of(op, a, b)}.")


async def test_adaptive_reply_reads_the_learner_history(app_client):
    _, uid = await _register(app_client, "kidad", 2)
    async with coredb.async_session() as s:
        for ok in (False, False, True, False):
            s.add(SkillAttempt(user_id=uuid.UUID(uid), skill="sub_borrow_100", question="42 − 17",
                               given=35, expected=25, is_correct=ok, source="worksheet"))
        await s.commit()
    items = _payload(await adaptive.reply("cho em 10 bài cộng trừ", 2, uid))
    assert sum(1 for it in items if it.get("t") == "weak" and it["s"] == "sub_borrow_100") == 4

    items = _payload(await adaptive.reply("cho em 10 bài cộng trừ", 2, str(uuid.uuid4())))   # no history
    assert not any(it.get("t") for it in items)
