"""Events this service sends (a child's chat turns and safety alerts) and reacts to (a deleted account)."""
import uuid
from typing import Dict

from asa_common.events import USER_DELETED, Consumer, Relay, command
from sqlalchemy import delete, select, update

from app.core import database as coredb
from app.document_index import catalog
from app.models import (
    ChatMessage,
    Conversation,
    Document,
    EventOutbox,
    Exam,
    ExamAttempt,
    ExamPaper,
    ExamQuestion,
    FailedEvent,
    ProcessedEvent,
    QuestionBankItem,
    QuizAttempt,
    UserRLState,
)
from app.rag.semantic_cache import semantic_cache

relay = Relay(lambda: coredb.async_session(), EventOutbox)


async def user_deleted(db, payload: Dict):
    uid = uuid.UUID(payload["user_id"])
    # Textbooks belong to the school, not to the administrator who uploaded them.
    await db.execute(update(Document).where(Document.owner_id == uid, Document.is_library.is_(True))
                     .values(owner_id=None))
    for document in (await db.scalars(select(Document).where(Document.owner_id == uid).with_for_update())).all():
        await catalog.remove(db, document)
    for child, parent in ((ChatMessage.conversation_id, Conversation), (ExamQuestion.exam_id, Exam),
                          (ExamAttempt.exam_id, Exam)):
        await db.execute(delete(child.class_).where(child.in_(select(parent.id).where(parent.owner_id == uid))))
    for column in (Conversation.owner_id, ExamAttempt.owner_id, Exam.owner_id, ExamPaper.owner_id,
                   QuestionBankItem.owner_id, QuizAttempt.user_id, UserRLState.user_id):
        await db.execute(delete(column.class_).where(column == uid))

    async def after() -> None:
        await semantic_cache.invalidate_owner(str(uid))
    return after


consumer = Consumer("study", lambda: coredb.async_session(), ProcessedEvent, FailedEvent, {USER_DELETED: user_deleted})

if __name__ == "__main__":
    command(relay, consumer)
