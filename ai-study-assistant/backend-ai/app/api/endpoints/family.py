"""Family accounts: a parent creates child profiles, sets a grade / PIN / daily limit and reads a report.

Sign-in on a shared family device:
1. The parent (normal login) sets the device up: ``POST /family/device`` (or ``/children/{id}/session``, which also
   switches to the child) returns a *device token* — a long-lived JWT with ``purpose = family_device``. It is not an
   access token (``user_from_token`` rejects any token with a purpose) and only lets the device list the parent's
   children and sign one in with their PIN.
2. A child picks their avatar and types a 4-digit PIN: ``POST /family/child-login``. Wrong PINs lock the profile
   for a while after ``kid_pin_max_failures`` tries.
3. Back to the parent: ``POST /family/kid/unlock`` with the PARENT's password (asked on the child's screen).

A parent's password change revokes their device tokens, like their access tokens.
"""

import re
import secrets
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from jose import JWTError, jwt
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db
from app.api.endpoints.auth import _check_series, _create_access_token, pwd_context
from app.api.security.rate_limiter import limiter
from app.config import settings
from app.kids import elo, family, flashcards, skill_report
from app.models.models import (
    ChatMessage,
    Conversation,
    Document,
    Flashcard,
    KidActivity,
    QuizAttempt,
    SafetyAlert,
    SkillAttempt,
    User,
)

router = APIRouter()

DEVICE_PURPOSE = "family_device"
_PIN_RE = re.compile(r"^\d{4}$")
LIMIT_CHOICES_HINT = "0 (no limit) or 10–240 minutes"


# --- Schemas -----------------------------------------------------------------------------------------------------
def _check_limit(value: Optional[int]) -> Optional[int]:
    if value is None or value == 0:
        return value
    if not 10 <= value <= 240:
        raise ValueError(f"daily_limit_min must be {LIMIT_CHOICES_HINT}")
    return value


def _clean_name(v: str) -> str:
    v = " ".join(v.split())
    if not v:
        raise ValueError("name is required")
    return v


class ChildCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    grade_level: int = Field(ge=1, le=12)
    textbook_series: Optional[str] = Field(default=None, max_length=32)
    avatar: str = Field(default=family.AVATARS[0], max_length=16)
    pin: str
    daily_limit_min: Optional[int] = None

    @field_validator("daily_limit_min")
    @classmethod
    def _limit(cls, v: Optional[int]) -> Optional[int]:
        return _check_limit(v)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _clean_name(v)

    @field_validator("avatar")
    @classmethod
    def _avatar(cls, v: str) -> str:
        if v not in family.AVATARS:
            raise ValueError("unknown avatar")
        return v

    @field_validator("pin")
    @classmethod
    def _pin(cls, v: str) -> str:
        if not _PIN_RE.match(v or ""):
            raise ValueError("PIN must be exactly 4 digits")
        return v


class ChildUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    grade_level: Optional[int] = Field(default=None, ge=1, le=12)
    textbook_series: Optional[str] = Field(default=None, max_length=32)
    avatar: Optional[str] = Field(default=None, max_length=16)
    pin: Optional[str] = None
    daily_limit_min: Optional[int] = None

    @field_validator("daily_limit_min")
    @classmethod
    def _limit(cls, v: Optional[int]) -> Optional[int]:
        return _check_limit(v)

    @field_validator("name")
    @classmethod
    def _name(cls, v: Optional[str]) -> Optional[str]:
        return None if v is None else _clean_name(v)

    @field_validator("avatar")
    @classmethod
    def _avatar(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in family.AVATARS:
            raise ValueError("unknown avatar")
        return v

    @field_validator("pin")
    @classmethod
    def _pin(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not _PIN_RE.match(v):
            raise ValueError("PIN must be exactly 4 digits")
        return v


class TodayOut(BaseModel):
    minutes: int = 0
    questions: int = 0
    hints: int = 0
    correct: int = 0


class ChildOut(BaseModel):
    id: str
    name: str
    avatar: Optional[str]
    grade_level: Optional[int]
    textbook_series: Optional[str]
    daily_limit_min: Optional[int]
    stars: int
    today: TodayOut
    unread_alerts: int


class DayOut(BaseModel):
    day: str
    minutes: int
    questions: int
    hints: int
    correct: int
    safety: int


class QuestionOut(BaseModel):
    text: str
    at: Optional[datetime]


class AlertOut(BaseModel):
    id: str
    category: str
    label: str
    serious: bool
    seen: bool
    at: Optional[datetime]


class MistakeOut(BaseModel):
    code: str
    label: str
    count: int
    tip: Optional[str] = None


class MasteryOut(BaseModel):
    percent: int                      # predicted share of the topic's questions the child gets right now
    answers: int                      # answers it was estimated from (all time, not only this week)
    level: str                        # weak | learning | strong


class SkillOut(BaseModel):
    skill: str
    label: str
    answered: int
    correct: int
    accuracy: int
    status: str                       # weak | learning | strong
    trend: str                        # up | down | steady | new
    previous_accuracy: Optional[int] = None
    top_mistake: Optional[MistakeOut] = None
    mastery: Optional[MasteryOut] = None   # Elo (app/kids/elo.py): question-bank topics with enough answers only


class CardsOut(BaseModel):
    total: int
    mastered: int
    due_today: int
    reviewed: int                     # card reviews in the report window


class SkillsReportOut(BaseModel):
    answered: int
    correct: int
    highlights: List[str]
    skills: List[SkillOut]
    cards: CardsOut


class ReportOut(BaseModel):
    child: ChildOut
    days: List[DayOut]
    recent_questions: List[QuestionOut]
    alerts: List[AlertOut]
    skills: SkillsReportOut


class DeviceToken(BaseModel):
    device_token: str = Field(min_length=10, max_length=2048)


class ChildLogin(DeviceToken):
    child_id: str = Field(max_length=64)
    pin: str = Field(max_length=8)


class ParentUnlock(BaseModel):
    password: str = Field(min_length=1, max_length=256)


# --- Helpers -----------------------------------------------------------------------------------------------------
async def require_parent(current_user: User = Depends(get_current_user)) -> User:
    if not family.is_parent_candidate(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only a parent (adult) account can manage children.")
    return current_user


async def require_child(current_user: User = Depends(get_current_user)) -> User:
    if not family.is_child(current_user):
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
    changed = family._aware(parent.password_changed_at)
    issued = payload.get("iat")
    if changed is not None and (not isinstance(issued, (int, float)) or issued < changed.timestamp()):
        raise invalid
    return parent


async def _child_out(db: AsyncSession, child: User) -> ChildOut:
    row = await db.get(KidActivity, (child.id, family.today()))
    unread = (await db.execute(
        select(func.count()).select_from(SafetyAlert)
        .where(SafetyAlert.child_id == child.id, SafetyAlert.seen.is_(False))
    )).scalar_one()
    return ChildOut(
        id=str(child.id), name=child.full_name or child.username, avatar=child.avatar,
        grade_level=child.grade_level, textbook_series=child.textbook_series,
        daily_limit_min=child.daily_limit_min, stars=child.kid_stars or 0,
        today=TodayOut(
            minutes=(row.seconds or 0) // 60, questions=row.questions or 0,
            hints=row.hints or 0, correct=row.correct or 0,
        ) if row else TodayOut(),
        unread_alerts=int(unread or 0),
    )


async def _get_child(db: AsyncSession, parent: User, child_id: str) -> User:
    child = await family.owned_child(db, parent, child_id)
    if child is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Child not found.")
    return child


# --- Parent: manage children ---------------------------------------------------------------------------------------
@router.get("/children", response_model=List[ChildOut])
async def list_children(db: AsyncSession = Depends(get_db), parent: User = Depends(require_parent)):
    return [await _child_out(db, c) for c in await family.children_of(db, parent)]


@router.post("/children", response_model=ChildOut, status_code=status.HTTP_201_CREATED)
@limiter.limit("20/minute")
async def create_child(request: Request, payload: ChildCreate, db: AsyncSession = Depends(get_db),
                       parent: User = Depends(require_parent)):
    if len(await family.children_of(db, parent)) >= settings.family_max_children:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"A family can have at most {settings.family_max_children} children.")
    series = _check_series(payload.textbook_series)
    child_id = uuid.uuid4()
    # No usable e-mail or password: ".invalid" is a reserved domain (nothing is ever sent there) and the password
    # is a random secret nobody knows. The child signs in with the PIN on a family device.
    unusable_password, pin_hash = await run_in_threadpool(
        lambda: (pwd_context.hash(secrets.token_urlsafe(32)), pwd_context.hash(payload.pin))
    )
    child = User(
        id=child_id, username=f"kid_{child_id.hex[:12]}", full_name=payload.name,
        email=f"{child_id.hex}@child.invalid", hashed_password=unusable_password, role="Student",
        grade_level=payload.grade_level, textbook_series=series, parent_id=parent.id, pin_hash=pin_hash,
        pin_failed=0, avatar=payload.avatar, daily_limit_min=payload.daily_limit_min or None, kid_stars=0,
    )
    db.add(child)
    await db.commit()
    await db.refresh(child)
    return await _child_out(db, child)


@router.patch("/children/{child_id}", response_model=ChildOut)
async def update_child(child_id: str, payload: ChildUpdate, db: AsyncSession = Depends(get_db),
                       parent: User = Depends(require_parent)):
    child = await _get_child(db, parent, child_id)
    sent = payload.model_fields_set
    if "name" in sent and payload.name:
        child.full_name = payload.name
    if "grade_level" in sent and payload.grade_level is not None:
        child.grade_level = payload.grade_level
    if "textbook_series" in sent:
        child.textbook_series = _check_series(payload.textbook_series)
    if "avatar" in sent and payload.avatar:
        child.avatar = payload.avatar
    if "daily_limit_min" in sent:
        child.daily_limit_min = payload.daily_limit_min or None
    if "pin" in sent and payload.pin:
        child.pin_hash = await run_in_threadpool(pwd_context.hash, payload.pin)
        child.pin_failed = 0
        child.pin_locked_until = None
    await db.commit()
    await db.refresh(child)
    return await _child_out(db, child)


@router.delete("/children/{child_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_child(child_id: str, db: AsyncSession = Depends(get_db), parent: User = Depends(require_parent)):
    child = await _get_child(db, parent, child_id)
    has_docs = (await db.execute(
        select(func.count()).select_from(Document).where(Document.owner_id == child.id)
    )).scalar_one()
    if has_docs:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This child has uploaded documents. Delete them first.")
    # Rows whose foreign key has no ON DELETE CASCADE; the rest (conversations, activity, alerts…) cascade.
    await db.execute(delete(QuizAttempt).where(QuizAttempt.user_id == child.id))
    await db.delete(child)
    await db.commit()


async def _skills_report(db: AsyncSession, child_id: uuid.UUID, start: date, days: int) -> SkillsReportOut:
    """Arithmetic skills over the report window vs the window before it, plus review cards (app/kids/skill_report.py)."""
    start_at = datetime.combine(start, time.min, tzinfo=family.local_tz()).astimezone(timezone.utc)
    prev_start_at = start_at - timedelta(days=days)
    in_window = SkillAttempt.created_at >= start_at
    rows = (await db.execute(
        select(SkillAttempt.skill, SkillAttempt.is_correct, SkillAttempt.error_code, in_window, func.count())
        .where(SkillAttempt.user_id == child_id, SkillAttempt.created_at >= prev_start_at)
        .group_by(SkillAttempt.skill, SkillAttempt.is_correct, SkillAttempt.error_code, in_window)
    )).all()
    report = skill_report.build((skill, bool(ok), code, bool(cur), n) for skill, ok, code, cur, n in rows)
    mastered_by = await elo.mastery(db, child_id, [s.skill for s in report.skills])

    total, mastered, due_today = (await db.execute(
        select(func.count(Flashcard.id), func.count(Flashcard.id).filter(Flashcard.box >= flashcards.TOP_BOX),
               func.count(Flashcard.id).filter(Flashcard.due_on <= family.today()))
        .where(Flashcard.user_id == child_id)
    )).one()
    reviewed = (await db.execute(
        select(func.count(SkillAttempt.id))
        .where(SkillAttempt.user_id == child_id, SkillAttempt.source == "card", in_window)
    )).scalar_one()
    return SkillsReportOut(
        answered=report.answered, correct=report.correct, highlights=report.highlights,
        skills=[SkillOut(
            skill=s.skill, label=s.label, answered=s.answered, correct=s.correct, accuracy=s.accuracy,
            status=s.status, trend=s.trend, previous_accuracy=s.previous_accuracy,
            top_mistake=MistakeOut(**s.top_mistake) if s.top_mistake else None,
            mastery=MasteryOut(**vars(mastered_by[s.skill])) if s.skill in mastered_by else None,
        ) for s in report.skills],
        cards=CardsOut(total=total, mastered=mastered, due_today=due_today, reviewed=reviewed),
    )


@router.get("/children/{child_id}/report", response_model=ReportOut)
async def child_report(child_id: str, days: int = 7, db: AsyncSession = Depends(get_db),
                       parent: User = Depends(require_parent)):
    child = await _get_child(db, parent, child_id)
    days = max(1, min(days, 31))
    end = family.today()
    start = end - timedelta(days=days - 1)
    rows = {
        r.day: r for r in (await db.execute(
            select(KidActivity).where(KidActivity.user_id == child.id, KidActivity.day >= start)
        )).scalars()
    }
    day_list = []
    for i in range(days):
        d = start + timedelta(days=i)
        r = rows.get(d)
        day_list.append(DayOut(
            day=d.isoformat(), minutes=(r.seconds or 0) // 60 if r else 0, questions=r.questions if r else 0,
            hints=r.hints if r else 0, correct=r.correct if r else 0, safety=r.safety if r else 0,
        ))
    questions = (await db.execute(
        select(ChatMessage.content, ChatMessage.created_at)
        .join(Conversation, Conversation.id == ChatMessage.conversation_id)
        .where(Conversation.owner_id == child.id, ChatMessage.role == "user")
        .order_by(ChatMessage.created_at.desc()).limit(30)
    )).all()
    alerts = (await db.execute(
        select(SafetyAlert).where(SafetyAlert.child_id == child.id)
        .order_by(SafetyAlert.created_at.desc()).limit(50)
    )).scalars()
    return ReportOut(
        child=await _child_out(db, child), days=day_list, skills=await _skills_report(db, child.id, start, days),
        recent_questions=[QuestionOut(text=t, at=at) for t, at in questions],
        alerts=[AlertOut(
            id=str(a.id), category=a.category, label=family.CATEGORY_LABELS.get(a.category, a.category),
            serious=a.category in family.HIGH_SEVERITY, seen=bool(a.seen), at=a.created_at,
        ) for a in alerts],
    )


@router.post("/children/{child_id}/alerts/seen", status_code=status.HTTP_204_NO_CONTENT)
async def mark_alerts_seen(child_id: str, db: AsyncSession = Depends(get_db), parent: User = Depends(require_parent)):
    child = await _get_child(db, parent, child_id)
    for alert in (await db.execute(
        select(SafetyAlert).where(SafetyAlert.child_id == child.id, SafetyAlert.seen.is_(False))
    )).scalars():
        alert.seen = True
    await db.commit()


# --- Family device + child sign-in ---------------------------------------------------------------------------------
@router.post("/device")
async def setup_device(parent: User = Depends(require_parent)):
    return {"device_token": _device_token(parent)}


@router.post("/children/{child_id}/session")
async def start_child_session(child_id: str, db: AsyncSession = Depends(get_db),
                              parent: User = Depends(require_parent)):
    """The parent hands the device to a child: a child access token, and the device is set up for PIN sign-in."""
    child = await _get_child(db, parent, child_id)
    return {"access_token": _create_access_token(str(child.id)), "token_type": "bearer",
            "device_token": _device_token(parent)}


@router.post("/device/profiles")
@limiter.limit("30/minute")
async def device_profiles(request: Request, payload: DeviceToken, db: AsyncSession = Depends(get_db)):
    parent = await _parent_from_device(payload.device_token, db)
    children = await family.children_of(db, parent)
    return {
        "parent_name": parent.full_name or parent.username,
        "children": [{"id": str(c.id), "name": c.full_name or c.username, "avatar": c.avatar} for c in children],
    }


@router.post("/child-login")
@limiter.limit("10/minute")
async def child_login(request: Request, payload: ChildLogin, db: AsyncSession = Depends(get_db)):
    parent = await _parent_from_device(payload.device_token, db)
    child = await family.owned_child(db, parent, payload.child_id)
    if child is None or not child.pin_hash:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Child not found.")
    await check_pin(db, child, payload.pin)
    return {"access_token": _create_access_token(str(child.id)), "token_type": "bearer"}


async def check_pin(db: AsyncSession, child: User, pin: str) -> None:
    """Check a child's PIN; too many wrong PINs in a row lock the profile for a while (423). Shared with the
    class sign-in of school pupils (app/api/endpoints/school.py)."""
    now = datetime.now(timezone.utc)
    locked = family._aware(child.pin_locked_until)
    if locked is not None and locked > now:
        minutes = max(1, int((locked - now).total_seconds() // 60) + 1)
        raise HTTPException(status_code=status.HTTP_423_LOCKED,
                            detail=f"Nhập sai nhiều lần quá. Bé đợi {minutes} phút rồi thử lại, hoặc nhờ bố mẹ nhé.")
    ok = bool(_PIN_RE.match(pin or "")) and await run_in_threadpool(pwd_context.verify, pin, child.pin_hash)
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


# --- Child: time on screen, back to the parent ---------------------------------------------------------------------
@router.get("/kid/status")
async def kid_status(child: User = Depends(require_child)):
    return {**await family.status(child), "stars": child.kid_stars or 0}


@router.post("/kid/heartbeat")
@limiter.limit("10/minute")
async def kid_heartbeat(request: Request, child: User = Depends(require_child)):
    return await family.heartbeat(child)


@router.post("/kid/unlock")
@limiter.limit("5/minute")
async def parent_unlock(request: Request, payload: ParentUnlock, db: AsyncSession = Depends(get_db),
                        child: User = Depends(require_child)):
    """Asked on the child's screen: the parent types THEIR password to get back to the parent account."""
    parent = await db.get(User, child.parent_id)
    if parent is None or not await run_in_threadpool(pwd_context.verify, payload.password, parent.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Mật khẩu của bố mẹ chưa đúng.")
    return {"access_token": _create_access_token(str(parent.id)), "token_type": "bearer"}
