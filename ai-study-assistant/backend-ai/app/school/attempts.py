"""Recording a graded attempt at a class practice test, whether it was done on screen or on paper."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import ClassExam, ClassExamAttempt, User
from app.school import paper


async def record_attempt(db: AsyncSession, exam: ClassExam, pupil: User, items: Sequence[Mapping[str, Any]],
                         answers: Mapping[str, Any], *, started_at: Optional[datetime],
                         submitted_at: datetime) -> Tuple[ClassExamAttempt, Dict[str, Any], bool]:
    """Grade ``answers`` and add the attempt (the caller commits). Stars are given for the first attempt only."""
    graded = paper.grade(items, answers)
    first = (await db.execute(select(ClassExamAttempt.id).where(ClassExamAttempt.exam_id == exam.id,
                                                                ClassExamAttempt.student_id == pupil.id)
                              .limit(1))).first() is None
    attempt = ClassExamAttempt(exam_id=exam.id, student_id=pupil.id,
                               answers_json=json.dumps(answers, ensure_ascii=False), score=graded["score"],
                               per_item_json=json.dumps(graded["per_item"], ensure_ascii=False),
                               started_at=started_at, submitted_at=submitted_at)
    db.add(attempt)
    if first:
        pupil.kid_stars = (pupil.kid_stars or 0) + sum(1 for p in graded["per_item"] if p["correct"])
    return attempt, graded, first
