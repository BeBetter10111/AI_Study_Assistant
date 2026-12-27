import uuid
from datetime import datetime, timezone

from asa_common.events import event_tables
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import declarative_base

Base = declarative_base()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class KidActivity(Base):
    """One row per child and day (local school time): what a parent sees in the family report."""

    __tablename__ = "kid_activity"

    user_id      = Column(UUID(as_uuid=True), primary_key=True)
    day          = Column(Date, primary_key=True)
    seconds      = Column(Integer, nullable=False, default=0)   # time on the kids screen (heartbeats)
    questions    = Column(Integer, nullable=False, default=0)
    hints        = Column(Integer, nullable=False, default=0)
    correct      = Column(Integer, nullable=False, default=0)
    safety       = Column(Integer, nullable=False, default=0)
    last_beat_at = Column(DateTime(timezone=True), nullable=True)


class SafetyAlert(Base):
    """A child's message caught by the safety screen. Only the category and time are kept, never the words."""

    __tablename__ = "safety_alerts"

    id         = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    child_id   = Column(UUID(as_uuid=True), nullable=False, index=True)
    category   = Column(String(32), nullable=False)
    seen       = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)


class SkillAttempt(Base):
    """One answer to a generated arithmetic sum (app/kids/worksheet.py), with the skill it trains and the diagnosed
    mistake (app/kids/mistakes.py). Drives "practise again" now and, later, review cards and the parent's skill report."""

    __tablename__ = "skill_attempts"
    __table_args__ = (Index("idx_skill_attempts_user_skill", "user_id", "skill", "created_at"),)

    id         = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id    = Column(UUID(as_uuid=True), nullable=False)
    skill      = Column(String(32), nullable=False)
    question   = Column(String(40), nullable=False)
    given      = Column(BigInteger, nullable=True)
    expected   = Column(BigInteger, nullable=False)
    is_correct = Column(Boolean, nullable=False)
    error_code = Column(String(32), nullable=True)   # NULL when correct
    source     = Column(String(16), nullable=False, default="worksheet")   # worksheet | retry | card
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)


class ClassExamAdvice(Base):
    """What a pupil should work on after a class practice test, for the teacher only (app/school/advice.py)."""

    __tablename__ = "class_exam_advice"
    __table_args__ = (
        Index("uq_class_exam_advice", "exam_id", "student_id", unique=True),
        Index("idx_class_exam_advice_pending", "created_at", postgresql_where=text("status = 'pending'")),
    )

    id         = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    exam_id    = Column(UUID(as_uuid=True), ForeignKey("class_exams.id", ondelete="CASCADE"), nullable=False)
    student_id = Column(UUID(as_uuid=True), nullable=False)
    attempt_id = Column(UUID(as_uuid=True), ForeignKey("class_exam_attempts.id", ondelete="CASCADE"), nullable=False)
    facts_json = Column(Text, nullable=False, default="{}")
    wording    = Column("text", Text, nullable=False, default="")
    source     = Column(String(8), nullable=False, default="rules")       # rules | ai
    status     = Column(String(8), nullable=False, default="pending")     # pending (the model has not written) | ready
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    seen_at    = Column(DateTime(timezone=True), nullable=True)


class EloRating(Base):
    """One Elo rating (app/kids/elo.py): a learner's ability in one topic (kind "u", key "<user id>:<skill>") or one
    question's difficulty learnt from every learner's answers (kind "i", key = the question's stable id)."""

    __tablename__ = "elo_ratings"

    kind       = Column(String(1), primary_key=True)
    key        = Column(String(96), primary_key=True)
    rating     = Column(Float, nullable=False, default=0.0)
    n          = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)


class KidReward(Base):
    """An achievement a learner earned on the kids screen (app/kids/rewards.py): N right answers in a row, N days of
    learning in a row. One row per learner and achievement, so its bonus stars are given only once."""

    __tablename__ = "kid_rewards"

    user_id   = Column(UUID(as_uuid=True), primary_key=True)
    code      = Column(String(32), primary_key=True)
    earned_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)


class Flashcard(Base):
    """A learner's review card with its Leitner state (app/kids/flashcards.py). One row per learner and front, so a
    sum met again as a mistake resets the existing card instead of duplicating it."""

    __tablename__ = "flashcards"
    __table_args__ = (
        UniqueConstraint("user_id", "front", name="uq_flashcards_user_front"),
        Index("idx_flashcards_user_due", "user_id", "due_on"),
    )

    id               = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id          = Column(UUID(as_uuid=True), nullable=False)
    kind             = Column(String(16), nullable=False, default="sum")       # sum (more kinds later: lesson cards)
    front            = Column(String(120), nullable=False)
    answer           = Column(BigInteger, nullable=True)
    skill            = Column(String(32), nullable=True)
    source           = Column(String(32), nullable=False)                      # mistake | deck:<code>
    box              = Column(SmallInteger, nullable=False, default=1)
    due_on           = Column(Date, nullable=False)
    reviews          = Column(Integer, nullable=False, default=0)
    lapses           = Column(Integer, nullable=False, default=0)
    last_reviewed_at = Column(DateTime(timezone=True), nullable=True)
    created_at       = Column(DateTime(timezone=True), nullable=False, default=_utcnow)


