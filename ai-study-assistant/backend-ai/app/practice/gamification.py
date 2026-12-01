"""Study motivation: streak + badges — deterministic, idempotent rules.

Rules:
* Only the FIRST AC on a problem is recorded (``user_problem_solves``, composite primary key => no duplicates
  when Celery reruns the task); resubmitting a solved problem earns nothing more.
* Submissions flagged as not self-written (``Submission.flagged``) and draft problems do not count.
* Streaks are counted by Vietnam-time day: a day counts if at least one NEW problem is solved that day.
  Skip a day => the streak goes back to 1 on the next solve. No cron is needed to close the day: the "current" streak is derived
  at read time (last active day < yesterday => the streak is broken).
* Badges for milestones (first problem, 10/25/50 problems, hard problem, self-reliance without hints, 3/7/14/30-day streaks...).

Using hints is not "penalised" here: it is factored into the RL reward (``app.practice.level``), meaning it
affects whether the system raises the difficulty for you — which is pedagogically more meaningful than a coin count.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models.models import (
    HintRequest,
    Problem,
    Submission,
    UserBadge,
    UserProblemSolve,
    UserStreak,
)
from app.practice import clock

logger = logging.getLogger(__name__)

STREAK_MILESTONES = (3, 7, 14, 30)

BADGES: Dict[str, Dict[str, str]] = {
    "first_solve": {"name": "First problem", "description": "Solve your first problem.", "icon": "spark"},
    "solve_10": {"name": "Perfect ten", "description": "Solve 10 problems.", "icon": "medal"},
    "solve_25": {"name": "Diligent", "description": "Solve 25 problems.", "icon": "medal"},
    "solve_50": {"name": "Master", "description": "Solve 50 problems.", "icon": "crown"},
    "hard_1": {"name": "Mountaineer", "description": "Solve a hard problem.", "icon": "mountain"},
    "no_hint_5": {"name": "Self-reliant", "description": "Solve 5 problems without opening any hints.", "icon": "bolt"},
    "first_try_5": {"name": "Right the first time", "description": "5 problems correct on the first submission.", "icon": "target"},
    "persistent": {"name": "Persistent", "description": "Solve a problem after at least 5 wrong submissions.", "icon": "heart"},
    "streak_3": {"name": "Warm-up", "description": "Keep a 3-day streak.", "icon": "flame"},
    "streak_7": {"name": "One week", "description": "Keep a 7-day streak.", "icon": "flame"},
    "streak_14": {"name": "Two weeks", "description": "Keep a 14-day streak.", "icon": "flame"},
    "streak_30": {"name": "One month", "description": "Keep a 30-day streak.", "icon": "flame"},
}


# ------------------------------------------------------------------------------------------------------------
# Pure rules
# ------------------------------------------------------------------------------------------------------------

def next_streak(current: int, longest: int, last: Optional[date], today: date) -> Tuple[int, int, bool]:
    """(new current, new longest, whether the streak was incremented/restarted today)."""
    if last == today:
        return current, longest, False
    if last is not None and last == today - timedelta(days=1):
        current += 1
    else:
        current = 1
    return current, max(longest, current), True


def displayed_streak(current: int, last: Optional[date], today: date) -> int:
    if last is None or last < today - timedelta(days=1):
        return 0
    return current


def earned_badges(*, solved: int, hard_solved: int, no_hint_solved: int, first_try_solved: int,
                  failed_attempts_before: int, streak: int) -> List[str]:
    codes = []
    if solved >= 1:
        codes.append("first_solve")
    for n in (10, 25, 50):
        if solved >= n:
            codes.append(f"solve_{n}")
    if hard_solved >= 1:
        codes.append("hard_1")
    if no_hint_solved >= 5:
        codes.append("no_hint_5")
    if first_try_solved >= 5:
        codes.append("first_try_5")
    if failed_attempts_before >= 5:
        codes.append("persistent")
    for n in STREAK_MILESTONES:
        if streak >= n:
            codes.append(f"streak_{n}")
    return codes


# ------------------------------------------------------------------------------------------------------------
# Worker side (sync session): award on a verdict
# ------------------------------------------------------------------------------------------------------------

def _hints_used(session: Session, user_id, problem_id) -> int:
    value = session.execute(
        select(func.max(HintRequest.level)).where(HintRequest.user_id == user_id, HintRequest.problem_id == problem_id)
    ).scalar()
    return int(value or 0)


def award_for_accepted(session: Session, submission: Submission, problem: Problem) -> Dict:
    """Called inside the worker's transaction AFTER the verdict is AC. The caller commits."""
    user_id = submission.user_id
    reward: Dict = {"first_solve": False, "streak": None, "badges": []}
    if submission.flagged:
        reward["blocked"] = "flagged"
        return reward
    if problem.status != "published":
        reward["blocked"] = "unpublished"  # the board testing a draft earns nothing
        return reward

    already = session.get(UserProblemSolve, (user_id, problem.id))
    if already is not None:
        return reward

    today = clock.local_date(submission.created_at)
    hints = _hints_used(session, user_id, problem.id)
    try:
        with session.begin_nested():
            session.add(UserProblemSolve(user_id=user_id, problem_id=problem.id, submission_id=submission.id,
                                         solved_at=submission.created_at, local_date=today, hints_used=hints))
    except IntegrityError:
        return reward  # a concurrent submission of the same user already won the race

    reward.update(first_solve=True, hints_used=hints)

    streak = session.execute(
        select(UserStreak).where(UserStreak.user_id == user_id).with_for_update()
    ).scalar_one_or_none()
    if streak is None:
        streak = UserStreak(user_id=user_id, current=0, longest=0)
        session.add(streak)
    current, longest, extended = next_streak(streak.current or 0, streak.longest or 0, streak.last_active_date, today)
    streak.current, streak.longest, streak.last_active_date = current, longest, today
    reward["streak"] = {"current": current, "longest": longest, "extended": extended}

    session.flush()
    stats = session.execute(
        select(
            func.count(),
            func.sum(case((Problem.difficulty == "hard", 1), else_=0)),
        ).select_from(UserProblemSolve).join(Problem, Problem.id == UserProblemSolve.problem_id)
        .where(UserProblemSolve.user_id == user_id)
    ).one()
    solved, hard_solved = int(stats[0] or 0), int(stats[1] or 0)
    no_hint = session.execute(
        select(func.count()).select_from(UserProblemSolve)
        .where(UserProblemSolve.user_id == user_id, UserProblemSolve.hints_used == 0)
    ).scalar() or 0
    attempts_here = session.execute(
        select(func.count()).select_from(Submission).where(
            Submission.user_id == user_id, Submission.problem_id == problem.id,
            Submission.created_at <= submission.created_at, Submission.id != submission.id,
            Submission.verdict.isnot(None), Submission.verdict != "SE")
    ).scalar() or 0
    first_try = _first_try_solves(session, user_id)

    have = set(session.execute(select(UserBadge.code).where(UserBadge.user_id == user_id)).scalars())
    for code in earned_badges(solved=solved, hard_solved=hard_solved, no_hint_solved=int(no_hint),
                              first_try_solved=first_try, failed_attempts_before=int(attempts_here),
                              streak=current):
        if code in have:
            continue
        try:
            with session.begin_nested():
                session.add(UserBadge(user_id=user_id, code=code))
            reward["badges"].append({"code": code, **BADGES[code]})
        except IntegrityError:
            pass
    return reward


