"""Events this service reacts to (asa_common/events.py). Handlers change the given session; the consumer commits."""
import logging
import uuid
from typing import Dict

from asa_common.events import CHILD_SAFETY, CHILD_TURN, CLASS_DELETED, USER_DELETED, Consumer, command
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, select, update

from app.core import database as coredb
from app.kids import elo, family
from app.models import (
    ClassExam,
    ClassExamAdvice,
    ClassExamAttempt,
    DrillRun,
    EloRating,
    FailedEvent,
    Flashcard,
    KidActivity,
    KidProfile,
    KidReward,
    ProcessedEvent,
    SafetyAlert,
    SkillAttempt,
)
from app.outbox import relay
from app.school import photo

logger = logging.getLogger(__name__)


def _delete_photos(keys):
    async def after() -> None:
        await run_in_threadpool(photo.delete_photos, keys)
    return after


async def child_turn(db, payload: Dict):
    await family.record_turn(db, payload["user_id"], payload["intent"])


async def child_safety(db, payload: Dict):
    if not await family.add_safety(db, payload["user_id"], payload["category"], payload["linked"]):
        return None

    async def after() -> None:
        await family.email_parent(payload["user_id"], payload["category"])
    return after


async def user_deleted(db, payload: Dict):
    """A pupil: everything about them goes. A teacher: the class keeps its tests and results."""
    uid = uuid.UUID(payload["user_id"])
    await db.execute(update(ClassExam).where(ClassExam.teacher_id == uid).values(teacher_id=None))
    keys = await photo.delete_papers(db, student_id=uid)
    for column in (ClassExamAdvice.student_id, ClassExamAttempt.student_id, KidProfile.user_id, KidActivity.user_id,
                   SafetyAlert.child_id, SkillAttempt.user_id, KidReward.user_id, Flashcard.user_id, DrillRun.user_id):
        await db.execute(delete(column.class_).where(column == uid))
    await db.execute(delete(EloRating).where(EloRating.kind == elo.LEARNER,
                                             EloRating.key.startswith(elo.learner_key(uid, ""), autoescape=True)))
    return _delete_photos(keys)


async def class_deleted(db, payload: Dict):
    keys = []
    for exam in (await db.scalars(select(ClassExam).where(ClassExam.class_id == uuid.UUID(payload["class_id"])))).all():
        keys += await photo.delete_papers(db, exam_id=exam.id)
        await db.execute(delete(ClassExamAdvice).where(ClassExamAdvice.exam_id == exam.id))
        await db.execute(delete(ClassExamAttempt).where(ClassExamAttempt.exam_id == exam.id))
        await db.delete(exam)
    return _delete_photos(keys)


consumer = Consumer("learning", lambda: coredb.async_session(), ProcessedEvent, {
    CHILD_TURN: child_turn, CHILD_SAFETY: child_safety, USER_DELETED: user_deleted, CLASS_DELETED: class_deleted})
