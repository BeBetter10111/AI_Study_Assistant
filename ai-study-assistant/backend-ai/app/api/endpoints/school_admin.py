"""Admin: teachers, classes and pupil accounts of the primary school (app/school).

* A teacher account has the ``Teacher`` role and signs in with e-mail + password (the admin gives a temporary one).
* A class has at most one teacher and a teacher at most one class (``school_classes.teacher_id`` is UNIQUE).
* Pupil accounts are created here, inside a class (at most ``school_class_max_students``); a pupil signs in with the
  class code, their name and a 4-digit PIN (app/api/endpoints/school.py). They have no usable e-mail or password.
"""
import secrets
import string
import unicodedata
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db, is_teacher, require_admin
from app.api.endpoints.auth import MAX_PASSWORD_LENGTH, pwd_context
from app.api.endpoints.family import _PIN_RE, _clean_name
from app.config import settings
from app.kids import family
from app.models.models import ClassExam, ClassExamAttempt, SchoolClass, User
from app.school import photo, stats

router = APIRouter()

TEACHER_ROLE = "Teacher"
_CODE_ALPHABET = "".join(c for c in string.ascii_uppercase + string.digits if c not in "0O1IL")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.") from exc


def _pin(v: Optional[str]) -> Optional[str]:
    if v is not None and not _PIN_RE.match(v):
        raise ValueError("PIN must be exactly 4 digits")
    return v


def _avatar(v: Optional[str]) -> Optional[str]:
    if v is not None and v not in family.AVATARS:
        raise ValueError("unknown avatar")
    return v


# --- schemas ---------------------------------------------------------------------------------------------------------
class TeacherCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=MAX_PASSWORD_LENGTH)

    _name = field_validator("full_name")(lambda cls, v: _clean_name(v))


class PasswordReset(BaseModel):
    password: str = Field(min_length=8, max_length=MAX_PASSWORD_LENGTH)


class ClassCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    grade: int = Field(ge=1, le=5)
    school_year: str = Field(default="", max_length=16)
    teacher_id: Optional[str] = None

    _name = field_validator("name")(lambda cls, v: _clean_name(v))


class ClassUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    grade: Optional[int] = Field(default=None, ge=1, le=5)
    school_year: Optional[str] = Field(default=None, max_length=16)
    teacher_id: Optional[str] = None
    unassign_teacher: bool = False

    _name = field_validator("name")(lambda cls, v: None if v is None else _clean_name(v))


class StudentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    avatar: str = Field(default=family.AVATARS[0], max_length=16)
    pin: str

    _name = field_validator("name")(lambda cls, v: _clean_name(v))
    _check_avatar = field_validator("avatar")(lambda cls, v: _avatar(v))
    _check_pin = field_validator("pin")(lambda cls, v: _pin(v))


class StudentUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    avatar: Optional[str] = Field(default=None, max_length=16)
    pin: Optional[str] = None
    class_id: Optional[str] = None

    _name = field_validator("name")(lambda cls, v: None if v is None else _clean_name(v))
    _check_avatar = field_validator("avatar")(lambda cls, v: _avatar(v))
    _check_pin = field_validator("pin")(lambda cls, v: _pin(v))


# --- helpers ---------------------------------------------------------------------------------------------------------
def teacher_out(user: User, cls: Optional[SchoolClass] = None) -> dict:
    return {"id": str(user.id), "email": user.email, "full_name": user.full_name or user.username,
            "class_id": str(cls.id) if cls else None, "class_name": cls.name if cls else None,
            "created_at": user.created_at.isoformat() if user.created_at else None}


def student_out(user: User) -> dict:
    return {"id": str(user.id), "name": user.full_name or user.username, "avatar": user.avatar,
            "class_id": str(user.school_class_id) if user.school_class_id else None,
            "parent_linked": user.parent_id is not None,      # a parent linked it (POST /family/children/link)
            "locked": bool(user.pin_locked_until and family._aware(user.pin_locked_until) > _now())}


async def class_out(db: AsyncSession, cls: SchoolClass, *, students: bool = False) -> dict:
    teacher = await db.get(User, cls.teacher_id) if cls.teacher_id else None
    pupils = (await db.execute(select(User).where(User.school_class_id == cls.id)
                               .order_by(User.full_name))).scalars().all()
    out = {"id": str(cls.id), "name": cls.name, "grade": cls.grade, "school_year": cls.school_year,
           "join_code": cls.join_code, "teacher": teacher_out(teacher) if teacher else None,
           "student_count": len(pupils), "max_students": settings.school_class_max_students}
    if students:
        out["students"] = [student_out(u) for u in pupils]
    return out