def _first_try_solves(session: Session, user_id) -> int:
    """Number of problems whose first submission (not counting system errors) was AC."""
    rows = session.execute(
        select(Submission.problem_id, Submission.verdict, Submission.created_at)
        .join(UserProblemSolve, (UserProblemSolve.problem_id == Submission.problem_id)
              & (UserProblemSolve.user_id == Submission.user_id))
        .where(Submission.user_id == user_id, Submission.status == "done", Submission.verdict.isnot(None),
               Submission.verdict != "SE")
        .order_by(Submission.problem_id, Submission.created_at)
    ).all()
    seen, count = set(), 0
    for problem_id, verdict, _ in rows:
        if problem_id in seen:
            continue
        seen.add(problem_id)
        count += verdict == "AC"
    return count


# ------------------------------------------------------------------------------------------------------------
# API side (async session): read-only views
# ------------------------------------------------------------------------------------------------------------

async def get_stats(db: AsyncSession, user_id) -> Dict:
    today = clock.local_date()
    streak = (await db.execute(select(UserStreak).where(UserStreak.user_id == user_id))).scalar_one_or_none()
    current = displayed_streak(streak.current, streak.last_active_date, today) if streak else 0
    solved_rows = (await db.execute(
        select(Problem.difficulty, func.count()).select_from(UserProblemSolve)
        .join(Problem, Problem.id == UserProblemSolve.problem_id)
        .where(UserProblemSolve.user_id == user_id).group_by(Problem.difficulty)
    )).all()
    solved = {d: int(c) for d, c in solved_rows}
    badges = (await db.execute(
        select(UserBadge.code, UserBadge.awarded_at).where(UserBadge.user_id == user_id)
        .order_by(UserBadge.awarded_at)
    )).all()
    next_milestone = next((m for m in STREAK_MILESTONES if m > current), None)
    return {
        "streak": {
            "current": current,
            "longest": streak.longest if streak else 0,
            "today_done": bool(streak and streak.last_active_date == today),
            "next_milestone": next_milestone,
            "seconds_left_today": clock.seconds_until_local_midnight(),
        },
        "solved": {"total": sum(solved.values()), "easy": solved.get("easy", 0),
                   "medium": solved.get("medium", 0), "hard": solved.get("hard", 0)},
        "badges": [{"code": code, "awarded_at": at.isoformat() if at else None, **BADGES.get(code, {})}
                   for code, at in badges],
    }
