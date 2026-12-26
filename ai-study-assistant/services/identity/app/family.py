"""Family rules on accounts. A child account has ``users.parent_id`` set; what the child does is the learning
service's data."""
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, List, Optional

from fastapi import HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.passwords import pwd_context
from app.models import User

AVATARS = ("🐱", "🐶", "🐰", "🦊", "🐼", "🐯", "🦁", "🐸", "🐵", "🐧", "🦄", "🐢")
PIN_RE = re.compile(r"^\d{4}$")


def clean_name(v: str) -> str:
    v = " ".join(v.split())
    if not v:
        raise ValueError("name is required")
    return v


def aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def is_parent_candidate(user: User) -> bool:
    """Adults manage children; a school learner (grade set) or a child account cannot."""
    return user.parent_id is None and user.grade_level is None


async def member_ids(db: AsyncSession, user: User) -> List[uuid.UUID]:
    """Everyone whose personal documents ``user`` may read: the family root (the parent, or the user themselves) plus
    all of the root's children. Documents are shared inside a family only, never between unrelated accounts."""
    root_id = user.parent_id or user.id
    members = [root_id, *(await db.execute(select(User.id).where(User.parent_id == root_id))).scalars()]
    return members if user.id in members else [*members, user.id]


async def owned_child(db: AsyncSession, parent_id: uuid.UUID, child_id: Any) -> User:
    """The parent's child, or 404."""
    try:
        child = await db.get(User, uuid.UUID(str(child_id)))
    except ValueError:
        child = None
    if child is None or child.parent_id != parent_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Child not found.")
    return child


async def children_of(db: AsyncSession, parent_id: uuid.UUID) -> List[User]:
    return list((await db.execute(
        select(User).where(User.parent_id == parent_id).order_by(User.created_at, User.username)
    )).scalars())


async def check_pin(db: AsyncSession, child: User, pin: str) -> None:
    """Check a child's PIN; too many wrong PINs in a row lock the profile for a while (423). Shared with the
    class sign-in of school pupils (app/api/endpoints/school.py)."""
    now = datetime.now(timezone.utc)
    locked = aware(child.pin_locked_until)
    if locked is not None and locked > now:
        minutes = max(1, int((locked - now).total_seconds() // 60) + 1)
        raise HTTPException(status_code=status.HTTP_423_LOCKED,
                            detail=f"Nhập sai nhiều lần quá. Bé đợi {minutes} phút rồi thử lại, hoặc nhờ bố mẹ nhé.")
    ok = bool(PIN_RE.match(pin or "")) and await run_in_threadpool(pwd_context.verify, pin, child.pin_hash)
    if not ok:
        child.pin_failed = (child.pin_failed or 0) + 1
        left = settings.kid_pin_max_failures - child.pin_failed
        if left <= 0:
            child.pin_failed = 0
            child.pin_locked_until = now + timedelta(minutes=settings.kid_pin_lock_minutes)
        await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Mã PIN chưa đúng rồi. Bé thử lại nhé!" if left > 0 else
                            f"Nhập sai nhiều lần quá. Bé đợi {settings.kid_pin_lock_minutes} phút rồi thử lại nhé.")
    child.pin_failed = 0
    child.pin_locked_until = None
    await db.commit()
