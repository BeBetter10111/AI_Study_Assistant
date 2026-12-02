"""Learning from mistakes: skills of generated sums, mistake diagnosis, and the worksheet check endpoint."""
import random
import uuid

import pytest
from sqlalchemy import select

import app.core.database as coredb
from app.api.security.rate_limiter import limiter
from app.kids import mistakes
from app.kids import worksheet as ws
from app.models.models import SkillAttempt

PW = "firstpassword1"


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)


# --- skills ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("op,a,b,skill", [
    ("add", 3, 4, "add_10"),
    ("add", 12, 5, "add_nocarry_20"),
    ("add", 8, 5, "add_carry_20"),
    ("add", 27, 15, "add_carry_100"),
    ("add", 32, 15, "add_nocarry_100"),
    ("sub", 9, 4, "sub_10"),
    ("sub", 13, 8, "sub_borrow_20"),
    ("sub", 42, 17, "sub_borrow_100"),
    ("sub", 457, 123, "sub_noborrow_1000"),
    ("mul", 7, 8, "mul_table"),
    ("mul", 23, 4, "mul_1digit"),
    ("mul", 123, 45, "mul_2digit"),
    ("div", 56, 7, "div_table"),
    ("div", 618, 6, "div_1digit"),
    ("div", 1320, 12, "div_2digit"),
])
def test_classify(op, a, b, skill):
    assert ws.classify(op, a, b) == skill
    assert ws.skill_label(skill)


def test_worksheet_items_carry_their_skill():
    for it in ws.generate("cho em 10 bài toán", 3, random.Random(3)):
        op, a, b = ws.parse_sum(it["q"])
        assert it["s"] == ws.classify(op, a, b)


ALL_SKILLS = sorted({
    ws.classify(*ws.parse_sum(it["q"]))
    for grade in range(1, 6) for seed in range(40)
    for it in ws.generate("cho em 10 bài cộng trừ nhân chia", grade, random.Random(seed))
} | {"add_10", "sub_10", "add_carry_20", "sub_borrow_20", "add_nocarry_20", "sub_noborrow_20"})


@pytest.mark.parametrize("skill", ALL_SKILLS)
def test_generate_for_skill_and_easier_chain(skill):
    rng = random.Random(1)
    seen = skill
    for _ in range(8):                       # every chain reaches the easiest skill of its operation
        item = ws.generate_for_skill(seen, rng, avoid={"27 + 15"})
        op, a, b = ws.parse_sum(item["q"])
        assert item["s"] == seen == ws.classify(op, a, b)
        assert item["a"] == ws.answer_of(op, a, b)
        nxt = ws.easier_skill(seen)
        if nxt == seen:
            break
        seen = nxt
    assert seen in {"add_10", "sub_10", "mul_table", "div_table"}


def test_generate_for_skill_avoids_given_questions():
    first = ws.generate_for_skill("add_carry_100", random.Random(5))
    again = ws.generate_for_skill("add_carry_100", random.Random(5), avoid={first["q"]})
    assert again["q"] != first["q"]


@pytest.mark.parametrize("q", ["5 − 9", "7 : 0", "7 : 2", "abc", "1 + 2 + 3", ""])
def test_parse_sum_rejects_impossible_sums(q):
    assert ws.parse_sum(q) is None


# --- diagnosis -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("op,a,b,given,code", [
    ("add", 27, 15, 32, "forgot_carry"),
    ("add", 27, 15, 312, "column_concat"),
    ("add", 23, 5, 73, "misaligned"),
    ("add", 12, 5, 7, "wrong_operation"),
    ("add", 8, 5, 12, "off_by_one"),
    ("add", 29, 12, 14, "transposed_digits"),
    ("sub", 42, 17, 35, "smaller_from_larger"),
    ("sub", 41, 17, 34, "forgot_borrow"),
    ("sub", 15, 7, 22, "wrong_operation"),
    ("mul", 7, 8, 48, "table_neighbour"),
    ("mul", 23, 4, 82, "forgot_carry"),
    ("mul", 6, 3, 9, "wrong_operation"),
    ("div", 618, 6, 13, "missing_zero"),
    ("div", 56, 7, 9, "div_check"),
    ("div", 56, 7, 2, "unknown"),
])
def test_diagnose(op, a, b, given, code):
    diag = mistakes.diagnose(op, a, b, given)
    assert diag is not None and diag.code == code
    assert diag.hint


