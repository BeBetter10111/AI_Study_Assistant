"""Review cards: Leitner schedule, built-in decks, cards from worksheet mistakes, and the review endpoints."""
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import select

import app.core.database as coredb
from app.api.security.rate_limiter import limiter
from app.kids import family as kid_family
from app.kids import flashcards as fc
from app.kids import worksheet as ws
from app.models.models import Flashcard

PW = "firstpassword1"
TODAY = date(2026, 12, 2)


@pytest.fixture(autouse=True)
def _fixed_day(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(kid_family, "today", lambda now=None: TODAY)


# --- schedule --------------------------------------------------------------------------------------------------------
def test_right_answers_climb_the_boxes():
    box, due = 1, TODAY
    seen = []
    for _ in range(5):
        box, due = fc.after_review(box, True, TODAY)
        seen.append((box, (due - TODAY).days))
    assert seen == [(2, 2), (3, 4), (4, 7), (5, 14), (5, fc.MASTERED_DAYS)]


def test_wrong_answer_goes_back_to_box_1_tomorrow():
    assert fc.after_review(4, False, TODAY) == (1, TODAY + timedelta(days=1))


def test_new_deck_cards_are_spread_over_days():
    dues = fc.new_card_due_dates(12, TODAY)
    assert dues.count(TODAY) == fc.NEW_PER_DAY
    assert dues[-1] == TODAY + timedelta(days=2)


def test_decks_are_valid_and_follow_the_grade():
    for deck in fc.DECKS.values():
        assert deck.sums and len(set(deck.fronts)) == len(deck.fronts)
        for front in deck.fronts:
            assert ws.parse_sum(front) is not None
    assert fc.DECKS["sub_borrow_20"].fronts and all(
        ws.classify(*ws.parse_sum(f)) == "sub_borrow_20" for f in fc.DECKS["sub_borrow_20"].fronts)
    assert all(ws.classify(*ws.parse_sum(f)) == "add_carry_20" for f in fc.DECKS["add_carry_20"].fronts)
    grade1 = {d.code for d in fc.decks_for_grade(1)}
    assert grade1 == {"add_10", "sub_10", "add_100", "sub_100"}
    for op in ("add", "sub"):   # lớp 1 within 100: no carrying, no borrowing
        assert {ws.classify(*ws.parse_sum(f)) for f in fc.DECKS[f"{op}_100"].fronts} <= {
            f"{op}_10", f"{op}_{'nocarry' if op == 'add' else 'noborrow'}_20",
            f"{op}_{'nocarry' if op == 'add' else 'noborrow'}_100"}
    assert {"mul_2", "mul_5", "div_2", "div_5"} <= {d.code for d in fc.decks_for_grade(2)}
    assert "mul_7" not in {d.code for d in fc.decks_for_grade(2)}
    assert len(fc.decks_for_grade(3)) == len(fc.DECKS)


# --- endpoints -------------------------------------------------------------------------------------------------------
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


async def _cards(uid):
    async with coredb.async_session() as s:
        return {c.front: c for c in (await s.execute(
            select(Flashcard).where(Flashcard.user_id == uuid.UUID(uid))
        )).scalars()}


async def _move_due(uid, front, day):
    async with coredb.async_session() as s:
        card = (await s.execute(select(Flashcard).where(
            Flashcard.user_id == uuid.UUID(uid), Flashcard.front == front))).scalar_one()
        card.due_on = day
        await s.commit()


async def test_adults_have_no_cards(app_client):
    headers, _ = await _register(app_client, "adult")
    assert (await app_client.get("/api/kids/cards/today", headers=headers)).status_code == 403


async def test_worksheet_mistake_becomes_a_card_due_tomorrow(app_client):
    headers, uid = await _register(app_client, "kid", grade=2)
    res = await app_client.post("/api/kids/worksheet/check", headers=headers, json={"items": [
        {"q": "27 + 15", "given": "32"}, {"q": "12 + 5", "given": "17"},
    ]})
    assert res.status_code == 200
    cards = await _cards(uid)
    assert list(cards) == ["27 + 15"]
    card = cards["27 + 15"]
    assert (card.box, card.due_on, card.answer, card.source) == (1, TODAY + timedelta(days=1), 42, "mistake")

    today = (await app_client.get("/api/kids/cards/today", headers=headers)).json()
    assert today["cards"] == [] and today["due_total"] == 0 and today["total"] == 1


async def test_review_flow_wrong_then_right(app_client):
    headers, uid = await _register(app_client, "kid2", grade=2)
    await app_client.post("/api/kids/worksheet/check", headers=headers,
                          json={"items": [{"q": "27 + 15", "given": "32"}]})
    await _move_due(uid, "27 + 15", TODAY)

    today = (await app_client.get("/api/kids/cards/today", headers=headers)).json()
    (card,) = today["cards"]
    assert card["front"] == "27 + 15" and card["from_mistake"] and "answer" not in card

    wrong = (await app_client.post(f"/api/kids/cards/{card['id']}/review", headers=headers,
                                   json={"given": "32"})).json()
    assert wrong["correct"] is False and wrong["answer"] == 42 and "nhớ 1" in wrong["hint"]
    assert wrong["box"] == 1 and wrong["due_on"] == str(TODAY + timedelta(days=1)) and wrong["due_left"] == 0

    # Not due any more today.
    again = await app_client.post(f"/api/kids/cards/{card['id']}/review", headers=headers, json={"given": "42"})
    assert again.status_code == 409

    await _move_due(uid, "27 + 15", TODAY)
    right = (await app_client.post(f"/api/kids/cards/{card['id']}/review", headers=headers,
                                   json={"given": "42"})).json()
    assert right["correct"] is True and right["answer"] is None and right["box"] == 2
    assert right["due_on"] == str(TODAY + timedelta(days=2))

    # Missing the same sum on a worksheet again sends the card back to box 1.
    await app_client.post("/api/kids/worksheet/check", headers=headers,
                          json={"items": [{"q": "27 + 15", "given": "312"}]})
    card_row = (await _cards(uid))["27 + 15"]
    assert card_row.box == 1 and card_row.lapses == 2


async def test_decks_add_once_and_spread(app_client):
    headers, uid = await _register(app_client, "kid3", grade=1)
    decks = (await app_client.get("/api/kids/cards/decks", headers=headers)).json()
    assert {d["code"] for d in decks} == {"add_10", "sub_10", "add_100", "sub_100"} and all(d["added"] == 0 for d in decks)

    assert (await app_client.post("/api/kids/cards/decks/mul_7", headers=headers)).status_code == 404

    res = (await app_client.post("/api/kids/cards/decks/add_10", headers=headers)).json()
    size = len(fc.DECKS["add_10"].sums)
    assert res == {"added": size, "due_today": fc.NEW_PER_DAY}
    again = (await app_client.post("/api/kids/cards/decks/add_10", headers=headers)).json()
    assert again["added"] == 0

    decks = {d["code"]: d for d in (await app_client.get("/api/kids/cards/decks", headers=headers)).json()}
    assert decks["add_10"]["added"] == size

    today = (await app_client.get("/api/kids/cards/today", headers=headers)).json()
    assert len(today["cards"]) == fc.NEW_PER_DAY and today["total"] == size


async def test_mistakes_come_first_and_session_is_capped(app_client):
    headers, uid = await _register(app_client, "kid4", grade=3)
    for code in ("mul_7", "mul_8"):
        await app_client.post(f"/api/kids/cards/decks/{code}", headers=headers)
    async with coredb.async_session() as s:
        for card in (await s.execute(select(Flashcard).where(Flashcard.user_id == uuid.UUID(uid)))).scalars():
            card.due_on = TODAY
        await s.commit()
    await app_client.post("/api/kids/worksheet/check", headers=headers,
                          json={"items": [{"q": "56 : 7", "given": "9"}]})
    await _move_due(uid, "56 : 7", TODAY)

    today = (await app_client.get("/api/kids/cards/today", headers=headers)).json()
    assert len(today["cards"]) == fc.SESSION_SIZE and today["due_total"] == 21
    assert today["cards"][0]["front"] == "56 : 7" and today["cards"][0]["from_mistake"]


async def test_cannot_review_someone_elses_card(app_client):
    headers, uid = await _register(app_client, "kid5", grade=1)
    other, _ = await _register(app_client, "kid6", grade=1)
    await app_client.post("/api/kids/cards/decks/add_10", headers=headers)
    card_id = (await app_client.get("/api/kids/cards/today", headers=headers)).json()["cards"][0]["id"]
    res = await app_client.post(f"/api/kids/cards/{card_id}/review", headers=other, json={"given": "2"})
    assert res.status_code == 404
    bad = await app_client.post(f"/api/kids/cards/{card_id}/review", headers=headers, json={"given": "abc"})
    assert bad.status_code == 422
