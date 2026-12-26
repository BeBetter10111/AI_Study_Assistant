"""Achievements on the kids screen (app/kids/rewards.py): streak of learning days, right answers in a row, bonus
stars given once."""
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from asa_common.rate_limiter import limiter
from sqlalchemy import update

import app.core.database as coredb
from app.kids import family, rewards
from app.kids.family import stars_of
from app.models import Flashcard, KidActivity, KidProfile, SkillAttempt
from tests.family_fixtures import bearer, linked_child

PW = "parentpassword1"


@pytest.fixture(autouse=True)
def _no_limit(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)


# --- Pure counting ----------------------------------------------------------------------------------------------
D = date(2026, 12, 22)


def test_streak_counts_days_in_a_row_ending_today():
    assert rewards.streak_from_days([D, D - timedelta(1), D - timedelta(2)], D) == 3


def test_streak_is_kept_until_today_is_over():
    assert rewards.streak_from_days([D - timedelta(1), D - timedelta(2)], D) == 2


def test_streak_breaks_on_a_missed_day():
    assert rewards.streak_from_days([D, D - timedelta(2), D - timedelta(3)], D) == 1
    assert rewards.streak_from_days([D - timedelta(2)], D) == 0
    assert rewards.streak_from_days([], D) == 0


def test_combo_runs_best_and_current():
    assert rewards.combo_runs([True, True, True, False, True]) == (3, 1)
    assert rewards.combo_runs([False, True, True]) == (2, 2)
    assert rewards.combo_runs([]) == (0, 0)


# --- Through the API --------------------------------------------------------------------------------------------
async def _child_headers(client):
    res = await client.post("/api/auth/register", json={"username": "mom", "email": "mom@example.com",
                                                          "password": PW})
    parent = bearer(res.json()["access_token"])
    kid = await linked_child(client, parent)
    session = (await client.post(f"/api/family/children/{kid['id']}/session", headers=parent)).json()
    return parent, kid, bearer(session["access_token"])


async def _answers(child_id, results, start=None):
    start = start or datetime.now(timezone.utc) - timedelta(minutes=len(results))
    async with coredb.async_session() as s:
        for i, ok in enumerate(results):
            s.add(SkillAttempt(user_id=uuid.UUID(child_id), skill="add_10", question=f"{i}+1",
                               given=i + 1 if ok else 0, expected=i + 1, is_correct=ok, source="worksheet",
                               created_at=start + timedelta(seconds=i)))
        await s.commit()


async def _learnt_on(child_id, days_ago):
    async with coredb.async_session() as s:
        s.add(KidActivity(user_id=uuid.UUID(child_id), day=family.today() - timedelta(days=days_ago),
                          seconds=0, questions=1, hints=0, correct=1, safety=0))
        await s.commit()


async def test_nothing_earned_at_first(app_client):
    _, _, child = await _child_headers(app_client)
    data = (await app_client.get("/api/kids/rewards", headers=child)).json()
    assert data["streak"] == 0 and data["best_combo"] == 0 and data["new"] == []
    assert not any(a["earned"] for a in data["achievements"])


async def test_three_right_in_a_row_gives_bonus_stars_once(app_client):
    _, kid, child = await _child_headers(app_client)
    await _answers(kid["id"], [True, True, True])
    data = (await app_client.get("/api/kids/rewards", headers=child)).json()
    assert data["best_combo"] == 3 and data["current_combo"] == 3
    assert [a["code"] for a in data["new"]] == ["combo_3"]
    assert data["stars"] == rewards.BY_CODE["combo_3"].bonus
    again = (await app_client.get("/api/kids/rewards", headers=child)).json()
    assert again["new"] == [] and again["stars"] == data["stars"]
    async with coredb.async_session() as s:
        assert (await s.get(KidProfile, uuid.UUID(kid["id"]))).stars == data["stars"]


async def test_streak_of_three_days(app_client):
    _, kid, child = await _child_headers(app_client)
    await _learnt_on(kid["id"], 1)
    await _learnt_on(kid["id"], 2)
    await _answers(kid["id"], [False])   # today: one answer, even a wrong one, is a day of learning
    data = (await app_client.get("/api/kids/rewards", headers=child)).json()
    assert data["streak"] == 3
    assert "streak_3" in [a["code"] for a in data["new"]]


