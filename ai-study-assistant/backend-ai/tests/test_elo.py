"""Elo ratings for the kids' question banks (app/kids/elo.py) and their use when choosing questions."""
import random
import uuid

import pytest
from sqlalchemy import select

import app.core.database as coredb
from app.config import settings
from app.kids import elo, math1, phonics
from app.models.models import EloRating
from tests.family_fixtures import linked_child

PW = "hunter22"


def test_expected_and_update():
    assert elo.expected(0.0, 0.0) == pytest.approx(0.5)
    assert elo.expected(1.0, 0.0) > 0.7 > elo.expected(0.0, 1.0)
    learner, item = elo.step(elo.Rating(), elo.Rating(), correct=True)
    assert learner.rating > 0 > item.rating and learner.n == item.n == 1
    learner, item = elo.step(elo.Rating(), elo.Rating(), correct=False)
    assert learner.rating < 0 < item.rating


def test_k_shrinks_with_answers_but_a_child_keeps_learning():
    assert elo.k_factor(0, 1.0, 0.05) > elo.k_factor(20, 1.0, 0.05) > elo.k_factor(200, 1.0, 0.05)
    assert elo.k_factor(10_000, elo.LEARNER_K, elo.LEARNER_C, elo.LEARNER_K_MIN) == elo.LEARNER_K_MIN


def test_a_question_most_children_miss_becomes_hard():
    ratings = elo.Ratings()
    for child in range(20):
        ratings.record(child, "math", "m1_dem", "hard-one", correct=child % 5 == 0)
        ratings.record(child, "math", "m1_dem", "easy-one", correct=True)
    assert ratings.get(elo.ITEM, elo.item_key("math", "hard-one")).rating > 0.5
    assert ratings.get(elo.ITEM, elo.item_key("math", "easy-one")).rating < -0.5
    # a new child is predicted to find the hard one harder
    assert ratings.predict("new", "math", "m1_dem", "hard-one") < ratings.predict("new", "math", "m1_dem", "easy-one")


def test_record_returns_the_prediction_made_before_the_answer():
    ratings = elo.Ratings()
    assert ratings.record("a", "math", "s", "q", True) == pytest.approx(0.5)
    assert ratings.record("a", "math", "s", "q", True) > 0.5


# --- choosing questions ---------------------------------------------------------------------------------------------
def test_without_predictions_the_session_is_unchanged():
    topic = math1.BANK.topics_for_grade(1)[0].code
    plain = math1.BANK.build_session(1, topic, (), random.Random(7))
    again = math1.BANK.build_session(1, topic, (), random.Random(7), predict=None)
    assert [it.id for it in plain] == [it.id for it in again]


def test_flat_predictions_change_nothing_but_order_by_chance():
    topic = math1.BANK.topics_for_grade(1)[0].code
    session = math1.BANK.build_session(1, topic, (), random.Random(1), predict=lambda it: 0.5)
    assert len(session) == min(len(math1.BANK.topics[topic].items), 10)


def test_questions_near_three_in_four_come_first():
    topic = math1.BANK.topics_for_grade(1)[0]
    items = topic.items
    near = {it.id for it in items[:5]}
    predict = lambda it: 0.75 if it.id in near else 0.99   # noqa: E731 - the rest are too easy
    session = math1.BANK.build_session(1, topic.code, (), random.Random(2), size=5, predict=predict)
    assert {it.id for it in session} == near


def test_missed_questions_still_come_back_first():
    topic = math1.BANK.topics_for_grade(1)[0]
    missed = topic.items[-1]
    history = [(missed.skill, missed.id, False)]
    session = math1.BANK.build_session(1, topic.code, history, random.Random(3), size=3,
                                       predict=lambda it: 0.99)   # Elo calls it easy; it was missed anyway
    assert missed.id in {it.id for it in session}


# --- Thompson sampling ----------------------------------------------------------------------------------------------
def test_uncertainty_shrinks_with_answers_down_to_a_floor():
    assert elo.variance(0) == elo.DRAW_VAR_0
    assert elo.variance(0) > elo.variance(5) > elo.variance(50)
    assert elo.variance(10_000) == elo.DRAW_VAR_MIN


