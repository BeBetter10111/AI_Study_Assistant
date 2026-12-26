"""Recording a graded attempt at a class practice test, whether it was done on screen or on paper."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.kids import family
from app.models import ClassExam, ClassExamAdvice, ClassExamAttempt
from app.school import advice, paper

logger = logging.getLogger(__name__)


async def record_attempt(db: AsyncSession, exam: ClassExam, pupil: Any, items: Sequence[Mapping[str, Any]],
                         answers: Mapping[str, Any], *, started_at: Optional[datetime],
                         submitted_at: datetime) -> Tuple[ClassExamAttempt, Dict[str, Any], bool]:
    """Grade ``answers`` and add the attempt (the caller commits). Stars and advice for
    the teacher come from the first attempt only; after committing, call ``jobs.submit_advice``."""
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
        await family.add_stars(db, pupil.id, sum(1 for p in graded["per_item"] if p["correct"]))
        await add_advice(db, attempt)
    return attempt, graded, first


async def add_advice(db: AsyncSession, attempt: ClassExamAttempt) -> bool:
    """Add the rule-based advice for a pupil's first attempt (the caller commits). Never raises: the score matters more."""
    try:
        await db.flush()
        rows = (await db.execute(
            select(ClassExamAttempt.exam_id, ClassExamAttempt.per_item_json)
            .where(ClassExamAttempt.student_id == attempt.student_id, ClassExamAttempt.exam_id != attempt.exam_id,
                   ClassExamAttempt.submitted_at < attempt.submitted_at)
            .order_by(ClassExamAttempt.submitted_at))).all()
        firsts: Dict[Any, str] = {}
        for exam_id, per_item in rows:
            firsts.setdefault(exam_id, per_item)
        facts = advice.build(json.loads(attempt.per_item_json), [p for t in firsts.values() for p in json.loads(t)])
        async with db.begin_nested():       # e.g. the same test handed in twice at once: keep the attempt
            db.add(ClassExamAdvice(exam_id=attempt.exam_id, student_id=attempt.student_id, attempt_id=attempt.id,
                                   facts_json=json.dumps(facts, ensure_ascii=False), wording=advice.render(facts)))
        return True
    except Exception:  # noqa: BLE001
        logger.warning("No advice for attempt %s", attempt.id, exc_info=True)
        return False
