"""Nhẩm nhanh: timed rounds on fact decks — round building, scoring, best scores, cards from wrong / slow facts."""
import random
import uuid

import pytest
from sqlalchemy import select

import app.core.database as coredb
from app.api.security.rate_limiter import limiter
from app.kids import drill
from app.kids import flashcards as fc
from app.models.models import DrillRun, Flashcard, SkillAttempt

PW = "firstpassword1"


@pytest.fixture(autouse=True)
def _no_rate_limit(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)


# --- pure ------------------------------------------------------------------------------------------------------------
def test_deck_for_respects_the_grade():
    assert drill.deck_for("add_10", 1) is not None
    assert drill.deck_for("mul_7", 2) is None and drill.deck_for("mul_7", 3) is not None
    assert drill.deck_for("nope", 5) is None


def test_round_covers_the_deck_without_repeating_a_fact_twice_in_a_row():
    deck = fc.DECKS["mul_5"]
    items = drill.build_round(deck, random.Random(3))
    assert len(items) == drill.ROUND_SIZE
    assert {it["q"] for it in items} == set(deck.fronts)
    assert all(items[i]["q"] != items[i + 1]["q"] for i in range(len(items) - 1))
    assert all(it["a"] == int(it["q"].split(" × ")[0]) * int(it["q"].split(" × ")[1]) for it in items)


def test_score_marks_missed_and_slow_facts_once():
    deck = fc.DECKS["mul_5"]
    res = drill.score(deck, [
        drill.Answer("5 × 3", 15, 900),
        drill.Answer("5 × 7", 30, 1200),        # wrong
        drill.Answer("5 × 7", 35, 6000),        # right later, but already missed: not "slow"
        drill.Answer("5 × 9", 45, 5000),        # right but slow
        drill.Answer("5 × 9", 45, 7000),
        drill.Answer("5 × 4", None, 3000),      # skipped
    ])
    assert (res.correct, res.answered) == (4, 5)
    assert res.missed == [("5 × 7", 35), ("5 × 4", 20)]
    assert res.slow == ["5 × 9"]


def test_score_rejects_a_fact_from_another_deck():
    with pytest.raises(ValueError):
        drill.score(fc.DECKS["mul_5"], [drill.Answer("7 × 8", 56, 1000)])


def test_messages():
    assert "Kỷ lục mới" in drill.message(12, 10)
    assert "Lần đầu" in drill.message(5, None)
    assert "10" in drill.message(8, 10)


# --- endpoints -------------------------------------------------------------------------------------------------------
async def _register(client, name, grade):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    await client.patch("/api/auth/me", headers=headers, json={"grade_level": grade})
    uid = (await client.get("/api/auth/me", headers=headers)).json()["id"]
    return headers, uuid.UUID(uid)


async def test_decks_follow_the_grade_and_adults_are_refused(app_client):
    headers, _ = await _register(app_client, "kiddr1", 1)
    codes = {d["code"] for d in (await app_client.get("/api/kids/drill/decks", headers=headers)).json()}
    assert codes == {"add_10", "sub_10", "add_100", "sub_100"}
    assert (await app_client.post("/api/kids/drill/mul_7/start", headers=headers)).status_code == 404

    res = await app_client.post("/api/auth/register",
                                json={"username": "adultdr", "email": "adultdr@example.com", "password": PW})
    adult = {"Authorization": f"Bearer {res.json()['access_token']}"}
    assert (await app_client.get("/api/kids/drill/decks", headers=adult)).status_code == 403


async def test_round_best_score_attempts_and_cards(app_client):
    headers, uid = await _register(app_client, "kiddr2", 2)
    start = (await app_client.post("/api/kids/drill/mul_5/start", headers=headers)).json()
    assert start["seconds"] == drill.ROUND_SECONDS and len(start["items"]) == drill.ROUND_SIZE

    answers = [{"q": "5 × 3", "given": "15", "ms": 800}, {"q": "5 × 7", "given": "30", "ms": 1500},
               {"q": "5 × 9", "given": "45", "ms": 6000}, {"q": "5 × 2", "given": "", "ms": 2000}]
    first = (await app_client.post("/api/kids/drill/mul_5/finish", headers=headers,
                                   json={"answers": answers})).json()
    assert first["correct"] == 2 and first["answered"] == 3
    assert first["best_before"] is None and first["new_best"] is True
    assert {m["q"] for m in first["missed"]} == {"5 × 7", "5 × 2"} and first["slow"] == ["5 × 9"]

    async with coredb.async_session() as s:
        attempts = (await s.execute(select(SkillAttempt).where(SkillAttempt.user_id == uid))).scalars().all()
        cards = {c.front: c for c in (await s.execute(
            select(Flashcard).where(Flashcard.user_id == uid))).scalars()}
        runs = (await s.execute(select(DrillRun).where(DrillRun.user_id == uid))).scalars().all()
    assert {a.source for a in attempts} == {"drill"} and len(attempts) == 3          # the blank is not an attempt
    assert next(a for a in attempts if a.question == "5 × 7").error_code
    assert set(cards) == {"5 × 7", "5 × 2", "5 × 9"}
    assert cards["5 × 7"].source == "mistake" and cards["5 × 9"].source == "drill"
    assert [(r.deck, r.correct, r.answered) for r in runs] == [("mul_5", 2, 3)]

    second = (await app_client.post("/api/kids/drill/mul_5/finish", headers=headers,
                                    json={"answers": answers[:1]})).json()
    assert second["best_before"] == 2 and second["new_best"] is False
    decks = {d["code"]: d for d in (await app_client.get("/api/kids/drill/decks", headers=headers)).json()}
    assert decks["mul_5"]["best"] == 2 and decks["mul_5"]["rounds"] == 2


async def test_finish_rejects_facts_from_another_deck(app_client):
    headers, _ = await _register(app_client, "kiddr3", 3)
    res = await app_client.post("/api/kids/drill/mul_5/finish", headers=headers,
                                json={"answers": [{"q": "7 × 8", "given": "56", "ms": 900}]})
    assert res.status_code == 422
