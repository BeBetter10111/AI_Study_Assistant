import uuid
from datetime import datetime, timezone

from asa_common.events import event_tables
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UserRLState(Base):
    """Persistent per-user RL state — replaces the in-memory dict.

    Each user has exactly one row, upserted after every quiz submission.
    This is the ground truth; Redis is the fast cache on top.
    """

    __tablename__ = "user_rl_states"

    user_id = Column(UUID(as_uuid=True), primary_key=True, nullable=False)
    difficulty_index = Column(Integer, default=0, nullable=False)
    # Reward history (list of floats) stored as JSON text
    reward_history_json = Column(Text, default="[]", nullable=False)
    # Answers given since the level last changed
    answers_at_level = Column(Integer, default=0, server_default="0", nullable=False)
    # Thompson-sampling belief about the learner's ability, JSON [mean, variance] (app/rl/bandit.py); NULL = prior
    ability_json = Column(Text, nullable=True)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class Document(Base):
    __tablename__ = "documents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id = Column(UUID(as_uuid=True), nullable=True)
    filename = Column(String(512), nullable=False)
    mime_type = Column(String(128))
    status = Column(String(32), default="pending", nullable=False)
    storage_path = Column(String(512))
    # Original file size in bytes, used to calculate each user's storage quota. NULL for documents uploaded before this column
    # (counted as 0 bytes when calculating the total).
    size_bytes = Column(BigInteger, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    # Why processing failed, in words for the uploader (set by the worker with status "failed", cleared on a retry).
    error_message = Column(String(500), nullable=True)
    # Shared textbook library (app/kids/library.py): uploaded by an admin, readable by every learner of the grade.
    is_library = Column(Boolean, nullable=False, default=False, server_default="false")
    grade_level = Column(SmallInteger, nullable=True)
    subject = Column(String(32), nullable=True)
    textbook_series = Column(String(32), nullable=True)
    index_revision = Column(Integer, nullable=False, default=0, server_default="0")

    quiz_attempts = relationship("QuizAttempt", back_populates="document")


class DocumentIndexOutbox(Base):
    __tablename__ = "document_index_outbox"

    job_id = Column(UUID(as_uuid=True), primary_key=True)
    document_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    command = Column(JSON, nullable=False)
    state = Column(String(16), nullable=False)
    position = Column(Integer, nullable=False, default=0, server_default="0")
    due_at = Column(DateTime(timezone=True), nullable=False, index=True)
    remove_original = Column(Boolean, nullable=False, default=False, server_default="false")


class QuizAttempt(Base):
    __tablename__ = "quiz_attempts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=True)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=True)
    quiz_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    is_correct = Column(Boolean, nullable=False)
    response_time_s = Column(Float, nullable=False)
    hints_used = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    document = relationship("Document", back_populates="quiz_attempts")


class Conversation(Base):
    """A Q&A conversation. Only shown in the list once it has at least one message."""

    __tablename__ = "conversations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id = Column(UUID(as_uuid=True),
                      nullable=False, index=True)
    title = Column(String(200), nullable=False, default="")
    # Document scope at creation time (NULL = all documents). Deleting a document sets this to NULL; the conversation remains.
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), onupdate=_utcnow)

    messages = relationship("ChatMessage", back_populates="conversation",
                            cascade="all, delete-orphan", passive_deletes=True,
                            order_by="ChatMessage.created_at")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id = Column(UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"),
                             nullable=False, index=True)
    role = Column(String(16), nullable=False)          # "user" | "assistant"
    content = Column(Text, nullable=False)
    citations_json = Column(Text, nullable=True)       # JSON text (same format as UserRLState.reward_history_json).
    intent = Column(String(32), nullable=True)
    cached = Column(Boolean, nullable=False, default=False)
    # created_at is assigned by the application (microsecond precision) to keep message ordering stable.
    created_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now())

    conversation = relationship("Conversation", back_populates="messages")


class Exam(Base):
    """Exam generated from a syllabus (student exam-prep mode). The answer key stays on the server."""

    __tablename__ = "exams"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    title = Column(String(200), nullable=False, default="")
    syllabus = Column(Text, nullable=False, default="")
    num_questions = Column(Integer, nullable=False, default=0)
    duration_min = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ExamQuestion(Base):
    __tablename__ = "exam_questions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    exam_id = Column(UUID(as_uuid=True), ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)
    idx = Column(Integer, nullable=False)
    topic = Column(String(255), nullable=False, default="")
    question = Column(Text, nullable=False)
    options_json = Column(Text, nullable=False, default="[]")
    correct_index = Column(Integer, nullable=False)
    explanation = Column(Text, nullable=False, default="")


class ExamAttempt(Base):
    __tablename__ = "exam_attempts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    exam_id = Column(UUID(as_uuid=True), ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)
    owner_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    answers_json = Column(Text, nullable=False, default="[]")
    correct = Column(Integer, nullable=False, default=0)
    total = Column(Integer, nullable=False, default=0)
    score = Column(Float, nullable=False, default=0.0)          # percent 0..100
    per_topic_json = Column(Text, nullable=False, default="{}")  # {topic: {"correct": c, "total": n}}
    duration_s = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class QuestionBankItem(Base):
    """Lecturer question bank: MCQ / short answer / essay with answer key and grading rubric."""

    __tablename__ = "question_bank_items"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    topic = Column(String(255), nullable=False, default="")
    qtype = Column(String(16), nullable=False, default="mcq")          # mcq | short_answer | essay
    difficulty = Column(String(8), nullable=False, default="medium")   # easy | medium | hard
    question = Column(Text, nullable=False)
    options_json = Column(Text, nullable=True)
    correct_index = Column(Integer, nullable=True)
    answer_key = Column(Text, nullable=False, default="")
    rubric_json = Column(Text, nullable=True)
    explanation = Column(Text, nullable=False, default="")
    source_ref = Column(String(255), nullable=True)
    status = Column(String(16), nullable=False, default="draft")       # draft | approved
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now())


class ExamPaper(Base):
    """A composed exam paper (snapshot of bank items so later edits do not change an issued paper)."""

    __tablename__ = "exam_papers"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    title = Column(String(200), nullable=False, default="")
    snapshot_json = Column(Text, nullable=False, default="{}")
    total_points = Column(Float, nullable=False, default=0.0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


EventOutbox, ProcessedEvent, FailedEvent = event_tables(Base)
