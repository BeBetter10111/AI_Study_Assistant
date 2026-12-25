import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id              = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    username        = Column(String(150), unique=True, index=True, nullable=False)
    full_name       = Column(String(255), nullable=True)
    email           = Column(String(255), unique=True, index=True, nullable=False)
    phone           = Column(String(30),  index=True, nullable=True)   # not unique: a family may share one number
    hashed_password = Column(String(255), nullable=False)
    role            = Column(String(50),  nullable=False, default="Staff")
    created_at      = Column(DateTime(timezone=True), server_default=func.now())
    password_changed_at = Column(DateTime(timezone=True), nullable=True)
    # School grade 1–12 (Vietnamese GDPT). NULL = adult learner. Any value turns on child mode in chat:
    # age-appropriate prompts + input/output safety checks (app/kids). Grades 1–5 = primary school (cấp 1).
    grade_level     = Column(SmallInteger, nullable=True)
    # Textbook series the learner's school uses (app.kids.library.SERIES); NULL = any series of their grade.
    textbook_series = Column(String(32), nullable=True)
    # Family accounts (app/kids/family.py). A child account belongs to a parent account, signs in with an avatar +
    # PIN on a family device, and has no usable e-mail or password. NULL parent_id = an ordinary account.
    parent_id       = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    pin_hash        = Column(String(255), nullable=True)
    pin_failed      = Column(Integer, nullable=False, default=0)
    pin_locked_until = Column(DateTime(timezone=True), nullable=True)
    avatar          = Column(String(16), nullable=True)
    daily_limit_min = Column(SmallInteger, nullable=True)       # NULL / 0 = no daily limit
    kid_stars       = Column(Integer, nullable=False, default=0)  # exercises solved correctly in the kids screen
    # A pupil account an admin created in a primary-school class (app/school). NULL = not a class pupil.
    school_class_id = Column(UUID(as_uuid=True),
                             ForeignKey("school_classes.id", ondelete="SET NULL", use_alter=True,
                                        name="users_school_class_id_fkey"),
                             nullable=True, index=True)

    documents = relationship("Document", back_populates="owner")
    quiz_attempts = relationship("QuizAttempt", back_populates="user")

    @property
    def is_child(self) -> bool:
        return self.parent_id is not None


class PasswordResetToken(Base):
    """Password-reset confirmation code (UUID sent by email).

    Only the SHA-256 of the code is stored, not the code itself: a leaked DB cannot be used to reuse a code.
    Each code is single-use and expires after PASSWORD_RESET_EXPIRE_MINUTES.
    """

    __tablename__ = "password_reset_tokens"

    id              = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id         = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
                             nullable=False, index=True)
    token_hash      = Column(String(64), nullable=False, index=True)
    expires_at      = Column(DateTime(timezone=True), nullable=False)
    verified_at     = Column(DateTime(timezone=True), nullable=True)
    used            = Column(Boolean, nullable=False, default=False)
    failed_attempts = Column(Integer, nullable=False, default=0)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())


class UserRLState(Base):
    """Persistent per-user RL state — replaces the in-memory dict.

    Each user has exactly one row, upserted after every quiz submission.
    This is the ground truth; Redis is the fast cache on top.
    """

    __tablename__ = "user_rl_states"

    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), primary_key=True, nullable=False)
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
    owner_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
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

    owner = relationship("User", back_populates="documents")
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
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=True)
    quiz_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    is_correct = Column(Boolean, nullable=False)
    response_time_s = Column(Float, nullable=False)
    hints_used = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="quiz_attempts")
    document = relationship("Document", back_populates="quiz_attempts")


class Conversation(Base):
    """A Q&A conversation. Only shown in the list once it has at least one message."""

    __tablename__ = "conversations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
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
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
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
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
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
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    problem_id = Column(UUID(as_uuid=True), ForeignKey("problems.id", ondelete="CASCADE"), nullable=False)
    level = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    index_sources = Column(JSON)
    source = Column(String(16), nullable=False, default="template")  # llm | template
    created_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now())


class UserProblemSolve(Base):
    """A user's FIRST AC on a problem — the composite primary key guarantees the reward is given exactly once."""

    __tablename__ = "user_problem_solves"

    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    problem_id = Column(UUID(as_uuid=True), ForeignKey("problems.id", ondelete="CASCADE"), primary_key=True)
    submission_id = Column(UUID(as_uuid=True), ForeignKey("submissions.id", ondelete="SET NULL"), nullable=True)
    solved_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now())
    local_date = Column(Date, nullable=False)
    hints_used = Column(Integer, nullable=False, default=0)


class UserStreak(Base):
    __tablename__ = "user_streaks"

    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    current = Column(Integer, nullable=False, default=0)
    longest = Column(Integer, nullable=False, default=0)
    last_active_date = Column(Date, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), onupdate=_utcnow)


