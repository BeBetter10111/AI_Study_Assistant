"""Thompson sampling over the difficulty levels (app/rl/bandit.py)."""
import math
import random

import pytest

from app.rl import agent, bandit


def _learner(theta):
    """A simulated learner whose chance at level k follows the bandit's own model with true ability ``theta``."""
    return lambda level: 1.0 / (1.0 + math.exp(-(theta - bandit.OFFSETS[level])))


def _run(chance, answers, seed, max_step=1, start=0):
    rng = random.Random(seed)
    belief, level, path = bandit.PRIOR, start, []
    for _ in range(answers):
        reward = 1.0 if rng.random() < chance(level) else 0.0
        belief = bandit.update(belief, level, reward)
        level = bandit.choose(belief, level, rng, max_step)
        path.append(level)
    return belief, path


def _mean_level(chance, seeds=150, answers=30, tail=10):
    return sum(sum(path[-tail:]) / tail for _, path in (_run(chance, answers, s) for s in range(seeds))) / seeds


def test_right_answers_raise_and_wrong_answers_lower_the_belief():
    mu, var = bandit.PRIOR
    up = bandit.update((mu, var), 0, 1.0)
    down = bandit.update((mu, var), 0, 0.0)
    assert up[0] > mu > down[0]
    assert up[1] < var + bandit.DRIFT          # an answer is information
    partial = bandit.update((mu, var), 0, 0.6)  # a fractional reward lands in between
    assert down[0] < partial[0] < up[0]


def test_a_surprise_moves_the_belief_more():
    # Right at "hard" says more than right at "easy".
    belief = (0.0, 1.0)
    assert bandit.update(belief, 2, 1.0)[0] - 0.0 > bandit.update(belief, 0, 1.0)[0] - 0.0


@pytest.mark.parametrize("chance, low, high", [
    (lambda level: 1.0, 1.6, 2.0),       # always right: settles on "hard"
    (lambda level: 0.0, 0.0, 0.05),      # always wrong: stays on "easy"
    (_learner(-1.0), 0.0, 0.3),          # weak: "easy" is already right ~3 times in 4
    (_learner(1.6), 0.6, 1.4),           # medium right ~83%, hard ~47%: around "medium"
])
def test_settles_where_the_learner_is_right_about_three_times_in_four(chance, low, high):
    assert low <= _mean_level(chance) <= high


def test_explores_but_never_jumps_two_levels_for_a_child():
    for seed in range(50):
        _, path = _run(lambda level: 1.0, 20, seed, max_step=1)
        assert all(abs(a - b) <= 1 for a, b in zip([0] + path, path))


def test_follows_a_learner_who_slips():
    # Right for 20 answers, then wrong: the belief drifts back and the level comes down.
    rng = random.Random(3)
    belief, level = bandit.PRIOR, 0
    for t in range(40):
        belief = bandit.update(belief, level, 1.0 if t < 20 else 0.0)
        level = bandit.choose(belief, level, rng, 1)
        if t == 19:
            assert level >= 1
    assert level == 0


def test_old_or_damaged_state_starts_from_the_prior():
    assert bandit.belief_of({}) == bandit.PRIOR
    assert bandit.belief_of({"ability": "x"}) == bandit.PRIOR
    assert bandit.belief_of({"ability": [1.0, -2.0]}) == bandit.PRIOR
    assert bandit.belief_of({"ability": [0.5, 0.3]}) == (0.5, 0.3)


@pytest.fixture
def memory_store(monkeypatch):
    states = {}

    async def load(user_id, db):
        return dict(states.get(user_id, {"difficulty_index": 0, "reward_history": [], "answers_at_level": 0}))

    async def save(user_id, state, db):
        states[user_id] = dict(state)

    monkeypatch.setattr(agent, "load_state", load)
    monkeypatch.setattr(agent, "save_state", save)
    return states


async def test_update_state_keeps_the_old_fields_and_saves_the_belief(memory_store):
    memory_store["u"] = {"difficulty_index": 1, "reward_history": [0.4]}   # saved before the bandit
    level = await agent.update_state("u", {"is_correct": True, "hints_used": 0}, db=None, grade=1,
                                     rng=random.Random(0))
    state = memory_store["u"]
    assert level in agent.DIFFICULTY_LEVELS
    assert state["difficulty_index"] == agent.DIFFICULTY_LEVELS.index(level)
    assert state["reward_history"] == [0.4, 1.0]
    assert len(state["ability"]) == 2 and state["ability"][0] > bandit.PRIOR[0]
    assert await agent.get_current_difficulty("u", db=None) == level