def test_right_answer_has_no_diagnosis_and_bad_input_is_flagged():
    assert mistakes.diagnose("add", 27, 15, 42) is None
    assert mistakes.diagnose("add", 27, 15, None).code == "not_a_number"


@pytest.mark.parametrize("op,a,b,given", [
    ("add", 27, 15, 32), ("add", 27, 15, 312), ("sub", 42, 17, 35), ("sub", 41, 17, 34),
    ("mul", 23, 4, 82), ("div", 618, 6, 13), ("div", 56, 7, 9),
])
def test_hint_never_gives_the_answer_away(op, a, b, given):
    answer = str(ws.answer_of(op, a, b))
    hint = mistakes.diagnose(op, a, b, given).hint
    assert answer not in hint.replace(".", " ").replace(",", " ").split()


# --- endpoint --------------------------------------------------------------------------------------------------------
async def _register(client, name, grade=None):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    assert res.status_code == 201, res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    if grade is not None:
        res = await client.patch("/api/auth/me", headers=headers, json={"grade_level": grade})
        assert res.status_code == 200, res.text
    uid = (await client.get("/api/auth/me", headers=headers)).json()["id"]
    return headers, uid


def _check(client, headers, *items, source="worksheet"):
    return client.post("/api/kids/worksheet/check", headers=headers,
                       json={"items": [{"q": q, "given": g, "source": source} for q, g in items]})


async def _attempts(uid):
    async with coredb.async_session() as s:
        return (await s.execute(
            select(SkillAttempt).where(SkillAttempt.user_id == uuid.UUID(uid)).order_by(SkillAttempt.created_at)
        )).scalars().all()


async def test_only_learners_with_a_grade(app_client):
    headers, _ = await _register(app_client, "adult")
    res = await _check(app_client, headers, ("27 + 15", "42"))
    assert res.status_code == 403


async def test_wrong_answer_gets_hint_and_same_skill_retry(app_client):
    headers, uid = await _register(app_client, "kid", grade=2)
    res = await _check(app_client, headers, ("27 + 15", "32"), ("12 + 5", "17"))
    assert res.status_code == 200, res.text
    wrong, right = res.json()["results"]

    assert wrong["correct"] is False and wrong["skill"] == "add_carry_100"
    assert wrong["error"]["code"] == "forgot_carry"
    retry = wrong["retry"]
    assert retry["s"] == "add_carry_100" and retry["easier"] is False and retry["q"] not in ("27 + 15", "12 + 5")
    op, a, b = ws.parse_sum(retry["q"])
    assert retry["a"] == ws.answer_of(op, a, b)

    assert right == {**right, "correct": True, "error": None, "retry": None}

    rows = await _attempts(uid)
    assert [(r.question, r.given, r.expected, r.is_correct, r.error_code) for r in sorted(rows, key=lambda r: r.question)] == [
        ("12 + 5", 17, 17, True, None), ("27 + 15", 32, 42, False, "forgot_carry"),
    ]


async def test_two_misses_in_a_row_step_down_to_an_easier_skill(app_client):
    headers, uid = await _register(app_client, "kid2", grade=2)
    first = (await _check(app_client, headers, ("27 + 15", "32"))).json()["results"][0]
    second = (await _check(app_client, headers, (first["retry"]["q"], "0"), source="retry")).json()["results"][0]
    assert second["retry"]["easier"] is True and second["retry"]["s"] == "add_carry_20"

    # A correct answer resets it: the next miss practises the same skill again.
    third = (await _check(app_client, headers, ("38 + 47", "85"), ("56 + 27", "73"))).json()["results"]
    assert third[0]["correct"] and third[1]["retry"]["s"] == "add_carry_100" and not third[1]["retry"]["easier"]
    assert {r.source for r in await _attempts(uid)} == {"worksheet", "retry"}


async def test_client_answer_is_not_trusted_and_bad_input_is_not_recorded(app_client):
    headers, uid = await _register(app_client, "kid3", grade=1)
    res = (await _check(app_client, headers, ("8 + 5", "abc"), ("1234 + 0", "1.234"))).json()["results"]
    assert res[0]["error"]["code"] == "not_a_number" and res[0]["retry"]
    assert res[1]["correct"] is True                    # "1.234" is read as 1234 (thousands separator)
    assert [r.question for r in await _attempts(uid)] == ["1234 + 0"]


async def test_unknown_sum_is_rejected(app_client):
    headers, _ = await _register(app_client, "kid4", grade=1)
    res = await _check(app_client, headers, ("5 − 9", "4"))
    assert res.status_code == 422
