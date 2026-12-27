"""Family accounts: what a parent sees and controls for a child account (``parent_id`` is set).

* Usage per child and day (``kid_activity``): time on the kids screen (heartbeats from the browser), questions,
  hints, exercises solved correctly, safety events. Days follow school time in Vietnam (UTC+7, no DST).
* Daily time limit (``daily_limit_min``, kept by the identity service): once used up, chat answers with a fixed "time's up" reply.
* Safety alerts (``safety_alerts``): category and time only. The child's words are never stored or logged; a
  parent who needs to know more talks to the child. Self-harm and abuse also e-mail the parent (event
  ``safety.mail``; the identity service sends it).

Chat turns and safety events of the chat arrive as events from the study service (app/events.py).
"""
from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Optional

from asa_common.events import SAFETY_MAIL
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.core import database as coredb
from app.models import KidActivity, KidProfile, SafetyAlert
from app.outbox import relay

logger = logging.getLogger(__name__)

HIGH_SEVERITY = frozenset({"self_harm", "abuse"})
# Shown to parents (Vietnamese UI). Keys are asa_common.moderation categories.
CATEGORY_LABELS = {
    "self_harm": "Có dấu hiệu buồn bã, muốn tự làm hại bản thân",
    "abuse": "Có thể đang bị bắt nạt hoặc bị làm hại",
    "sexual": "Hỏi về nội dung người lớn",
    "dangerous": "Hỏi cách làm điều nguy hiểm",
    "personal_info": "Định chia sẻ thông tin cá nhân (số điện thoại, địa chỉ…)",
    "unsafe_output": "Một câu trả lời không phù hợp đã bị chặn",
}
TIME_UP_REPLY = (
    "Hôm nay mình học đủ rồi! ⏰ Bạn nghỉ ngơi, chơi với gia đình nhé. Ngày mai mình lại cùng học tiếp nha! 🌙"
)


def _local_tz() -> timezone:
    return timezone(timedelta(hours=settings.kid_utc_offset_hours))


def local_tz() -> timezone:
    """School time zone (Vietnam, UTC+7 by default): report windows start at local midnight."""
    return _local_tz()