async def test_parent_sees_streak_and_badges_without_awarding(app_client):
    parent, kid, child = await _child_headers(app_client)
    await _answers(kid["id"], [True] * 5)
    listed = (await app_client.get("/api/family/children", headers=parent)).json()
    me = next(c for c in listed if c["id"] == kid["id"])
    assert me["best_combo"] == 5 and me["badges"] == []       # not yet seen by the child
    await app_client.get("/api/kids/rewards", headers=child)
    listed = (await app_client.get("/api/family/children", headers=parent)).json()
    me = next(c for c in listed if c["id"] == kid["id"])
    assert len(me["badges"]) == 2 and me["stars"] == 2 + 3


async def test_adults_cannot_read_kid_rewards(app_client):
    parent, _, _ = await _child_headers(app_client)
    assert (await app_client.get("/api/kids/rewards", headers=parent)).status_code == 403


# --- Every star is counted on the server (kept after a reload, seen by the parent) -------------------------------
async def _stars(child_id):
    async with coredb.async_session() as s:
        return await stars_of(s, uuid.UUID(child_id))


async def test_practice_session_star_is_saved(app_client):
    _, kid, child = await _child_headers(app_client)
    session = (await app_client.post("/api/kids/math/start", headers=child, json={})).json()
    answers = [{"id": it["id"], "given": it["answer"]} for it in session["items"]]
    result = (await app_client.post("/api/kids/math/finish", headers=child, json={"answers": answers})).json()
    assert result["star"] is True and await _stars(kid["id"]) == 1


async def test_failed_practice_session_gives_no_star(app_client):
    _, kid, child = await _child_headers(app_client)
    session = (await app_client.post("/api/kids/math/start", headers=child, json={})).json()
    answers = [{"id": it["id"], "given": None} for it in session["items"]]
    result = (await app_client.post("/api/kids/math/finish", headers=child, json={"answers": answers})).json()
    assert result["star"] is False and await _stars(kid["id"]) == 0


async def test_worksheet_star_only_when_complete_and_right(app_client):
    _, kid, child = await _child_headers(app_client)
    url = "/api/kids/worksheet/check"
    res = (await app_client.post(url, headers=child, json={"items": [{"q": "2 + 3", "given": "5"}]})).json()
    assert res["star"] is False                                        # not the whole worksheet yet
    res = (await app_client.post(url, headers=child, json={"items": [{"q": "2 + 3", "given": "6"}],
                                                           "complete": True})).json()
    assert res["star"] is False                                        # claimed, but wrong
    res = (await app_client.post(url, headers=child, json={"items": [{"q": "4 + 1", "given": "5"}],
                                                           "complete": True})).json()
    assert res["star"] is True and await _stars(kid["id"]) == 1


async def test_drill_new_best_star_is_saved(app_client):
    _, kid, child = await _child_headers(app_client)
    deck = (await app_client.get("/api/kids/drill/decks", headers=child)).json()[0]["code"]
    items = (await app_client.post(f"/api/kids/drill/{deck}/start", headers=child)).json()["items"]
    from app.kids import worksheet as ws
    answers = [{"q": it["q"], "given": str(ws.answer_of(*ws.parse_sum(it["q"]))), "ms": 900} for it in items[:2]]
    res = (await app_client.post(f"/api/kids/drill/{deck}/finish", headers=child, json={"answers": answers})).json()
    assert res["new_best"] is True and await _stars(kid["id"]) == 1
    res = (await app_client.post(f"/api/kids/drill/{deck}/finish", headers=child, json={"answers": answers})).json()
    assert res["new_best"] is False and await _stars(kid["id"]) == 1


async def test_review_session_star_when_nothing_is_due(app_client):
    _, kid, child = await _child_headers(app_client)
    await app_client.post("/api/kids/worksheet/check", headers=child, json={"items": [{"q": "2 + 3", "given": "6"}]})
    async with coredb.async_session() as s:   # a mistake card is due tomorrow: make it due today
        await s.execute(update(Flashcard).values(due_on=family.today()))
        await s.commit()
    (card,) = (await app_client.get("/api/kids/cards/today", headers=child)).json()["cards"]
    res = (await app_client.post(f"/api/kids/cards/{card['id']}/review", headers=child, json={"given": "5"})).json()
    assert res["due_left"] == 0 and res["star"] is True and await _stars(kid["id"]) == 1