def test_draws_spread_less_for_a_well_known_child_and_never_go_far_above():
    def draws(n):
        rng = random.Random(4)
        return [elo.draw(elo.Rating(1.0, n), rng) for _ in range(2000)]

    new, known = draws(0), draws(200)
    assert max(new) <= 1.0 + elo.DRAW_MAX_UP and max(known) <= 1.0 + elo.DRAW_MAX_UP
    assert max(new) - min(new) > 2 * (max(known) - min(known))


def test_one_ability_is_drawn_per_topic_and_the_seed_decides_it():
    items = math1.BANK.topics_for_grade(1)[0].items[:5]
    ratings = elo.Ratings()

    def chances(seed):
        predict = ratings.sampler("kid", "math", [it.skill for it in items], random.Random(seed))
        return [predict(it) for it in items]

    assert len(set(chances(1))) == 1          # unrated questions of one topic: the same chance
    assert chances(1) == chances(1)
    assert len({chances(seed)[0] for seed in range(20)}) > 5


def test_missed_questions_come_back_with_thompson_sampling():
    topic = math1.BANK.topics_for_grade(1)[0]
    missed = topic.items[-1]
    predict = elo.Ratings().sampler("kid", "math", [topic.code], random.Random(5))
    session = math1.BANK.build_session(1, topic.code, [(missed.skill, missed.id, False)], random.Random(5), size=3,
                                       predict=predict)
    assert missed.id in {it.id for it in session}


async def test_predictor_without_rng_uses_the_estimate(app_client):
    items = math1.BANK.topics_for_grade(1)[0].items[:3]
    async with coredb.async_session() as db:
        plain = await elo.predictor(db, uuid.uuid4(), "math", items)
        drawn = await elo.predictor(db, uuid.uuid4(), "math", items, random.Random(1))
    assert [plain(it) for it in items] == [0.5] * 3
    assert drawn(items[0]) != 0.5


@pytest.mark.parametrize("enabled", [True, False])
async def test_the_setting_turns_drawing_on_and_off(app_client, no_rate_limit, monkeypatch, enabled):
    drawn = []
    real = elo.draw
    monkeypatch.setattr(elo, "draw", lambda learner, rng: drawn.append(1) or real(learner, rng))
    monkeypatch.setattr(settings, "kid_thompson_enabled", enabled)
    headers, _ = await _register(app_client, f"kidts{int(enabled)}", 1)
    res = await app_client.post("/api/kids/math/start", headers=headers, json={})
    assert res.status_code == 200 and res.json()["items"]
    assert bool(drawn) is enabled


# --- endpoints -------------------------------------------------------------------------------------------------------
async def _register(client, name, grade):
    res = await client.post("/api/auth/register",
                            json={"username": name, "email": f"{name}@example.com", "password": PW})
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    await client.patch("/api/auth/me", headers=headers, json={"grade_level": grade})
    uid = (await client.get("/api/auth/me", headers=headers)).json()["id"]
    return headers, uuid.UUID(uid)


async def _ratings():
    async with coredb.async_session() as db:
        return {(r.kind, r.key): (r.rating, r.n) for r in (await db.execute(select(EloRating))).scalars().all()}


async def test_finishing_a_session_teaches_the_ratings(app_client, no_rate_limit):
    headers, uid = await _register(app_client, "kidelo1", 1)
    session = (await app_client.post("/api/kids/phonics/start", headers=headers, json={})).json()
    items = session["items"]
    answers = [{"id": it["id"], "given": it["answer"] if i % 2 else "sai"} for i, it in enumerate(items)]
    await app_client.post("/api/kids/phonics/finish", headers=headers, json={"answers": answers})

    ratings = await _ratings()
    for i, it in enumerate(items):
        rating, n = ratings[(elo.ITEM, elo.item_key("phonics", it["id"]))]
        assert n >= 1 and (rating < 0 if i % 2 else rating > 0)   # answered right: easier; wrong: harder
    skills = {phonics.BANK.items[it["id"]].skill for it in items}
    assert all((elo.LEARNER, elo.learner_key(uid, s)) in ratings for s in skills)

    # the next session reads them (and still starts)
    again = await app_client.post("/api/kids/phonics/start", headers=headers, json={})
    assert again.status_code == 200 and again.json()["items"]