class DrillRun(Base):
    """One finished timed round of mental maths (nhẩm nhanh, app/kids/drill.py) on a built-in deck."""

    __tablename__ = "drill_runs"
    __table_args__ = (Index("idx_drill_runs_user_deck", "user_id", "deck"),)

    id         = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id    = Column(UUID(as_uuid=True), nullable=False)
    deck       = Column(String(32), nullable=False)
    correct    = Column(Integer, nullable=False)
    answered   = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)


class ClassExam(Base):
    """A practice test of a class: blueprint (matrix + specification) first, then the paper (app/school)."""

    __tablename__ = "class_exams"
    __table_args__ = (Index("idx_class_exams_class", "class_id", "created_at"),)

    id                = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    class_id          = Column(UUID(as_uuid=True), nullable=False)
    teacher_id        = Column(UUID(as_uuid=True), nullable=True)
    title             = Column(String(200), nullable=False, default="")
    subject           = Column(String(16), nullable=False)
    term              = Column(String(16), nullable=False)
    origin            = Column(String(8), nullable=False, default="ai")      # ai | manual
    # draft | blueprint_pending | blueprint_ready | blueprint_approved | generating | paper_ready | published
    # | closed | failed
    status            = Column(String(24), nullable=False, default="draft")
    settings_json     = Column(Text, nullable=False, default="{}")
    blueprint_json    = Column(Text, nullable=True)
    blueprint_tries   = Column(SmallInteger, nullable=False, default=0)
    reject_notes_json = Column(Text, nullable=False, default="[]")
    paper_json        = Column(Text, nullable=True)
    check_json        = Column(Text, nullable=True)
    job_error         = Column(Text, nullable=True)
    duration_min      = Column(SmallInteger, nullable=True)
    due_at            = Column(DateTime(timezone=True), nullable=True)
    created_at        = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    published_at      = Column(DateTime(timezone=True), nullable=True)


class ClassExamAttempt(Base):
    """One submitted attempt of a pupil at a class practice test, graded on the server (score 0..10)."""

    __tablename__ = "class_exam_attempts"
    __table_args__ = (Index("idx_class_exam_attempts_exam", "exam_id", "student_id"),)

    id            = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    exam_id       = Column(UUID(as_uuid=True), ForeignKey("class_exams.id", ondelete="CASCADE"), nullable=False)
    student_id    = Column(UUID(as_uuid=True), nullable=False)
    answers_json  = Column(Text, nullable=False, default="{}")
    score         = Column(Float, nullable=False, default=0.0)
    per_item_json = Column(Text, nullable=False, default="[]")
    started_at    = Column(DateTime(timezone=True), nullable=True)
    submitted_at  = Column(DateTime(timezone=True), nullable=False, default=_utcnow)


class ClassExamPaper(Base):
    """A class practice test done on paper: photos → answers read by the vision model → confirmed by the teacher.

    ``status``: reading | review | graded | returned (photo again). Only ``graded`` has an attempt.
    """

    __tablename__ = "class_exam_papers"
    __table_args__ = (
        Index("idx_class_exam_papers_exam", "exam_id", "student_id"),
        Index("uq_class_exam_papers_waiting", "exam_id", "student_id", unique=True,
              postgresql_where=text("status IN ('reading', 'review')"),
              sqlite_where=text("status IN ('reading', 'review')")),
    )

    id               = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    exam_id          = Column(UUID(as_uuid=True), ForeignKey("class_exams.id", ondelete="CASCADE"), nullable=False)
    student_id       = Column(UUID(as_uuid=True), nullable=False)
    status           = Column(String(16), nullable=False, default="reading")
    object_keys_json = Column(Text, nullable=False, default="[]")
    read_json        = Column(Text, nullable=False, default="{}")
    job_error        = Column(Text, nullable=True)
    attempt_id       = Column(UUID(as_uuid=True), ForeignKey("class_exam_attempts.id", ondelete="SET NULL"),
                              nullable=True)
    created_at       = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    reviewed_at      = Column(DateTime(timezone=True), nullable=True)


class KidProfile(Base):
    """What the learning service keeps about a learner: their stars. Made when the first star is earned."""

    __tablename__ = "kid_profiles"

    user_id = Column(UUID(as_uuid=True), primary_key=True)
    stars   = Column(Integer, nullable=False, default=0)


EventOutbox, ProcessedEvent, FailedEvent = event_tables(Base)