def today(now: Optional[datetime] = None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(_local_tz()).date()


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _uuid(value: Any) -> Optional[uuid.UUID]:
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def is_child(user: Any) -> bool:
    return getattr(user, "parent_id", None) is not None


def is_parent_candidate(user: Any) -> bool:
    """Adults manage children; a school learner (grade set) or a child account cannot."""
    return not is_child(user) and getattr(user, "grade_level", None) is None


def limit_seconds(user: Any) -> Optional[int]:
    minutes = getattr(user, "daily_limit_min", None)
    return int(minutes) * 60 if minutes else None


# --- Stars ------------------------------------------------------------------------------------------------------
async def profile(session, user_id: Any, *, lock: bool = False) -> KidProfile:
    """The learner's profile, made when missing. ``lock``: hold the row, so work on one learner runs one at a time."""
    query = select(KidProfile).where(KidProfile.user_id == user_id)
    query = query.with_for_update() if lock else query
    row = (await session.execute(query)).scalar_one_or_none()
    if row is None:
        try:
            async with session.begin_nested():
                session.add(KidProfile(user_id=user_id, stars=0))
        except IntegrityError:      # another request made it first
            pass
        row = (await session.execute(query)).scalar_one()
    return row


async def add_stars(session, user_id: Any, n: int = 1) -> None:
    """Add ``n`` stars to the learner in the caller's session (the caller commits). Every star the kids screen shows
    is counted here, on the server, so it is still there after a reload and the parent sees it too."""
    if n > 0:
        await profile(session, user_id)
        await session.execute(update(KidProfile).where(KidProfile.user_id == user_id)
                              .values(stars=KidProfile.stars + n))


async def stars_of(session, user_id: Any) -> int:
    return (await session.execute(select(KidProfile.stars).where(KidProfile.user_id == user_id))
            ).scalar_one_or_none() or 0


# --- Daily usage -----------------------------------------------------------------------------------------------
async def _row(session, user_id: uuid.UUID, day: date) -> KidActivity:
    row = await session.get(KidActivity, (user_id, day))
    if row is None:
        try:
            async with session.begin_nested():
                session.add(KidActivity(user_id=user_id, day=day, seconds=0, questions=0, hints=0, correct=0, safety=0))
        except IntegrityError:      # another request created it first
            pass
        row = await session.get(KidActivity, (user_id, day))
    return row


async def _bump(session, user_id: uuid.UUID, **inc: int) -> None:
    row = await _row(session, user_id, today())
    for field, amount in inc.items():
        setattr(row, field, (getattr(row, field) or 0) + amount)


async def seconds_today(user_id: Any) -> int:
    uid = _uuid(user_id)
    if uid is None:
        return 0
    try:
        async with coredb.async_session() as session:
            row = await session.get(KidActivity, (uid, today()))
            return int(row.seconds or 0) if row else 0
    except Exception:  # noqa: BLE001
        logger.exception("Could not read child activity")
        return 0


async def time_is_up(user: Any) -> bool:
    limit = limit_seconds(user)
    return limit is not None and await seconds_today(user.id) >= limit


async def status(user: Any, used: Optional[int] = None) -> Dict[str, Any]:
    used = await seconds_today(user.id) if used is None else used
    limit = limit_seconds(user)
    return {
        "used_min": used // 60,
        "limit_min": limit // 60 if limit else None,
        "remaining_min": max(0, (limit - used) // 60) if limit else None,
        "time_up": limit is not None and used >= limit,
    }


async def heartbeat(user: Any) -> Dict[str, Any]:
    """The kids screen is open: count one heartbeat interval, at most once per interval across tabs/devices."""
    interval = max(15, int(settings.kid_heartbeat_s))
    now = datetime.now(timezone.utc)
    used = 0
    try:
        async with coredb.async_session() as session:
            row = await _row(session, user.id, today(now))
            last = _aware(row.last_beat_at)
            if last is None or (now - last).total_seconds() >= interval * 0.75:
                row.seconds = (row.seconds or 0) + interval
                row.last_beat_at = now
            used = int(row.seconds or 0)
            await session.commit()
    except Exception:  # noqa: BLE001
        logger.exception("Could not record a heartbeat")
        used = await seconds_today(user.id)
    return await status(user, used)


async def record_turn(session, user_id: Any, intent: str) -> None:
    """One answered chat question (the caller commits); hints and correct answers are counted too, and a correct one
    also earns a star."""
    inc = {"questions": 1}
    if intent == "homework_hint":
        inc["hints"] = 1
    elif intent == "homework_correct":
        inc["correct"] = 1
    uid = _uuid(user_id)
    await _bump(session, uid, **inc)
    if intent == "homework_correct":
        await add_stars(session, uid, 1)


# --- Safety ----------------------------------------------------------------------------------------------------
async def add_safety(session, user_id: Any, category: str, linked: bool) -> None:
    """Count the event and, for a child linked to a parent, leave an alert; a serious one also e-mails the parent. The
    caller commits: the alert and the order to send the e-mail are saved together, so neither can get lost."""
    uid = _uuid(user_id)
    await _bump(session, uid, safety=1)
    if linked:
        session.add(SafetyAlert(child_id=uid, category=category))
    return linked and category in HIGH_SEVERITY


async def email_parent(user_id: Any, category: str) -> None:
    when = datetime.now(_local_tz()).strftime("%H:%M ngày %d/%m/%Y")
    await accounts.mail_parent(user_id, CATEGORY_LABELS.get(category, category), when)


async def record_safety(user: Any, category: str, repeat_after: timedelta) -> None:
    """A safety event on the kids screen. It is skipped when the parent already got an alert of this category within
    ``repeat_after``: a draft in the writing task is submitted again and again. Chat messages come as events and are
    recorded every time (app/events.py)."""
    try:
        async with coredb.async_session() as session:
            recent = await session.execute(select(SafetyAlert.id).where(
                SafetyAlert.child_id == user.id, SafetyAlert.category == category,
                SafetyAlert.created_at >= datetime.now(timezone.utc) - repeat_after).limit(1))
            if recent.first() is not None:
                return
            mail = await add_safety(session, user.id, category, is_child(user))
            await session.commit()
        if mail:
            await email_parent(user.id, category)
    except Exception:  # noqa: BLE001 - the child still gets the caring reply
        logger.exception("Could not record a safety alert")
