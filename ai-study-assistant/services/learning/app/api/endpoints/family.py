"""Family: a parent links the pupil account the school admin made for their child, sets a daily limit and reads a
report. Linking needs the child's class sign-in (class code + PIN). The accounts, and signing a child in on a family
device, belong to the identity service.
"""

import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import List, Optional

from asa_common.internal import study
from asa_common.principal import Principal
from asa_common.rate_limiter import limiter
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import accounts
from app.api.dependencies import get_current_user, get_db
from app.kids import elo, family, flashcards, rewards, skill_report
from app.models import (
    Flashcard,
    KidActivity,
    SafetyAlert,
    SkillAttempt,
)

router = APIRouter()

LIMIT_CHOICES_HINT = "0 (no limit) or 10–240 minutes"


# --- Schemas -----------------------------------------------------------------------------------------------------
def _check_limit(value: Optional[int]) -> Optional[int]:
    if value is None or value == 0:
        return value
    if not 10 <= value <= 240:
        raise ValueError(f"daily_limit_min must be {LIMIT_CHOICES_HINT}")
    return value


class ChildLink(BaseModel):
    """The child's own class sign-in: class code, the pupil picked from the class list, and their 4-digit PIN."""
    class_code: str = Field(min_length=4, max_length=12)
    student_id: str = Field(max_length=64)
    pin: str = Field(max_length=8)


class ChildUpdate(BaseModel):
    # Name, avatar, class and PIN belong to the school admin; a parent only sets the daily limit.
    daily_limit_min: Optional[int] = None

    @field_validator("daily_limit_min")
    @classmethod
    def _limit(cls, v: Optional[int]) -> Optional[int]:
        return _check_limit(v)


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
    streak: int = 0                                   # days of learning in a row (app/kids/rewards.py)
    best_combo: int = 0                               # most answers right in a row
    badges: List[str] = Field(default_factory=list)   # achievements earned, "emoji name"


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


# --- Helpers -----------------------------------------------------------------------------------------------------
async def require_parent(current_user: Principal = Depends(get_current_user)) -> Principal:
    if not family.is_parent_candidate(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only a parent (adult) account can manage children.")
    return current_user


async def require_child(current_user: Principal = Depends(get_current_user)) -> Principal:
    if not family.is_child(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Child accounts only.")
    return current_user


async def _child_out(db: AsyncSession, child: Principal) -> ChildOut:
    row = await db.get(KidActivity, (child.id, family.today()))
    unread = (await db.execute(
        select(func.count()).select_from(SafetyAlert)
        .where(SafetyAlert.child_id == child.id, SafetyAlert.seen.is_(False))
    )).scalar_one()
    progress = await rewards.summary(db, child, award=False)   # the child's own screen awards them
    return ChildOut(
        id=str(child.id), name=accounts.display_name(child), avatar=child.avatar,
        grade_level=child.grade_level, textbook_series=child.textbook_series,
        daily_limit_min=child.daily_limit_min, stars=progress["stars"],
        today=TodayOut(
            minutes=(row.seconds or 0) // 60, questions=row.questions or 0,
            hints=row.hints or 0, correct=row.correct or 0,
        ) if row else TodayOut(),
        unread_alerts=int(unread or 0),
        streak=progress["streak"], best_combo=progress["best_combo"],
        badges=[f"{a['emoji']} {a['name']}" for a in progress["achievements"] if a["earned"]],
    )


# --- Parent: manage children ---------------------------------------------------------------------------------------
@router.get("/children", response_model=List[ChildOut])
async def list_children(db: AsyncSession = Depends(get_db), parent: Principal = Depends(require_parent)):
    return [await _child_out(db, c) for c in await accounts.children_of(parent)]


@router.post("/children/link", response_model=ChildOut)
@limiter.limit("10/minute")
async def link_child(request: Request, payload: ChildLink, db: AsyncSession = Depends(get_db),
                     parent: Principal = Depends(require_parent)):
    """Link a pupil account the school admin made: the parent proves it is their child with the child's own class
    sign-in (class code + PIN). The account stays the school's; the parent gets its report, alerts and daily limit."""
    return await _child_out(db, await accounts.link_child(parent, payload.class_code, payload.student_id, payload.pin))


@router.patch("/children/{child_id}", response_model=ChildOut)
async def update_child(child_id: str, payload: ChildUpdate, db: AsyncSession = Depends(get_db),
                       parent: Principal = Depends(require_parent)):
    child = await accounts.child_of(parent, child_id)
    if "daily_limit_min" in payload.model_fields_set:
        child = await accounts.set_daily_limit(parent, child, payload.daily_limit_min or None)
    return await _child_out(db, child)


@router.delete("/children/{child_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_child(child_id: str, parent: Principal = Depends(require_parent)):
    """Unlink only: the pupil account, its work and its class stay; the parent's daily limit goes."""
    child = await accounts.child_of(parent, child_id)
    await accounts.unlink_child(parent, child)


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
                       parent: Principal = Depends(require_parent)):
    child = await accounts.child_of(parent, child_id)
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
    questions = (await study.get("/internal/v1/recent-questions", params={"user_id": str(child.id)}))["questions"]
    alerts = (await db.execute(
        select(SafetyAlert).where(SafetyAlert.child_id == child.id)
        .order_by(SafetyAlert.created_at.desc()).limit(50)
    )).scalars()
    return ReportOut(
        child=await _child_out(db, child), days=day_list, skills=await _skills_report(db, child.id, start, days),
        recent_questions=[QuestionOut(**q) for q in questions],
        alerts=[AlertOut(
            id=str(a.id), category=a.category, label=family.CATEGORY_LABELS.get(a.category, a.category),
            serious=a.category in family.HIGH_SEVERITY, seen=bool(a.seen), at=a.created_at,
        ) for a in alerts],
    )


@router.post("/children/{child_id}/alerts/seen", status_code=status.HTTP_204_NO_CONTENT)
async def mark_alerts_seen(child_id: str, db: AsyncSession = Depends(get_db), parent: Principal = Depends(require_parent)):
    child = await accounts.child_of(parent, child_id)
    for alert in (await db.execute(
        select(SafetyAlert).where(SafetyAlert.child_id == child.id, SafetyAlert.seen.is_(False))
    )).scalars():
        alert.seen = True
    await db.commit()


# --- Child: time on screen, back to the parent ---------------------------------------------------------------------
@router.get("/kid/status")
async def kid_status(db: AsyncSession = Depends(get_db), child: Principal = Depends(require_child)):
    return {**await family.status(child), "stars": await family.stars_of(db, child.id)}


@router.post("/kid/heartbeat")
@limiter.limit("10/minute")
async def kid_heartbeat(request: Request, child: Principal = Depends(require_child)):
    return await family.heartbeat(child)
