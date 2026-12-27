import uuid
from datetime import datetime, timezone

from asa_common.events import event_tables
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# =================================================================================================================
# Practice room: problem bank, submissions, hints, streak / badges, RL level, AI problem-generation jobs.
# JSON payloads are stored as TEXT (same convention as UserRLState.reward_history_json) so the schema stays
# portable between Postgres and the SQLite database used by the test suite.
# =================================================================================================================

class Problem(Base):
    __tablename__ = "problems"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    slug = Column(String(80), unique=True, index=True, nullable=False)
    title = Column(String(200), nullable=False)
    statement_md = Column(Text, nullable=False)
    input_format = Column(Text, nullable=False, default="")
    output_format = Column(Text, nullable=False, default="")
    constraints_md = Column(Text, nullable=False, default="")
    difficulty = Column(String(16), nullable=False, default="easy")       # easy | medium | hard
    topics = Column(String(255), nullable=False, default="")              # comma-separated tags
    time_limit_ms = Column(Integer, nullable=False, default=1000)
    memory_mb = Column(Integer, nullable=False, default=256)
    checker = Column(String(32), nullable=False, default="tokens")        # tokens | exact | float:<eps>
    # Hidden from members: used to compute expected outputs, find counterexamples and guard hints.
    reference_solution = Column(Text, nullable=False)
    # Optional `generate(rng, size) -> str` program for random small inputs (differential testing).
    generator_code = Column(Text, nullable=True)
    status = Column(String(16), nullable=False, default="draft", index=True)  # draft | published | rejected
    source = Column(String(16), nullable=False, default="manual")             # manual | ai
    review_json = Column(Text, nullable=True)  # pipeline log / reviewer notes for the club board
    created_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), onupdate=_utcnow)
    published_at = Column(DateTime(timezone=True), nullable=True)

    tests = relationship("ProblemTest", back_populates="problem", cascade="all, delete-orphan",
                         passive_deletes=True, order_by="ProblemTest.idx")


class ProblemTest(Base):
    __tablename__ = "problem_tests"
    __table_args__ = (UniqueConstraint("problem_id", "idx", name="uq_problem_tests_idx"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    problem_id = Column(UUID(as_uuid=True), ForeignKey("problems.id", ondelete="CASCADE"), nullable=False, index=True)
    idx = Column(Integer, nullable=False)
    input = Column(Text, nullable=False)
    expected_output = Column(Text, nullable=False)
    is_sample = Column(Boolean, nullable=False, default=False)
    tag = Column(String(32), nullable=False, default="basic")  # sample | basic | edge | min | max | large | random

    problem = relationship("Problem", back_populates="tests")


class Submission(Base):
    __tablename__ = "submissions"
    __table_args__ = (Index("idx_submissions_user_problem", "user_id", "problem_id", "created_at"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=False)
    problem_id = Column(UUID(as_uuid=True), ForeignKey("problems.id", ondelete="CASCADE"), nullable=False)
    language = Column(String(16), nullable=False, default="python")
    code = Column(Text, nullable=False)
    status = Column(String(16), nullable=False, default="queued")   # queued | running | done | error
    verdict = Column(String(8), nullable=True)                      # AC | WA | TLE | MLE | RE | OLE | CE | SE
    passed = Column(Integer, nullable=False, default=0)
    total = Column(Integer, nullable=False, default=0)
    time_ms = Column(Integer, nullable=True)
    memory_kb = Column(Integer, nullable=True)
    results_json = Column(Text, nullable=True)
    diagnosis_json = Column(Text, nullable=True)
    reward_json = Column(Text, nullable=True)
    # Marked by an admin as not the user's own work: never counts for streak, badges or the RL level.
    flagged = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now())
    finished_at = Column(DateTime(timezone=True), nullable=True)


class HintRequest(Base):
    __tablename__ = "hint_requests"
    __table_args__ = (UniqueConstraint("submission_id", "level", name="uq_hint_submission_level"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    submission_id = Column(UUID(as_uuid=True), ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(UUID(as_uuid=True), nullable=False)
    problem_id = Column(UUID(as_uuid=True), ForeignKey("problems.id", ondelete="CASCADE"), nullable=False)
    level = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    index_sources = Column(JSON)
    source = Column(String(16), nullable=False, default="template")  # llm | template
    created_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now())


class UserProblemSolve(Base):
    """A user's FIRST AC on a problem — the composite primary key guarantees the reward is given exactly once."""

    __tablename__ = "user_problem_solves"

    user_id = Column(UUID(as_uuid=True), primary_key=True)
    problem_id = Column(UUID(as_uuid=True), ForeignKey("problems.id", ondelete="CASCADE"), primary_key=True)
    submission_id = Column(UUID(as_uuid=True), ForeignKey("submissions.id", ondelete="SET NULL"), nullable=True)
    solved_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now())
    local_date = Column(Date, nullable=False)
    hints_used = Column(Integer, nullable=False, default=0)


class UserStreak(Base):
    __tablename__ = "user_streaks"

    user_id = Column(UUID(as_uuid=True), primary_key=True)
    current = Column(Integer, nullable=False, default=0)
    longest = Column(Integer, nullable=False, default=0)
    last_active_date = Column(Date, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), onupdate=_utcnow)


class UserPracticeLevel(Base):
    """Coding level adjusted by RL (separate from the quiz ``UserRLState``: two different skills,
    same policy ``app.rl.agent.next_index``)."""

    __tablename__ = "user_practice_levels"

    user_id = Column(UUID(as_uuid=True), primary_key=True)
    difficulty_index = Column(Integer, nullable=False, default=0)
    reward_history_json = Column(Text, nullable=False, default="[]")
    # Problems already counted as a failure signal (3 wrong attempts without AC) — counted once per problem.
    stuck_problems_json = Column(Text, nullable=False, default="[]")
    updated_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), onupdate=_utcnow)


class UserBadge(Base):
    __tablename__ = "user_badges"

    user_id = Column(UUID(as_uuid=True), primary_key=True)
    code = Column(String(48), primary_key=True)
    awarded_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now())


class ProblemGenerationJob(Base):
    __tablename__ = "problem_generation_jobs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    requested_by = Column(UUID(as_uuid=True), nullable=True)
    topic = Column(String(200), nullable=False)
    difficulty = Column(String(16), nullable=False)
    status = Column(String(16), nullable=False, default="queued")  # queued | running | succeeded | failed
    log_json = Column(Text, nullable=True)
    problem_id = Column(UUID(as_uuid=True), ForeignKey("problems.id", ondelete="SET NULL"), nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now())
    finished_at = Column(DateTime(timezone=True), nullable=True)


EventOutbox, ProcessedEvent, FailedEvent = event_tables(Base)