async def test_practice_goes_on_when_ratings_fail(app_client, no_rate_limit, monkeypatch):
    async def broken(*args, **kwargs):
        raise RuntimeError("no table")

    monkeypatch.setattr(elo, "_rows", broken)
    headers, _ = await _register(app_client, "kidelo2", 1)
    session = await app_client.post("/api/kids/math/start", headers=headers, json={})
    assert session.status_code == 200
    answers = [{"id": it["id"], "given": it["answer"]} for it in session.json()["items"]]
    result = await app_client.post("/api/kids/math/finish", headers=headers, json={"answers": answers})
    assert result.status_code == 200 and result.json()["star"]


def test_replay_reports_and_rebuilds_ratings():
    from scripts import elo_replay

    rows = []
    for t in range(30):
        child = f"c{t % 3}"
        rows.append((child, "math", "m1_dem", "easy-q", True))
        rows.append((child, "math", "m1_dem", "hard-q", t % 3 == 0))
    ratings, elo_pairs, base_pairs = elo_replay.replay(rows)
    assert len(elo_pairs) == len(base_pairs) == 60
    assert elo_pairs[0][0] == pytest.approx(0.5) and base_pairs[0][0] == pytest.approx(0.5)
    assert ratings.get(elo.ITEM, elo.item_key("math", "hard-q")).rating > ratings.get(
        elo.ITEM, elo.item_key("math", "easy-q")).rating
    # Elo tells the two questions apart; the topic rate cannot
    assert elo_replay.auc(elo_pairs) > elo_replay.auc(base_pairs)
    assert elo_replay.log_loss(elo_pairs) < elo_replay.log_loss(base_pairs)


# --- mastery in the parent's report ---------------------------------------------------------------------------------
def test_mastery_needs_enough_answers_and_follows_ability():
    assert elo.mastery_of(elo.Rating(2.0, elo.MASTERY_MIN - 1), [0.0]) is None
    assert elo.mastery_of(elo.Rating(2.0, 9), []) is None
    strong = elo.mastery_of(elo.Rating(2.0, 9), [0.0, 0.0])
    weak = elo.mastery_of(elo.Rating(-1.0, 9), [0.0, 0.0])
    assert strong.percent == 88 and strong.level == "strong" and strong.answers == 9
    assert weak.percent == 27 and weak.level == "weak"
    assert elo.mastery_of(elo.Rating(0.0, 9), [0.0]).level == "learning"


def test_mastery_counts_how_hard_the_topic_questions_are():
    # The same ability looks weaker on a topic full of hard questions.
    assert elo.mastery_of(elo.Rating(1.0, 9), [1.5, 1.5]).percent < elo.mastery_of(elo.Rating(1.0, 9), [0.0]).percent


async def test_parent_report_shows_mastery_for_bank_topics(app_client, no_rate_limit):
    res = await app_client.post("/api/auth/register", json={"username": "mom2", "email": "mom2@example.com",
                                                             "password": PW, "full_name": "Mẹ"})
    parent = {"Authorization": f"Bearer {res.json()['access_token']}"}
    kid = await linked_child(app_client, parent, name="Bé Na", grade_level=1)
    token = (await app_client.post(f"/api/family/children/{kid['id']}/session", headers=parent)).json()["access_token"]
    child = {"Authorization": f"Bearer {token}"}

    topic = "tv_dau_thanh"
    for _ in range(2):   # enough answers in one topic
        session = (await app_client.post("/api/kids/phonics/start", headers=child, json={"topic": topic})).json()
        answers = [{"id": it["id"], "given": it["answer"]} for it in session["items"]]
        await app_client.post("/api/kids/phonics/finish", headers=child, json={"answers": answers})
    # a worksheet sum: not a question-bank topic, so no mastery
    await app_client.post("/api/kids/worksheet/check", headers=child, json={"items": [{"q": "2 + 3", "given": "5"}]})

    skills = (await app_client.get(f"/api/family/children/{kid['id']}/report", headers=parent)).json()["skills"]
    by_skill = {s["skill"]: s for s in skills["skills"]}
    mastery = by_skill[topic]["mastery"]
    assert mastery["answers"] >= elo.MASTERY_MIN and mastery["percent"] > 50 and mastery["level"] in ("learning", "strong")
    assert all(s["mastery"] is None for k, s in by_skill.items() if k != topic)
