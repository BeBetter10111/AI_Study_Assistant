"""Private API for the other services (``asa_common.internal.identity``). The gateway never forwards /internal."""
import uuid
from typing import List, Optional

from asa_common.internal import require_service
from asa_common.principal import InvalidToken, Principal
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import family
from app.api.dependencies import get_db, user_from_token
from app.api.endpoints.school_admin import class_out
from app.config import settings
from app.core.email import send_safety_alert_email
from app.models import SchoolClass, User

router = APIRouter(dependencies=[Depends(require_service("identity"))])


def principal_out(user: User, family_ids: Optional[List[uuid.UUID]] = None) -> dict:
    fields = {name: getattr(user, name) for name in Principal.model_fields if name != "family_ids"}
    return Principal(**fields, family_ids=family_ids or []).model_dump(mode="json")


class Token(BaseModel):
    token: str = Field(max_length=8192)


@router.post("/principal")
async def principal(payload: Token, db: AsyncSession = Depends(get_db)):
    try:
        user = await user_from_token(payload.token, db)
    except InvalidToken:
        return {"valid": False}
    return {"valid": True, "principal": principal_out(user, await family.member_ids(db, user))}


class Ids(BaseModel):
    ids: List[uuid.UUID] = Field(max_length=2000)


@router.post("/users")
async def users(payload: Ids, db: AsyncSession = Depends(get_db)):
    """Accounts by id, for showing names. Unknown ids are left out."""
    found = (await db.execute(select(User).where(User.id.in_(payload.ids)))).scalars()
    return {"users": [principal_out(u) for u in found]}


# --- family ----------------------------------------------------------------------------------------------------------
class Link(BaseModel):
    parent_id: uuid.UUID
    class_code: str = Field(max_length=12)
    student_id: str = Field(max_length=64)
    pin: str = Field(max_length=8)


class Limit(BaseModel):
    parent_id: uuid.UUID
    daily_limit_min: Optional[int] = Field(default=None, ge=0, le=240)


@router.get("/children")
async def children(parent_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return {"children": [principal_out(c) for c in await family.children_of(db, parent_id)]}


@router.post("/children/link")
async def link_child(request: Request, payload: Link, db: AsyncSession = Depends(get_db)):
    """Link a pupil account the school admin made: the parent proves it is their child with the child's own class
    sign-in (class code + PIN). The account stays the school's; the parent gets its report, alerts and daily limit."""
    not_found = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bé trong lớp này.")
    cls = (await db.execute(
        select(SchoolClass).where(SchoolClass.join_code == payload.class_code.strip().upper())
    )).scalar_one_or_none()
    if cls is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mã lớp chưa đúng.")
    try:
        pupil = await db.get(User, uuid.UUID(payload.student_id))
    except ValueError as exc:
        raise not_found from exc
    if pupil is None or pupil.school_class_id != cls.id or not pupil.pin_hash:
        raise not_found
    try:
        await family.check_pin(db, pupil, payload.pin)    # wrong PINs lock the profile, as at the class sign-in
    except HTTPException as exc:
        exc.headers = {"X-Rejected": "user"}              # a 401 about the PIN, not about the calling service
        raise
    if pupil.parent_id == payload.parent_id:
        return principal_out(pupil)
    taken = HTTPException(status_code=status.HTTP_409_CONFLICT,
                          detail="Bé đã được liên kết với một phụ huynh khác. Hãy liên hệ nhà trường.")
    if pupil.parent_id is not None:
        raise taken
    if len(await family.children_of(db, payload.parent_id)) >= settings.family_max_children:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"Mỗi gia đình liên kết tối đa {settings.family_max_children} bé.")
    # Only if still unlinked: two parents linking at the same moment cannot both win.
    linked = await db.execute(
        update(User).where(User.id == pupil.id, User.parent_id.is_(None)).values(parent_id=payload.parent_id)
    )
    await db.commit()
    if linked.rowcount != 1:
        raise taken
    await db.refresh(pupil)
    return principal_out(pupil)


@router.patch("/children/{child_id}")
async def set_limit(child_id: str, payload: Limit, db: AsyncSession = Depends(get_db)):
    child = await family.owned_child(db, payload.parent_id, child_id)
    child.daily_limit_min = payload.daily_limit_min or None
    await db.commit()
    return principal_out(child)


@router.delete("/children/{child_id}")
async def unlink_child(child_id: str, parent_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """Unlink only: the pupil account, its work and its class stay; the parent's daily limit goes."""
    child = await family.owned_child(db, parent_id, child_id)
    child.parent_id = None
    child.daily_limit_min = None
    await db.commit()
    return {}


class SafetyMail(BaseModel):
    child_id: uuid.UUID
    label: str = Field(max_length=200)
    when: str = Field(max_length=60)


@router.post("/safety-mail")
async def safety_mail(payload: SafetyMail, background: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    """E-mail the child's parent about a serious safety alert. The child's words are never part of it."""
    child = await db.get(User, payload.child_id)
    parent = await db.get(User, child.parent_id) if child is not None and child.parent_id else None
    if parent is not None and parent.email:
        background.add_task(send_safety_alert_email, parent.email, child.full_name or child.username, payload.label,
                            payload.when)
    return {}


# --- classes ---------------------------------------------------------------------------------------------------------
@router.get("/classes")
async def classes(teacher_id: Optional[uuid.UUID] = None, class_id: Optional[uuid.UUID] = None,
                  school_year: Optional[str] = None, grade: Optional[int] = None,
                  db: AsyncSession = Depends(get_db)):
    """Classes with their pupils, filtered."""
    query = select(SchoolClass)
    if teacher_id is not None:
        query = query.where(SchoolClass.teacher_id == teacher_id)
    if class_id is not None:
        query = query.where(SchoolClass.id == class_id)
    if school_year:
        query = query.where(SchoolClass.school_year == school_year)
    if grade is not None:
        query = query.where(SchoolClass.grade == grade)
    rows = (await db.execute(query.order_by(SchoolClass.grade, SchoolClass.name))).scalars().all()
    return {"classes": [await class_out(db, c, students=True) for c in rows]}
