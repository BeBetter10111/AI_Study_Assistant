"""Pupils of a school class: sign in with class code + name + PIN, take the class practice tests.

The answer key, the marking guide and the explanations never leave the server before a pupil submits; grading is
done here (``app.school.paper.grade``). A test done on paper is sent as photos and graded once the teacher has
confirmed what was read (``app.school.photo``). A pupil may take a published test again; the teacher's statistics use the
first attempt and the best one.
"""
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db
from app.api.endpoints.auth import _create_access_token
from app.api.endpoints.family import check_pin
from app.api.exam_papers import receive
from app.api.security.rate_limiter import limiter
from app.models.models import ClassExam, ClassExamAttempt, ClassExamPaper, SchoolClass, User
from app.school import curriculum, jobs, paper
from app.school.attempts import record_attempt

router = APIRouter()
VISIBLE = ("published", "closed")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class ClassCode(BaseModel):
    class_code: str = Field(min_length=4, max_length=12)


class ClassLogin(ClassCode):
    student_id: str = Field(max_length=64)
    pin: str = Field(max_length=8)


class Submission(BaseModel):
    answers: Dict[str, Any] = Field(default_factory=dict)
    started_at: Optional[datetime] = None


async def _class_by_code(db: AsyncSession, code: str) -> SchoolClass:
    cls = (await db.execute(select(SchoolClass).where(SchoolClass.join_code == code.strip().upper())))\
        .scalar_one_or_none()
    if cls is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mã lớp chưa đúng. Em nhờ cô giáo xem lại nhé!")
    return cls


async def require_pupil(current_user: User = Depends(get_current_user)) -> User:
    if current_user.school_class_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="School pupils only.")
    return current_user


# --- sign-in ---------------------------------------------------------------------------------------------------------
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
    await check_pin(db, pupil, payload.pin)
    return {"access_token": _create_access_token(str(pupil.id)), "token_type": "bearer"}


# --- tests -----------------------------------------------------------------------------------------------------------
async def _visible_exam(db: AsyncSession, pupil: User, exam_id: str) -> ClassExam:
    try:
        eid = uuid.UUID(exam_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bài.") from exc
    exam = await db.get(ClassExam, eid)
    if exam is None or exam.class_id != pupil.school_class_id or exam.status not in VISIBLE:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy bài.")
    return exam


def _doc(exam: ClassExam) -> Dict[str, Any]:
    try:
        return json.loads(exam.paper_json or "{}") or {}
    except ValueError:
        return {}


def _is_open(exam: ClassExam) -> bool:
    due = _aware(exam.due_at)
    return exam.status == "published" and (due is None or due > _now())


@router.get("/exams")
async def my_exams(db: AsyncSession = Depends(get_db), pupil: User = Depends(require_pupil)):
    cls = await db.get(SchoolClass, pupil.school_class_id)
    exams = (await db.execute(select(ClassExam).where(ClassExam.class_id == pupil.school_class_id,
                                                      ClassExam.status.in_(VISIBLE))
                              .order_by(ClassExam.published_at.desc()))).scalars().all()
    mine = (await db.execute(select(ClassExamAttempt).where(ClassExamAttempt.student_id == pupil.id))).scalars().all()
    papers = {p.exam_id: p.status for p in (await db.execute(
        select(ClassExamPaper).where(ClassExamPaper.student_id == pupil.id)
        .order_by(ClassExamPaper.created_at))).scalars()}
    by_exam: Dict[uuid.UUID, list] = {}
    for a in mine:
        by_exam.setdefault(a.exam_id, []).append(a.score)
    out = []
    for e in exams:
        scores = by_exam.get(e.id, [])
        subj = curriculum.subject(cls.grade, e.subject) if cls else None
        out.append({"id": str(e.id), "title": e.title, "subject": e.subject,
                    "subject_title": subj.title if subj else e.subject,
                    "questions": len(_doc(e).get("items") or []), "duration_min": e.duration_min,
                    "due_at": e.due_at.isoformat() if e.due_at else None, "open": _is_open(e),
                    "attempts": len(scores), "best": max(scores) if scores else None,
                    "photo_status": papers.get(e.id)})
    return out


@router.get("/exams/{exam_id}")
async def get_exam(exam_id: str, db: AsyncSession = Depends(get_db), pupil: User = Depends(require_pupil)):
    exam = await _visible_exam(db, pupil, exam_id)
    doc = _doc(exam)
    return {"id": str(exam.id), "title": exam.title, "subject": exam.subject, "duration_min": exam.duration_min,
            "open": _is_open(exam), "passage": doc.get("passage"), "items": paper.public_items(doc.get("items") or [])}


@router.post("/exams/{exam_id}/submit")
async def submit_exam(exam_id: str, payload: Submission, db: AsyncSession = Depends(get_db),
                      pupil: User = Depends(require_pupil)):
    exam = await _visible_exam(db, pupil, exam_id)
    if not _is_open(exam):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Bài này đã đóng rồi em nhé.")
    items = _doc(exam).get("items") or []
    answers = {str(k): v for k, v in list(payload.answers.items())[:len(items) + 5]}
    started = _aware(payload.started_at)
    _, graded, first = await record_attempt(db, exam, pupil, items, answers, submitted_at=_now(),
                                            started_at=started if started and started <= _now() else None)
    await db.commit()
    if first:
        jobs.submit_advice()
    return {"score": graded["score"], "max": 10, "first": first, "items": paper.review_items(items, graded)}


@router.post("/exams/{exam_id}/photos", status_code=status.HTTP_202_ACCEPTED)
@limiter.limit("20/hour")
async def submit_photos(request: Request, exam_id: str, files: List[UploadFile] = File(...),
                        db: AsyncSession = Depends(get_db), pupil: User = Depends(require_pupil)):
    """Hand in a test done on paper: 1–4 photos."""
    exam = await _visible_exam(db, pupil, exam_id)
    if not _is_open(exam):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Bài này đã đóng rồi em nhé.")
    row = await receive(db, exam, pupil, files)
    return {"status": row.status, "result": None}


@router.get("/exams/{exam_id}/photos")
async def photo_status(exam_id: str, db: AsyncSession = Depends(get_db), pupil: User = Depends(require_pupil)):
    """The latest paper: waiting, to be photographed again, or graded (with the same review as an on-screen test)."""
    exam = await _visible_exam(db, pupil, exam_id)
    row = (await db.execute(select(ClassExamPaper).where(ClassExamPaper.exam_id == exam.id,
                                                         ClassExamPaper.student_id == pupil.id)
                            .order_by(ClassExamPaper.created_at.desc()).limit(1))).scalar_one_or_none()
    if row is None:
        return {"status": None, "result": None}
    attempt = await db.get(ClassExamAttempt, row.attempt_id) if row.attempt_id else None
    result = None
    if row.status == "graded" and attempt is not None:
        graded = {"per_item": json.loads(attempt.per_item_json)}
        result = {"score": attempt.score, "max": 10, "first": False,
                  "items": paper.review_items(_doc(exam).get("items") or [], graded)}
    return {"status": row.status, "result": result}


@router.get("/exams/{exam_id}/attempts")
async def my_attempts(exam_id: str, db: AsyncSession = Depends(get_db), pupil: User = Depends(require_pupil)):
    exam = await _visible_exam(db, pupil, exam_id)
    rows = (await db.execute(select(ClassExamAttempt).where(ClassExamAttempt.exam_id == exam.id,
                                                            ClassExamAttempt.student_id == pupil.id)
                             .order_by(ClassExamAttempt.submitted_at))).scalars().all()
    return [{"score": a.score, "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None} for a in rows]
