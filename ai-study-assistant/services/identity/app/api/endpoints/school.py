"""Class sign-in of school pupils: class code + name + PIN. The class tests themselves belong to the learning service."""
import uuid

from asa_common.rate_limiter import limiter
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import family
from app.api.dependencies import get_db
from app.api.endpoints.auth import _create_access_token
from app.models import SchoolClass, User

router = APIRouter()


class ClassCode(BaseModel):
    class_code: str = Field(min_length=4, max_length=12)


class ClassLogin(ClassCode):
    student_id: str = Field(max_length=64)
    pin: str = Field(max_length=8)


async def _class_by_code(db: AsyncSession, code: str) -> SchoolClass:
    cls = (await db.execute(select(SchoolClass).where(SchoolClass.join_code == code.strip().upper())))\
        .scalar_one_or_none()
    if cls is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mã lớp chưa đúng. Em nhờ cô giáo xem lại nhé!")
    return cls


@router.post("/class-login/profiles")
@limiter.limit("30/minute")
async def class_profiles(request: Request, payload: ClassCode, db: AsyncSession = Depends(get_db)):
    cls = await _class_by_code(db, payload.class_code)
    pupils = (await db.execute(select(User).where(User.school_class_id == cls.id)
                               .order_by(User.full_name))).scalars().all()
    return {"class_name": cls.name, "class_code": cls.join_code,
            "students": [{"id": str(u.id), "name": u.full_name or u.username, "avatar": u.avatar} for u in pupils]}


@router.post("/class-login")
@limiter.limit("10/minute")
async def class_login(request: Request, payload: ClassLogin, db: AsyncSession = Depends(get_db)):
    cls = await _class_by_code(db, payload.class_code)
    try:
        sid = uuid.UUID(payload.student_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found.") from exc
    pupil = await db.get(User, sid)
    if pupil is None or pupil.school_class_id != cls.id or not pupil.pin_hash:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found.")
    await family.check_pin(db, pupil, payload.pin)
    return {"access_token": _create_access_token(str(pupil.id)), "token_type": "bearer"}