class UserPracticeLevel(Base):
    """Coding level adjusted by RL (separate from the quiz ``UserRLState``: two different skills,
    same policy ``app.rl.agent.next_index``)."""

    __tablename__ = "user_practice_levels"

    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    difficulty_index = Column(Integer, nullable=False, default=0)
    reward_history_json = Column(Text, nullable=False, default="[]")
    # Problems already counted as a failure signal (3 wrong attempts without AC) — counted once per problem.
    stuck_problems_json = Column(Text, nullable=False, default="[]")
    updated_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now(), onupdate=_utcnow)


class UserBadge(Base):
    __tablename__ = "user_badges"

    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    code = Column(String(48), primary_key=True)
    awarded_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now())


class ProblemGenerationJob(Base):
    __tablename__ = "problem_generation_jobs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    requested_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    topic = Column(String(200), nullable=False)
    difficulty = Column(String(16), nullable=False)
    status = Column(String(16), nullable=False, default="queued")  # queued | running | succeeded | failed
    log_json = Column(Text, nullable=True)
    problem_id = Column(UUID(as_uuid=True), ForeignKey("problems.id", ondelete="SET NULL"), nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow, server_default=func.now())
    finished_at = Column(DateTime(timezone=True), nullable=True)


class KGNode(Base):
    __tablename__ = "kg_nodes"
    __table_args__ = (
        Index("idx_kg_nodes_owner_doc", "owner_id", "document_id"),
        Index("idx_kg_nodes_norm", "owner_id", "norm_name"),
    )
    index_revision = Column(Integer, nullable=False, default=0, server_default="0")

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(255), nullable=False)
    norm_name = Column(String(255), nullable=False)
    type = Column(String(64))
    chunk_indices = Column(Text, nullable=False, default="[]")


class KGEdge(Base):
    __tablename__ = "kg_edges"
    __table_args__ = (
        Index("idx_kg_edges_owner_doc", "owner_id", "document_id"),
        Index("idx_kg_edges_source", "source_id"),
        Index("idx_kg_edges_target", "target_id"),
    )
    index_revision = Column(Integer, nullable=False, default=0, server_default="0")

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    source_id = Column(UUID(as_uuid=True), ForeignKey("kg_nodes.id", ondelete="CASCADE"), nullable=False)
    target_id = Column(UUID(as_uuid=True), ForeignKey("kg_nodes.id", ondelete="CASCADE"), nullable=False)
    relation = Column(String(128), nullable=False, default="related_to")
    weight = Column(Float, nullable=False, default=1.0)
    chunk_index = Column(Integer)


class Exam(Base):
    """Exam generated from a syllabus (student exam-prep mode). The answer key stays on the server."""

    __tablename__ = "exams"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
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
    owner_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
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
    owner_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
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
    owner_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(200), nullable=False, default="")
    snapshot_json = Column(Text, nullable=False, default="{}")
    total_points = Column(Float, nullable=False, default=0.0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class KidActivity(Base):
    """One row per child and day (local school time): what a parent sees in the family report."""

    __tablename__ = "kid_activity"

    user_id      = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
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
    child_id   = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    category   = Column(String(32), nullable=False)
    seen       = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)


class SkillAttempt(Base):
    """One answer to a generated arithmetic sum (app/kids/worksheet.py), with the skill it trains and the diagnosed
    mistake (app/kids/mistakes.py). Drives "practise again" now and, later, review cards and the parent's skill report."""

    __tablename__ = "skill_attempts"
    __table_args__ = (Index("idx_skill_attempts_user_skill", "user_id", "skill", "created_at"),)

    id         = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id    = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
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
    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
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

    user_id   = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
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
    user_id          = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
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
    user_id    = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    deck       = Column(String(32), nullable=False)
    correct    = Column(Integer, nullable=False)
    answered   = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)


class SchoolClass(Base):
    """A primary-school class (app/school): one teacher (unique), at most ``school_class_max_students`` pupils."""

    __tablename__ = "school_classes"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name        = Column(String(60), nullable=False)
    grade       = Column(SmallInteger, nullable=False)
    school_year = Column(String(16), nullable=False, default="")
    join_code   = Column(String(8), nullable=False, unique=True)
    teacher_id  = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, unique=True)
    created_at  = Column(DateTime(timezone=True), nullable=False, default=_utcnow)


class ClassExam(Base):
    """A practice test of a class: blueprint (matrix + specification) first, then the paper (app/school)."""

    __tablename__ = "class_exams"
    __table_args__ = (Index("idx_class_exams_class", "class_id", "created_at"),)

    id                = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    class_id          = Column(UUID(as_uuid=True), ForeignKey("school_classes.id", ondelete="CASCADE"), nullable=False)
    teacher_id        = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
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
    student_id    = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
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
    student_id       = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    status           = Column(String(16), nullable=False, default="reading")
    object_keys_json = Column(Text, nullable=False, default="[]")
    read_json        = Column(Text, nullable=False, default="{}")
    job_error        = Column(Text, nullable=True)
    attempt_id       = Column(UUID(as_uuid=True), ForeignKey("class_exam_attempts.id", ondelete="SET NULL"),
                              nullable=True)
    created_at       = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    reviewed_at      = Column(DateTime(timezone=True), nullable=True)
