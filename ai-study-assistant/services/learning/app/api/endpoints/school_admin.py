"""Admin: ranking of the pupils. Teachers, classes and pupil accounts belong to the identity service."""
import uuid
from typing import Literal, Optional

from asa_common.principal import Principal
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import accounts
from app.api.dependencies import get_db, require_admin
from app.models import ClassExam, ClassExamAttempt
from app.school import stats

router = APIRouter()


@router.get("/rankings")
async def rankings(school_year: Optional[str] = None, semester: int = Query(1, ge=1, le=2),
                   grade: Optional[int] = Query(None, ge=1, le=5),
                   subject: Optional[Literal["toan", "tieng_viet"]] = None, top: int = Query(3, ge=1, le=10),
                   db: AsyncSession = Depends(get_db), _admin: Principal = Depends(require_admin)):
    """Top pupils of the semester per class and overall: mean first score over the class tests given that semester."""
    classes = await accounts.classes(school_year=school_year.strip() if school_year else None, grade=grade)
    class_ids = [c.id for c in classes]
    exam_query = select(ClassExam).where(ClassExam.class_id.in_(class_ids or [uuid.uuid4()]),
                                         ClassExam.status.in_(("published", "closed")),
                                         ClassExam.term.in_(stats.SEMESTER_TERMS[semester]))
    if subject:
        exam_query = exam_query.where(ClassExam.subject == subject)
    exams = (await db.execute(exam_query)).scalars().all()
    attempts = (await db.execute(select(ClassExamAttempt).where(
        ClassExamAttempt.exam_id.in_([e.id for e in exams] or [uuid.uuid4()])))).scalars().all()
    result = stats.semester_ranking(
        [{"id": str(c.id), "name": c.name} for c in classes],
        [{"id": str(e.id), "class_id": str(e.class_id)} for e in exams],
        [{**pupil, "class_id": str(c.id)} for c in classes for pupil in c.roster],
        [{"exam_id": str(a.exam_id), "student_id": str(a.student_id), "score": a.score,
          "submitted_at": a.submitted_at} for a in attempts],
        top=top,
    )
    return {"school_year": school_year, "semester": semester, "grade": grade, "subject": subject, "top": top,
            "exams": len(exams), **result}