async def _new_code(db: AsyncSession) -> str:
    for _ in range(20):
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))
        if (await db.execute(select(SchoolClass.id).where(SchoolClass.join_code == code))).first() is None:
            return code
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Could not make a class code.")


async def _get_class(db: AsyncSession, class_id: str, *, lock: bool = False) -> SchoolClass:
    q = select(SchoolClass).where(SchoolClass.id == _uuid(class_id))
    if lock:
        q = q.with_for_update()
    cls = (await db.execute(q)).scalar_one_or_none()
    if cls is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy lớp.")
    return cls


async def _get_teacher(db: AsyncSession, teacher_id: str) -> User:
    user = await db.get(User, _uuid(teacher_id))
    if user is None or not is_teacher(user):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy giáo viên.")
    return user


async def _assign(db: AsyncSession, cls: SchoolClass, teacher_id: str) -> None:
    teacher = await _get_teacher(db, teacher_id)
    other = (await db.execute(select(SchoolClass).where(SchoolClass.teacher_id == teacher.id,
                                                        SchoolClass.id != cls.id))).scalar_one_or_none()
    if other is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"Giáo viên này đang chủ nhiệm lớp {other.name}. Mỗi giáo viên chỉ có một lớp.")
    cls.teacher_id = teacher.id


async def _get_student(db: AsyncSession, student_id: str) -> User:
    user = await db.get(User, _uuid(student_id))
    if user is None or user.school_class_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy học sinh.")
    return user


async def _class_size(db: AsyncSession, class_id: uuid.UUID) -> int:
    return (await db.execute(select(func.count()).select_from(User)
                             .where(User.school_class_id == class_id))).scalar_one()


def _full(cls: SchoolClass, size: int) -> None:
    if size >= settings.school_class_max_students:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"Lớp {cls.name} đã đủ {settings.school_class_max_students} học sinh.")


# --- teachers --------------------------------------------------------------------------------------------------------
@router.get("/teachers")
async def list_teachers(db: AsyncSession = Depends(get_db), _admin: User = Depends(require_admin)):
    users = (await db.execute(select(User).where(func.lower(User.role) == "teacher")
                              .order_by(User.full_name))).scalars().all()
    classes = {c.teacher_id: c for c in (await db.execute(select(SchoolClass))).scalars().all() if c.teacher_id}
    return [teacher_out(u, classes.get(u.id)) for u in users]


@router.post("/teachers", status_code=status.HTTP_201_CREATED)
async def create_teacher(payload: TeacherCreate, db: AsyncSession = Depends(get_db),
                         _admin: User = Depends(require_admin)):
    email = payload.email.lower()
    exists = (await db.execute(select(User.id).where(or_(func.lower(User.email) == email,
                                                         func.lower(User.username) == email)))).first()
    if exists is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="E-mail này đã có tài khoản.")
    hashed = await run_in_threadpool(pwd_context.hash, payload.password)
    user = User(username=email, email=email, full_name=payload.full_name, hashed_password=hashed,
                role=TEACHER_ROLE, password_changed_at=_now())
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return teacher_out(user)


@router.post("/teachers/{teacher_id}/password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_teacher_password(teacher_id: str, payload: PasswordReset, db: AsyncSession = Depends(get_db),
                                 _admin: User = Depends(require_admin)):
    teacher = await _get_teacher(db, teacher_id)
    teacher.hashed_password = await run_in_threadpool(pwd_context.hash, payload.password)
    teacher.password_changed_at = _now()          # signs the teacher out everywhere
    await db.commit()


