"""Coding level — the study assistant's RL (``app.rl``) applied to programming skill.

Same policy as the quiz (``agent.next_index``: high reward moves up a level, low reward moves down), different signal source:
* Solving a problem (first AC): reward = ``compute_practice_reward(True, wrong attempts, hint levels used)``.
* Stuck: the ``STUCK_AFTER``-th wrong submission on an unsolved problem => reward 0 (counted once per problem).

A signal may CHANGE the level only when it is evidence in the right direction:
* promotion only when the problem is at a level >= the current level (solving an easier problem proves nothing);
* demotion only when the problem is at a level <= the current level (getting stuck on a harder problem is normal).

The level is used to suggest the "next problem": prefer an in-progress problem at the level, then a new problem at the level, then the nearest level.
"""
from __future__ import annotations

import json
import logging
from typing import Dict, List, Optional

from asa_common.levels import DIFFICULTY_LEVELS, next_index
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models import HintRequest, Problem, Submission, UserPracticeLevel, UserProblemSolve
from app.practice.reward import compute_practice_reward

logger = logging.getLogger(__name__)

STUCK_AFTER = 3
FAILED_VERDICTS = ("WA", "TLE", "MLE", "RE", "OLE")  # CE / SE say nothing about the algorithm
LEVEL_LABELS = {"easy": "Basic", "medium": "Intermediate", "hard": "Advanced"}
MAX_HISTORY = 100


def difficulty_index(difficulty: str) -> int:
    return DIFFICULTY_LEVELS.index(difficulty) if difficulty in DIFFICULTY_LEVELS else 0


def decide(level_idx: int, problem_idx: int, reward: float) -> int:
    """New level after a signal (see the "right direction" rule at the top of the module)."""
    proposed = next_index(level_idx, reward)
    if proposed > level_idx and problem_idx < level_idx:
        return level_idx
    if proposed < level_idx and problem_idx > level_idx:
        return level_idx
    return proposed


# ------------------------------------------------------------------------------------------------------------
# Worker side (sync)
# ------------------------------------------------------------------------------------------------------------

def _wrong_attempts(session: Session, sub: Submission) -> int:
    return int(session.execute(
        select(func.count()).select_from(Submission).where(
            Submission.user_id == sub.user_id, Submission.problem_id == sub.problem_id,
            Submission.verdict.in_(FAILED_VERDICTS), Submission.created_at <= sub.created_at)
    ).scalar() or 0)


def update_after_verdict(session: Session, sub: Submission, problem: Problem, *, first_solve: bool) -> Optional[Dict]:
    """Called inside the worker's transaction after judging a practice problem. Returns the change (to notify the learner) or None."""
    if sub.flagged or problem.status != "published":
        return None
    state = session.get(UserPracticeLevel, sub.user_id)
    if state is None:
        state = UserPracticeLevel(user_id=sub.user_id, difficulty_index=0, reward_history_json="[]",
                                  stuck_problems_json="[]")
        session.add(state)
    stuck: List[str] = json.loads(state.stuck_problems_json or "[]")

    if first_solve:
        hints = int(session.execute(
            select(func.max(HintRequest.level)).where(HintRequest.user_id == sub.user_id,
                                                      HintRequest.problem_id == problem.id)
        ).scalar() or 0)
        wrong = _wrong_attempts(session, sub)
        reward = compute_practice_reward(True, wrong, hints)
        signal = "solved"
    elif sub.verdict in FAILED_VERDICTS and str(problem.id) not in stuck:
        if session.get(UserProblemSolve, (sub.user_id, problem.id)) is not None:
            return None  # failing again on an already solved problem says nothing new
        if _wrong_attempts(session, sub) < STUCK_AFTER:
            return None
        stuck.append(str(problem.id))
        reward = compute_practice_reward(False, 0, 0)
        signal = "stuck"
    else:
        return None

    before = state.difficulty_index or 0
    after = decide(before, difficulty_index(problem.difficulty), reward)
    history = (json.loads(state.reward_history_json or "[]") + [round(reward, 3)])[-MAX_HISTORY:]
    state.difficulty_index = after
    state.reward_history_json = json.dumps(history)
    state.stuck_problems_json = json.dumps(stuck[-500:])
    logger.info("Practice level user=%s signal=%s reward=%.2f %s->%s", sub.user_id, signal, reward,
                DIFFICULTY_LEVELS[before], DIFFICULTY_LEVELS[after])
    return {"signal": signal, "reward": round(reward, 2), "before": DIFFICULTY_LEVELS[before],
            "after": DIFFICULTY_LEVELS[after], "changed": before != after}


# ------------------------------------------------------------------------------------------------------------
# API side (async)
# ------------------------------------------------------------------------------------------------------------

async def current_level(db: AsyncSession, user_id) -> Dict:
    state = await db.get(UserPracticeLevel, user_id)
    idx = max(0, min((state.difficulty_index if state else 0), len(DIFFICULTY_LEVELS) - 1))
    history = json.loads(state.reward_history_json or "[]") if state else []
    level = DIFFICULTY_LEVELS[idx]
    return {"level": level, "label": LEVEL_LABELS[level], "recent_rewards": history[-10:],
            "signals": len(history)}


async def recommend(db: AsyncSession, user_id, level: str, exclude: Optional[set] = None) -> Optional[Dict]:
    """The next problem to do for ``level`` (None if all are solved)."""
    exclude = exclude or set()
    problems = (await db.execute(
        select(Problem).where(Problem.status == "published").order_by(Problem.published_at, Problem.title)
    )).scalars().all()
    solved = set((await db.execute(
        select(UserProblemSolve.problem_id).where(UserProblemSolve.user_id == user_id))).scalars())
    attempted = set((await db.execute(
        select(Submission.problem_id).where(Submission.user_id == user_id).distinct())).scalars())
    target = difficulty_index(level)
    candidates = [p for p in problems if p.id not in solved and p.id not in exclude]
    if not candidates:
        return None
    best = min(candidates, key=lambda p: (abs(difficulty_index(p.difficulty) - target),
                                          difficulty_index(p.difficulty) > target,  # prefer easier on a tie
                                          p.id not in attempted))
    return {"slug": best.slug, "title": best.title, "difficulty": best.difficulty,
            "reason": "in_progress" if best.id in attempted else (
                "at_level" if best.difficulty == level else "nearest")}
