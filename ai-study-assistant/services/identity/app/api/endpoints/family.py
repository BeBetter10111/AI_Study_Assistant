"""Family sign-in on a shared device:

1. The parent (normal login) sets the device up: ``POST /family/device`` (or ``/children/{id}/session``, which also
   switches to the child) returns a *device token* — a long-lived JWT with ``purpose = family_device``. It is not an
   access token (``user_from_token`` rejects any token with a purpose) and only lets the device list the parent's
   children and sign one in with their PIN.
2. A child picks their avatar and types a 4-digit PIN: ``POST /family/child-login``. Wrong PINs lock the profile
   for a while after ``kid_pin_max_failures`` tries.
3. Back to the parent: ``POST /family/kid/unlock`` with the PARENT's password (asked on the child's screen).

A parent's password change revokes their device tokens, like their access tokens. The other ``/family`` routes (linked
children, report, daily limit) belong to the learning service.
"""
import uuid
from datetime import datetime, timedelta, timezone

from asa_common.rate_limiter import limiter
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from jose import JWTError, jwt
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app import family
from app.api.dependencies import get_current_user, get_db
from app.api.endpoints.auth import _create_access_token
from app.config import settings
from app.core.passwords import pwd_context
from app.models import User

router = APIRouter()

DEVICE_PURPOSE = "family_device"


class DeviceToken(BaseModel):
    device_token: str = Field(min_length=10, max_length=2048)


class ChildLogin(DeviceToken):
    child_id: str = Field(max_length=64)
    pin: str = Field(max_length=8)


class ParentUnlock(BaseModel):
    password: str = Field(min_length=1, max_length=256)


async def require_parent(current_user: User = Depends(get_current_user)) -> User:
    if not family.is_parent_candidate(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only a parent (adult) account can manage children.")
    return current_user


async def require_child(current_user: User = Depends(get_current_user)) -> User:
    if current_user.parent_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Child accounts only.")
    return current_user


def _device_token(parent: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(parent.id), "purpose": DEVICE_PURPOSE, "iat": int(now.timestamp()),
        "exp": now + timedelta(days=settings.family_device_days),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


async def _parent_from_device(token: str, db: AsyncSession) -> User:
    invalid = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="This device is no longer set up. Please ask a parent to log in.")
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        parent_id = uuid.UUID(str(payload.get("sub")))
    except (JWTError, ValueError, TypeError) as exc:
        raise invalid from exc
    if payload.get("purpose") != DEVICE_PURPOSE:
        raise invalid
    parent = await db.get(User, parent_id)
    if parent is None or not family.is_parent_candidate(parent):
        raise invalid
    changed = family.aware(parent.password_changed_at)
    issued = payload.get("iat")
    if changed is not None and (not isinstance(issued, (int, float)) or issued < changed.timestamp()):
        raise invalid
    return parent


@router.post("/device")
async def setup_device(parent: User = Depends(require_parent)):
    return {"device_token": _device_token(parent)}


@router.post("/children/{child_id}/session")
async def start_child_session(child_id: str, db: AsyncSession = Depends(get_db),
                              parent: User = Depends(require_parent)):
    """The parent hands the device to a child: a child access token, and the device is set up for PIN sign-in."""
    child = await family.owned_child(db, parent.id, child_id)
    return {"access_token": _create_access_token(str(child.id)), "token_type": "bearer",
            "device_token": _device_token(parent)}


@router.post("/device/profiles")
@limiter.limit("30/minute")
async def device_profiles(request: Request, payload: DeviceToken, db: AsyncSession = Depends(get_db)):
    parent = await _parent_from_device(payload.device_token, db)
    children = await family.children_of(db, parent.id)
    return {
        "parent_name": parent.full_name or parent.username,
        "children": [{"id": str(c.id), "name": c.full_name or c.username, "avatar": c.avatar} for c in children],
    }


@router.post("/child-login")
@limiter.limit("10/minute")
async def child_login(request: Request, payload: ChildLogin, db: AsyncSession = Depends(get_db)):
    parent = await _parent_from_device(payload.device_token, db)
    child = await family.owned_child(db, parent.id, payload.child_id)
    if not child.pin_hash:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Child not found.")
    await family.check_pin(db, child, payload.pin)
    return {"access_token": _create_access_token(str(child.id)), "token_type": "bearer"}


@router.post("/kid/unlock")
@limiter.limit("5/minute")
async def parent_unlock(request: Request, payload: ParentUnlock, db: AsyncSession = Depends(get_db),
                        child: User = Depends(require_child)):
    """Asked on the child's screen: the parent types THEIR password to get back to the parent account."""
    parent = await db.get(User, child.parent_id)
    if parent is None or not await run_in_threadpool(pwd_context.verify, payload.password, parent.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Mật khẩu của bố mẹ chưa đúng.")
    return {"access_token": _create_access_token(str(parent.id)), "token_type": "bearer"}