@router.delete("/teachers/{teacher_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_teacher(teacher_id: str, db: AsyncSession = Depends(get_db), _admin: User = Depends(require_admin)):
    teacher = await _get_teacher(db, teacher_id)
    for cls in (await db.execute(select(SchoolClass).where(SchoolClass.teacher_id == teacher.id))).scalars():
        cls.teacher_id = None
    for exam in (await db.execute(select(ClassExam).where(ClassExam.teacher_id == teacher.id))).scalars():
        exam.teacher_id = None        # the class keeps its tests and results
    await db.flush()
    await db.delete(teacher)
    await db.commit()


# --- search and ranking ----------------------------------------------------------------------------------------------
SEARCH_LIMIT = 50


def fold(text: str) -> str:
    """Lower case without accents ("Hải" -> "hai", "Đức" -> "duc"), for searching names."""
    text = (text or "").lower().replace("đ", "d")
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


@router.get("/students")
async def search_students(q: str = Query("", max_length=60), grade: Optional[int] = Query(None, ge=1, le=5),
                          class_id: Optional[str] = None, db: AsyncSession = Depends(get_db),
                          _admin: User = Depends(require_admin)):
    """Pupils of every class whose name contains ``q`` (case and accents ignored), at most ``SEARCH_LIMIT``."""
    query = select(User, SchoolClass).join(SchoolClass, User.school_class_id == SchoolClass.id)
    if grade is not None:
        query = query.where(SchoolClass.grade == grade)
    if class_id:
        query = query.where(SchoolClass.id == _uuid(class_id))
    rows = (await db.execute(query.order_by(SchoolClass.grade, SchoolClass.name, User.full_name))).all()
    words = fold(q).split()
    found = [(u, c) for u, c in rows if all(w in fold(u.full_name or u.username) for w in words)]
    return {"total": len(found), "students": [
        {**student_out(u), "class": {"id": str(c.id), "name": c.name, "grade": c.grade, "school_year": c.school_year}}
        for u, c in found[:SEARCH_LIMIT]]}


@router.get("/rankings")
async def rankings(school_year: Optional[str] = None, semester: int = Query(1, ge=1, le=2),
                   grade: Optional[int] = Query(None, ge=1, le=5),
                   subject: Optional[Literal["toan", "tieng_viet"]] = None, top: int = Query(3, ge=1, le=10),
                   db: AsyncSession = Depends(get_db), _admin: User = Depends(require_admin)):
    """Top pupils of the semester per class and overall: mean first score over the class tests given that semester."""
    query = select(SchoolClass)
    if school_year:
        query = query.where(SchoolClass.school_year == school_year.strip())
    if grade is not None:
        query = query.where(SchoolClass.grade == grade)
    classes = (await db.execute(query.order_by(SchoolClass.grade, SchoolClass.name))).scalars().all()
    class_ids = [c.id for c in classes]
    exam_query = select(ClassExam).where(ClassExam.class_id.in_(class_ids or [uuid.uuid4()]),
                                         ClassExam.status.in_(("published", "closed")),
                                         ClassExam.term.in_(stats.SEMESTER_TERMS[semester]))
    if subject:
        exam_query = exam_query.where(ClassExam.subject == subject)
    exams = (await db.execute(exam_query)).scalars().all()
    attempts = (await db.execute(select(ClassExamAttempt).where(
        ClassExamAttempt.exam_id.in_([e.id for e in exams] or [uuid.uuid4()])))).scalars().all()
    pupils = (await db.execute(select(User).where(User.school_class_id.in_(class_ids or [uuid.uuid4()])))).scalars().all()
    result = stats.semester_ranking(
        [{"id": str(c.id), "name": c.name} for c in classes],
        [{"id": str(e.id), "class_id": str(e.class_id)} for e in exams],
        [{"id": str(u.id), "name": u.full_name or u.username, "avatar": u.avatar, "class_id": str(u.school_class_id)}
         for u in pupils],
        [{"exam_id": str(a.exam_id), "student_id": str(a.student_id), "score": a.score,
          "submitted_at": a.submitted_at} for a in attempts],
        top=top,
    )
    return {"school_year": school_year, "semester": semester, "grade": grade, "subject": subject, "top": top,
            "exams": len(exams), **result}


# --- classes ---------------------------------------------------------------------------------------------------------
@router.get("/classes")
async def list_classes(db: AsyncSession = Depends(get_db), _admin: User = Depends(require_admin)):
    classes = (await db.execute(select(SchoolClass).order_by(SchoolClass.grade, SchoolClass.name))).scalars().all()
    return [await class_out(db, c) for c in classes]


@router.post("/classes", status_code=status.HTTP_201_CREATED)
async def create_class(payload: ClassCreate, db: AsyncSession = Depends(get_db), _admin: User = Depends(require_admin)):
    cls = SchoolClass(name=payload.name, grade=payload.grade, school_year=payload.school_year.strip(),
                      join_code=await _new_code(db))
    db.add(cls)
    await db.flush()
    if payload.teacher_id:
        await _assign(db, cls, payload.teacher_id)
    await db.commit()
    return await class_out(db, cls)


@router.get("/classes/{class_id}")
async def get_class(class_id: str, db: AsyncSession = Depends(get_db), _admin: User = Depends(require_admin)):
    return await class_out(db, await _get_class(db, class_id), students=True)


@router.patch("/classes/{class_id}")
async def update_class(class_id: str, payload: ClassUpdate, db: AsyncSession = Depends(get_db),
                       _admin: User = Depends(require_admin)):
    cls = await _get_class(db, class_id)
    if payload.name is not None:
        cls.name = payload.name
    if payload.school_year is not None:
        cls.school_year = payload.school_year.strip()
    if payload.grade is not None and payload.grade != cls.grade:
        cls.grade = payload.grade
        for pupil in (await db.execute(select(User).where(User.school_class_id == cls.id))).scalars():
            pupil.grade_level = payload.grade
    if payload.unassign_teacher:
        cls.teacher_id = None
    elif payload.teacher_id:
        await _assign(db, cls, payload.teacher_id)
    await db.commit()
    return await class_out(db, cls)


@router.post("/classes/{class_id}/code")
async def new_class_code(class_id: str, db: AsyncSession = Depends(get_db), _admin: User = Depends(require_admin)):
    cls = await _get_class(db, class_id)
    cls.join_code = await _new_code(db)
    await db.commit()
    return await class_out(db, cls)


@router.delete("/classes/{class_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_class(class_id: str, db: AsyncSession = Depends(get_db), _admin: User = Depends(require_admin)):
    cls = await _get_class(db, class_id)
    if await _class_size(db, cls.id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Lớp còn học sinh: hãy chuyển hoặc xóa học sinh trước.")
    keys = []
    for exam in (await db.execute(select(ClassExam).where(ClassExam.class_id == cls.id))).scalars().all():
        keys += await photo.delete_papers(db, exam_id=exam.id)
        await db.delete(exam)
    await db.delete(cls)
    await db.commit()
    await run_in_threadpool(photo.delete_photos, keys)


# --- pupils ----------------------------------------------------------------------------------------------------------
@router.post("/classes/{class_id}/students", status_code=status.HTTP_201_CREATED)
async def create_student(class_id: str, payload: StudentCreate, db: AsyncSession = Depends(get_db),
                         _admin: User = Depends(require_admin)):
    cls = await _get_class(db, class_id, lock=True)       # one admin at a time fills a class: the limit holds
    _full(cls, await _class_size(db, cls.id))
    sid = uuid.uuid4()
    unusable, pin_hash = await run_in_threadpool(
        lambda: (pwd_context.hash(secrets.token_urlsafe(32)), pwd_context.hash(payload.pin)))
    pupil = User(id=sid, username=f"hs_{sid.hex[:12]}", full_name=payload.name, email=f"{sid.hex}@student.invalid",
                 hashed_password=unusable, role="Student", grade_level=cls.grade, school_class_id=cls.id,
                 pin_hash=pin_hash, pin_failed=0, avatar=payload.avatar, kid_stars=0)
    db.add(pupil)
    await db.commit()
    return student_out(pupil)


@router.patch("/students/{student_id}")
async def update_student(student_id: str, payload: StudentUpdate, db: AsyncSession = Depends(get_db),
                         _admin: User = Depends(require_admin)):
    pupil = await _get_student(db, student_id)
    if payload.name is not None:
        pupil.full_name = payload.name
    if payload.avatar is not None:
        pupil.avatar = payload.avatar
    if payload.pin is not None:
        pupil.pin_hash = await run_in_threadpool(pwd_context.hash, payload.pin)
        pupil.pin_failed = 0
        pupil.pin_locked_until = None
    if payload.class_id and _uuid(payload.class_id) != pupil.school_class_id:
        target = await _get_class(db, payload.class_id, lock=True)
        _full(target, await _class_size(db, target.id))
        pupil.school_class_id = target.id
        pupil.grade_level = target.grade
    await db.commit()
    return student_out(pupil)


@router.post("/students/{student_id}/unlink-parent")
async def unlink_parent(student_id: str, db: AsyncSession = Depends(get_db), _admin: User = Depends(require_admin)):
    """Undo a wrong parent link; the right parent can then link with the class code + PIN."""
    pupil = await _get_student(db, student_id)
    pupil.parent_id = None
    pupil.daily_limit_min = None
    await db.commit()
    return student_out(pupil)


@router.delete("/students/{student_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_student(student_id: str, db: AsyncSession = Depends(get_db), _admin: User = Depends(require_admin)):
    pupil = await _get_student(db, student_id)
    keys = await photo.delete_papers(db, student_id=pupil.id)
    await db.delete(pupil)
    await db.commit()
    await run_in_threadpool(photo.delete_photos, keys)
