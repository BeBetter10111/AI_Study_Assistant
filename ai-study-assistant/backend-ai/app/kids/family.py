"""Family accounts: what a parent sees and controls for a child account (``users.parent_id`` is set).

* Usage per child and day (``kid_activity``): time on the kids screen (heartbeats from the browser), questions,
  hints, exercises solved correctly, safety events. Days follow school time in Vietnam (UTC+7, no DST).
* Daily time limit (``users.daily_limit_min``): once used up, chat answers with a fixed "time's up" reply.
* Safety alerts (``safety_alerts``): category and time only. The child's words are never stored or logged; a
  parent who needs to know more talks to the child. Self-harm and abuse also e-mail the parent when SMTP is set.

Like the conversation store, every write uses its own short-lived session (the chat stream outlives the
request's session) and never breaks the chat: errors are logged and swallowed.
"""
from __future__ import annotations

import logging
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.core import database as coredb
from app.models.models import KidActivity, SafetyAlert, User

logger = logging.getLogger(__name__)

AVATARS = ("🐱", "🐶", "🐰", "🦊", "🐼", "🐯", "🦁", "🐸", "🐵", "🐧", "🦄", "🐢")
HIGH_SEVERITY = frozenset({"self_harm", "abuse"})
# Shown to parents (Vietnamese UI). Keys are app.kids.moderation categories.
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


# --- Daily usage -----------------------------------------------------------------------------------------------
async def _row(session, user_id: uuid.UUID, day: date) -> KidActivity:
    row = await session.get(KidActivity, (user_id, day))
    if row is None:
        row = KidActivity(user_id=user_id, day=day, seconds=0, questions=0, hints=0, correct=0, safety=0)
        session.add(row)
        try:
            await session.flush()
        except IntegrityError:  # another request created it first
            await session.rollback()
            row = await session.get(KidActivity, (user_id, day))
    return row


async def _bump(user_id: Any, **inc: int) -> None:
    uid = _uuid(user_id)
    if uid is None:
        return
    try:
        async with coredb.async_session() as session:
            row = await _row(session, uid, today())
            for field, amount in inc.items():
                setattr(row, field, (getattr(row, field) or 0) + amount)
            await session.commit()
    except Exception:  # noqa: BLE001 - tracking must never break the chat
        logger.exception("Could not record child activity")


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


async def add_stars(session, user_id: Any, n: int = 1) -> None:
    """Add ``n`` stars to the learner in the caller's session (the caller commits). Every star the kids screen shows
    is counted here, on the server, so it is still there after a reload and the parent sees it too."""
    if n > 0:
        await session.execute(
            update(User).where(User.id == user_id).values(kid_stars=func.coalesce(User.kid_stars, 0) + n)
        )


async def record_turn(user_id: Any, intent: str) -> None:
    """One answered question; hints and correct answers are counted too (a correct one also earns a star)."""
    inc = {"questions": 1}
    if intent == "homework_hint":
        inc["hints"] = 1
    elif intent == "homework_correct":
        inc["correct"] = 1
    await _bump(user_id, **inc)
    if intent == "homework_correct":
        uid = _uuid(user_id)
        try:
            async with coredb.async_session() as session:
                await add_stars(session, uid, 1)
                await session.commit()
        except Exception:  # noqa: BLE001
            logger.exception("Could not add a star")


async def _alerted_since(user_id: Any, category: str, since: datetime) -> bool:
    try:
        async with coredb.async_session() as session:
            return (await session.execute(
                select(SafetyAlert.id).where(
                    SafetyAlert.child_id == _uuid(user_id), SafetyAlert.category == category,
                    SafetyAlert.created_at >= since,
                ).limit(1)
            )).first() is not None
    except Exception:  # noqa: BLE001 - when in doubt, alert again
        logger.exception("Could not look up recent safety alerts")
        return False


async def record_safety(user_id: Any, category: str, repeat_after: Optional[timedelta] = None) -> None:
    """Count the event and, for a child account, leave an alert for the parent (+ e-mail for the serious ones).

    ``repeat_after``: skip it when the parent already got an alert of this category within that time. For texts the
    child submits again and again (a draft in the writing task); chat messages are recorded every time."""
    if repeat_after and await _alerted_since(user_id, category, datetime.now(timezone.utc) - repeat_after):
        return
    await _bump(user_id, safety=1)
    uid = _uuid(user_id)
    try:
        async with coredb.async_session() as session:
            child = await session.get(User, uid)
            if child is None or child.parent_id is None:
                return
            session.add(SafetyAlert(child_id=uid, category=category))
            await session.commit()
            if category in HIGH_SEVERITY:
                parent = await session.get(User, child.parent_id)
                if parent is not None and parent.email:
                    _email_parent(parent.email, child.full_name or child.username, category)
    except Exception:  # noqa: BLE001
        logger.exception("Could not record a safety alert")


def _email_parent(to_email: str, child_name: str, category: str) -> None:
    from app.core.email import send_safety_alert_email  # local import: keeps this module light for tests

    when = datetime.now(_local_tz()).strftime("%H:%M ngày %d/%m/%Y")
    threading.Thread(
        target=send_safety_alert_email,
        args=(to_email, child_name, CATEGORY_LABELS.get(category, category), when),
        daemon=True,
    ).start()


async def family_member_ids(session, user: Any) -> list:
    """Ids of everyone whose personal documents ``user`` may read: the family root (the parent, or the user
    themselves) plus all of the root's children. An account with no family gets just ``[user.id]``.

    Documents are shared inside a family only — never between unrelated accounts.
    """
    root_id = getattr(user, "parent_id", None) or user.id
    result = await session.execute(select(User.id).where(User.parent_id == root_id))
    members = [root_id, *result.scalars()]
    if user.id not in members:  # defensive
        members.append(user.id)
    return members


async def search_owner_ids(user: Any) -> list:
    """``family_member_ids`` as strings for the vector search, with its own short-lived session (the chat stream
    outlives the request's session). Falls back to the user alone if the lookup fails."""
    try:
        async with coredb.async_session() as session:
            return [str(i) for i in await family_member_ids(session, user)]
    except Exception:  # noqa: BLE001 - never break chat; worst case only the user's own documents are searched
        logger.exception("Could not look up family members")
        return [str(user.id)]


async def owned_child(session, parent: Any, child_id: Any) -> Optional[User]:
    uid = _uuid(child_id)
    if uid is None:
        return None
    child = await session.get(User, uid)
    return child if child is not None and child.parent_id == parent.id else None


async def children_of(session, parent: Any):
    result = await session.execute(
        select(User).where(User.parent_id == parent.id).order_by(User.created_at, User.username)
    )
    return list(result.scalars())
