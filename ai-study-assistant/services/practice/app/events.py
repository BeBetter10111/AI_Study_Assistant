"""Events this service reacts to (asa_common/events.py). Handlers change the given session; the consumer commits."""
import uuid
from typing import Dict

from asa_common.events import USER_DELETED, Consumer, command
from sqlalchemy import delete, update

from app.core import database as coredb
from app.models import (
    FailedEvent,
    HintRequest,
    Problem,
    ProblemGenerationJob,
    ProcessedEvent,
    Submission,
    UserBadge,
    UserPracticeLevel,
    UserProblemSolve,
    UserStreak,
)


async def user_deleted(db, payload: Dict) -> None:
    """Everything the learner did goes; problems they wrote as an administrator stay."""
    uid = uuid.UUID(payload["user_id"])
    await db.execute(update(Problem).where(Problem.created_by == uid).values(created_by=None))
    await db.execute(update(ProblemGenerationJob).where(ProblemGenerationJob.requested_by == uid)
                     .values(requested_by=None))
    for model in (HintRequest, UserProblemSolve, Submission, UserStreak, UserPracticeLevel, UserBadge):
        await db.execute(delete(model).where(model.user_id == uid))


consumer = Consumer("practice", lambda: coredb.async_session(), ProcessedEvent, FailedEvent, {USER_DELETED: user_deleted})

if __name__ == "__main__":
    command(consumer=consumer)
