import uuid
from datetime import datetime, timezone

from asa_common.events import event_tables
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import declarative_base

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
    # age-appropriate prompts + input/output safety checks. Grades 1–5 = primary school (cấp 1).
    grade_level     = Column(SmallInteger, nullable=True)
    # Textbook series the learner's school uses (asa_common.textbooks.SERIES); NULL = any series of their grade.
    textbook_series = Column(String(32), nullable=True)
    # Family accounts (app/family.py). A child account belongs to a parent account, signs in with an avatar +
    # PIN on a family device, and has no usable e-mail or password. NULL parent_id = an ordinary account.
    parent_id       = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    pin_hash        = Column(String(255), nullable=True)
    pin_failed      = Column(Integer, nullable=False, default=0)
    pin_locked_until = Column(DateTime(timezone=True), nullable=True)
    avatar          = Column(String(16), nullable=True)
    daily_limit_min = Column(SmallInteger, nullable=True)       # NULL / 0 = no daily limit
    # A pupil account an admin created in a primary-school class. NULL = not a class pupil.
    school_class_id = Column(UUID(as_uuid=True),
                             ForeignKey("school_classes.id", ondelete="SET NULL", use_alter=True,
                                        name="users_school_class_id_fkey"),
                             nullable=True, index=True)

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


class SchoolClass(Base):
    """A primary-school class: one teacher (unique), at most ``school_class_max_students`` pupils."""

    __tablename__ = "school_classes"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name        = Column(String(60), nullable=False)
    grade       = Column(SmallInteger, nullable=False)
    school_year = Column(String(16), nullable=False, default="")
    join_code   = Column(String(8), nullable=False, unique=True)
    teacher_id  = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, unique=True)
    created_at  = Column(DateTime(timezone=True), nullable=False, default=_utcnow)


EventOutbox, ProcessedEvent, FailedEvent = event_tables(Base)
