"""RL Agent — updates the difficulty based on the learner's form.

Changes from the old version:
- update_state() is now async and takes a db session.
- State is loaded/saved through state_store (Redis + PostgreSQL) instead of an in-RAM dict.
- get_current_difficulty() lets /quiz/generate read the current difficulty
  of the user without having to update the state.
- update_state() chooses the next level by Thompson sampling (app/rl/bandit.py) instead of fixed thresholds.
  ``next_index`` / ``next_index_kid`` keep the old threshold rule for callers that still use it (code practice).
"""
from __future__ import annotations

import logging
import random
from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.rl import bandit
from app.rl.reward import CORRECTNESS_WEIGHT, SPEED_WEIGHT, compute_kid_reward, compute_reward
from app.rl.state_store import load_state, save_state

logger = logging.getLogger(__name__)

DIFFICULTY_LEVELS = ["easy", "medium", "hard"]
PROMOTE_THRESHOLD = 0.7
DEMOTE_THRESHOLD = 0.35
KID_WINDOW = 3   # school learners: answers judged together before the level may move


def next_index(idx: int, reward: float) -> int:
    """Shared policy (quiz and code practice): high reward => up one level, low => down one level, otherwise unchanged."""
    idx = max(0, min(int(idx), len(DIFFICULTY_LEVELS) - 1))
    if reward >= PROMOTE_THRESHOLD:
        return min(idx + 1, len(DIFFICULTY_LEVELS) - 1)
    if reward <= DEMOTE_THRESHOLD:
        return max(idx - 1, 0)
    return idx


async def get_current_difficulty(user_id: str, db: AsyncSession) -> str:
    """Return the user's current difficulty label without changing the state.

    Used by /quiz/generate to get a suitable difficulty when generating questions.
    """
    state = await load_state(user_id, db)
    idx = max(0, min(state.get("difficulty_index", 0), len(DIFFICULTY_LEVELS) - 1))
    return DIFFICULTY_LEVELS[idx]


def next_index_kid(idx: int, history: list[float], answers_at_level: int) -> int:
    """Policy for school learners: judge a small window, not a single answer.

    One lucky guess must not push a 7-year-old up a level, and one slip must not push them down. The level only
    moves once they have answered ``KID_WINDOW`` questions at the current level, using the mean reward of the
    last ``KID_WINDOW`` answers with the same thresholds as ``next_index``.
    """
    if answers_at_level < KID_WINDOW or len(history) < KID_WINDOW:
        return max(0, min(int(idx), len(DIFFICULTY_LEVELS) - 1))
    window = history[-KID_WINDOW:]
    return next_index(idx, sum(window) / len(window))


async def update_state(
    user_id: str, quiz_result: dict[str, Any], db: AsyncSession, grade: Optional[int] = None,
    rng: Optional[random.Random] = None,
) -> str:
    """Take the answer result, update the State and return the next difficulty.

    :param user_id:    user identifier (UUID string)
    :param quiz_result: dict containing is_correct (bool), response_time_s (float),
                        hints_used (int)
    :param db:         async DB session (to persist the state)
    :param grade:      school grade when child mode applies (``app.kids.grade_of``): speed is ignored and the
                       level moves at most one step per answer. None = adult reward, any level may follow.
    :param rng:        random source of the Thompson draw (tests pass a seeded one)
    :return: the next difficulty label — "easy" | "medium" | "hard"
    """
    if not user_id:
        raise ValueError("user_id must not be empty.")

    is_correct = bool(quiz_result.get("is_correct", False))
    response_time_s = float(quiz_result.get("response_time_s", 0.0))
    hints_used = int(quiz_result.get("hints_used", 0))

    if grade is None:
        reward = compute_reward(is_correct, response_time_s, hints_used)
    else:
        if response_time_s < 0:  # same validation as the adult path
            raise ValueError("response_time_s can not be negative.")
        reward = compute_kid_reward(is_correct, hints_used)

    # Load the current state
    state = await load_state(user_id, db)
    history: list[float] = state.get("reward_history", [])
    history.append(reward)
    current = max(0, min(int(state.get("difficulty_index", 0)), len(DIFFICULTY_LEVELS) - 1))
    answers_at_level = int(state.get("answers_at_level", 0)) + 1

    # Learn from the answer at the level just served, then draw the next level (Thompson sampling). The adult
    # reward tops out at CORRECTNESS_WEIGHT + SPEED_WEIGHT (an instant right answer): that counts as full success.
    success = reward if grade is not None else min(1.0, reward / (CORRECTNESS_WEIGHT + SPEED_WEIGHT))
    belief = bandit.update(bandit.belief_of(state), current, success)
    idx = bandit.choose(belief, current, rng, max_step=None if grade is None else 1)
    if idx != current:
        answers_at_level = 0

    new_state = {"difficulty_index": idx, "reward_history": history, "answers_at_level": answers_at_level,
                 "ability": [round(belief[0], 4), round(belief[1], 4)]}

    # Persist state (Redis + DB)
    await save_state(user_id, new_state, db)

    next_difficulty = DIFFICULTY_LEVELS[idx]
    logger.info(
        "RL update user=%s reward=%.2f ability=%.2f±%.2f next_difficulty=%s",
        user_id, reward, belief[0], belief[1] ** 0.5, next_difficulty,
    )
    return next_difficulty
