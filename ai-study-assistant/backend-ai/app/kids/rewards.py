"""Achievements on the kids screen, on top of the badges for the number of stars (frontend ``stars.js``).

* **Combo** ("làm đúng liên tiếp"): N answers right in a row, from ``skill_attempts`` (sums, Nhẩm nhanh, Tiếng Việt,
  writing — every exercise the server checks).
* **Streak** ("chuỗi ngày học"): N days of learning in a row, in school time (``family.today()``). A day counts when
  the learner answered at least one exercise (``skill_attempts``) or solved a homework question in the chat
  (``kid_activity.correct``). Today not done yet does not break the streak: it still counts from yesterday.

Each achievement is earned once (``kid_rewards``) and then adds its bonus stars to ``users.kid_stars``. Nothing is
counted in a separate table: the numbers are recomputed from what is already recorded, so they cannot drift.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Set

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.kids import family
from app.models.models import KidActivity, KidReward, SkillAttempt, User

logger = logging.getLogger(__name__)

COMBO_WINDOW = 500      # latest answers looked at for the best run
STREAK_WINDOW_DAYS = 120


@dataclass(frozen=True)
class Achievement:
    code: str
    kind: str       # "combo" | "streak"
    goal: int
    bonus: int      # stars added once, when earned
    emoji: str
    name: str


ACHIEVEMENTS: List[Achievement] = [
    Achievement("combo_3", "combo", 3, 2, "🔥", "Ba bài liền tay"),
    Achievement("combo_5", "combo", 5, 3, "⚡", "Năm bài không sai"),
    Achievement("combo_10", "combo", 10, 5, "🌟", "Mười bài siêu đỉnh"),
    Achievement("streak_3", "streak", 3, 3, "📅", "Ba ngày chăm chỉ"),
    Achievement("streak_7", "streak", 7, 5, "🗓️", "Tuần chăm chỉ"),
    Achievement("streak_10", "streak", 10, 10, "🎒", "Mười ngày bền bỉ"),
    Achievement("streak_30", "streak", 30, 30, "🏅", "Tháng siêng năng"),
    Achievement("streak_50", "streak", 50, 50, "👑", "Nhà vô địch chăm học"),
]
BY_CODE = {a.code: a for a in ACHIEVEMENTS}


# --- Pure counting (unit-tested without a database) -------------------------------------------------------------
def streak_from_days(days: Iterable[date], today: date) -> int:
    """Days in a row ending today, or ending yesterday when today has nothing yet."""
    learnt: Set[date] = set(days)
    day = today if today in learnt else today - timedelta(days=1)
    count = 0
    while day in learnt:
        count += 1
        day -= timedelta(days=1)
    return count


def combo_runs(results: Iterable[bool]) -> tuple:
    """(best, current) runs of right answers in a row, oldest answer first."""
    best = current = 0
    for ok in results:
        current = current + 1 if ok else 0
        best = max(best, current)
    return best, current


# --- From the database ------------------------------------------------------------------------------------------
def _local_day(value: datetime) -> date:
    aware = family._aware(value) or datetime.now(timezone.utc)
    return aware.astimezone(family.local_tz()).date()


async def current_streak(session: AsyncSession, user_id: Any) -> int:
    today = family.today()
    since = today - timedelta(days=STREAK_WINDOW_DAYS)
    days: Set[date] = set((await session.execute(
        select(KidActivity.day).where(KidActivity.user_id == user_id, KidActivity.day >= since,
                                      KidActivity.correct > 0)
    )).scalars().all())
    since_at = datetime.combine(since, datetime.min.time(), tzinfo=family.local_tz()).astimezone(timezone.utc)
    stamps = (await session.execute(
        select(SkillAttempt.created_at).where(SkillAttempt.user_id == user_id, SkillAttempt.created_at >= since_at)
    )).scalars().all()
    days.update(_local_day(s) for s in stamps)
    return streak_from_days(days, today)


async def combos(session: AsyncSession, user_id: Any) -> tuple:
    latest = (await session.execute(
        select(SkillAttempt.is_correct).where(SkillAttempt.user_id == user_id)
        .order_by(SkillAttempt.created_at.desc()).limit(COMBO_WINDOW)
    )).scalars().all()
    return combo_runs(reversed(latest))


def _out(a: Achievement, earned: bool) -> Dict[str, Any]:
    return {"code": a.code, "kind": a.kind, "goal": a.goal, "bonus": a.bonus, "emoji": a.emoji, "name": a.name,
            "earned": earned}


async def earned_codes(session: AsyncSession, user_id: Any) -> Set[str]:
    return set((await session.execute(select(KidReward.code).where(KidReward.user_id == user_id))).scalars().all())


async def summary(session: AsyncSession, user: User, award: bool = True) -> Dict[str, Any]:
    """Streak, combos and achievements; with ``award``, newly reached achievements are recorded and their stars added.

    ``new`` lists the achievements earned by this call (the kids screen celebrates them once).
    """
    streak = await current_streak(session, user.id)
    best, current = await combos(session, user.id)
    reached = {"combo": best, "streak": streak}
    earned = await earned_codes(session, user.id)
    new: List[Achievement] = []
    if award:
        for a in ACHIEVEMENTS:
            if a.code in earned or reached[a.kind] < a.goal:
                continue
            try:
                async with session.begin_nested():
                    session.add(KidReward(user_id=user.id, code=a.code))
                    await session.flush()
            except IntegrityError:   # another tab earned it at the same moment
                earned.add(a.code)
                continue
            await family.add_stars(session, user.id, a.bonus)
            earned.add(a.code)
            new.append(a)
        if new:
            await session.commit()
    stars = (await session.execute(select(User.kid_stars).where(User.id == user.id))).scalar_one_or_none()
    return {
        "stars": int(stars or 0),
        "streak": streak,
        "best_combo": best,
        "current_combo": current,
        "achievements": [_out(a, a.code in earned) for a in ACHIEVEMENTS],
        "new": [_out(a, True) for a in new],
    }
