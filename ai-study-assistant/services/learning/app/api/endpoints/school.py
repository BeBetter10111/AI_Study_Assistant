"""Pupils of a school class take the class practice tests. (Signing in belongs to the identity service.)

The answer key, the marking guide and the explanations never leave the server before a pupil submits; grading is
done here (``app.school.paper.grade``). A test done on paper is sent as photos and graded once the teacher has
confirmed what was read (``app.school.photo``). A pupil may take a published test again; the teacher's statistics use the
first attempt and the best one.
"""
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from asa_common.principal import Principal
from asa_common.rate_limiter import limiter
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db
from app.api.exam_papers import receive
from app.models import ClassExam, ClassExamAttempt, ClassExamPaper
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


class Submission(BaseModel):
    answers: Dict[str, Any] = Field(default_factory=dict)
    started_at: Optional[datetime] = None


async def require_pupil(current_user: Principal = Depends(get_current_user)) -> Principal:
    if current_user.school_class_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="School pupils only.")
    return current_user


# --- tests -----------------------------------------------------------------------------------------------------------
async def _visible_exam(db: AsyncSession, pupil: Principal, exam_id: str) -> ClassExam:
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
async def my_exams(db: AsyncSession = Depends(get_db), pupil: Principal = Depends(require_pupil)):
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
        subj = curriculum.subject(pupil.grade_level, e.subject)
        out.append({"id": str(e.id), "title": e.title, "subject": e.subject,
                    "subject_title": subj.title if subj else e.subject,
                    "questions": len(_doc(e).get("items") or []), "duration_min": e.duration_min,
                    "due_at": e.due_at.isoformat() if e.due_at else None, "open": _is_open(e),
                    "attempts": len(scores), "best": max(scores) if scores else None,
                    "photo_status": papers.get(e.id)})
    return out


@router.get("/exams/{exam_id}")
async def get_exam(exam_id: str, db: AsyncSession = Depends(get_db), pupil: Principal = Depends(require_pupil)):
    exam = await _visible_exam(db, pupil, exam_id)
    doc = _doc(exam)
    return {"id": str(exam.id), "title": exam.title, "subject": exam.subject, "duration_min": exam.duration_min,
            "open": _is_open(exam), "passage": doc.get("passage"), "items": paper.public_items(doc.get("items") or [])}


@router.post("/exams/{exam_id}/submit")
async def submit_exam(exam_id: str, payload: Submission, db: AsyncSession = Depends(get_db),
                      pupil: Principal = Depends(require_pupil)):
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
                        db: AsyncSession = Depends(get_db), pupil: Principal = Depends(require_pupil)):
    """Hand in a test done on paper: 1–4 photos."""
    exam = await _visible_exam(db, pupil, exam_id)
    if not _is_open(exam):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Bài này đã đóng rồi em nhé.")
    row = await receive(db, exam, pupil, files)
    return {"status": row.status, "result": None}


@router.get("/exams/{exam_id}/photos")
async def photo_status(exam_id: str, db: AsyncSession = Depends(get_db), pupil: Principal = Depends(require_pupil)):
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
async def my_attempts(exam_id: str, db: AsyncSession = Depends(get_db), pupil: Principal = Depends(require_pupil)):
    exam = await _visible_exam(db, pupil, exam_id)
    rows = (await db.execute(select(ClassExamAttempt).where(ClassExamAttempt.exam_id == exam.id,
                                                            ClassExamAttempt.student_id == pupil.id)
                             .order_by(ClassExamAttempt.submitted_at))).scalars().all()
    return [{"score": a.score, "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None} for a in rows]
