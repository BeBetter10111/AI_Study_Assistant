"""Pure-logic tests — no DB/API needed, run extremely fast in CI."""
import random

import pytest

from app.rl import agent
from app.rl.reward import compute_reward


def test_reward_is_high_for_fast_correct_answer():
    assert compute_reward(True, 2.0, 0) > 0.8


def test_reward_is_zero_for_slow_wrong_answer():
    assert compute_reward(False, 60.0, 5) == 0.0


def test_reward_rejects_negative_time():
    with pytest.raises(ValueError):
        compute_reward(True, -1.0, 0)


def test_reward_rejects_negative_hints():
    with pytest.raises(ValueError):
        compute_reward(True, 1.0, -1)


def test_reward_is_always_clamped_between_0_and_1():
    assert 0.0 <= compute_reward(True, 0.0, 0) <= 1.0
    assert 0.0 <= compute_reward(False, 1000.0, 100) <= 1.0


@pytest.fixture
def memory_store(monkeypatch):
    """The agent persists through Redis + Postgres (state_store); here a dict stands in so the test checks the
    promotion/demotion policy itself, not the storage."""
    states = {}

    async def load(user_id, db):
        return dict(states.get(user_id, {"difficulty_index": 0, "reward_history": []}))

    async def save(user_id, state, db):
        states[user_id] = dict(state)

    monkeypatch.setattr(agent, "load_state", load)
    monkeypatch.setattr(agent, "save_state", save)
    return states


async def test_difficulty_promotes_after_consecutive_correct_answers(memory_store):
    # Thompson sampling is random: over many seeded learners, steady fast right answers end on "hard".
    finals = []
    for seed in range(40):
        rng = random.Random(seed)
        for _ in range(20):
            difficulty = await agent.update_state(
                f"promote-{seed}", {"is_correct": True, "response_time_s": 1.0, "hints_used": 0}, db=None, rng=rng
            )
        finals.append(difficulty)
    assert finals.count("hard") >= 32
    assert finals.count("easy") <= 1
    assert len(memory_store["promote-0"]["reward_history"]) == 20


async def test_difficulty_demotes_after_consecutive_wrong_answers(memory_store):
    for seed in range(20):
        memory_store[f"demote-{seed}"] = {"difficulty_index": 1, "reward_history": []}  # start at medium
        rng = random.Random(seed)
        for _ in range(5):
            difficulty = await agent.update_state(
                f"demote-{seed}", {"is_correct": False, "response_time_s": 40.0, "hints_used": 3}, db=None, rng=rng
            )
        assert difficulty == "easy"


async def test_current_difficulty_reads_state_without_changing_it(memory_store):
    memory_store["u"] = {"difficulty_index": 2, "reward_history": [0.9]}
    assert await agent.get_current_difficulty("u", db=None) == "hard"
    assert memory_store["u"]["reward_history"] == [0.9]


async def test_update_state_requires_user_id(memory_store):
    with pytest.raises(ValueError):
        await agent.update_state("", {"is_correct": True}, db=None)
