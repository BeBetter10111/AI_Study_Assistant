from functools import lru_cache

from sqlalchemy import JSON, DateTime, Integer, String, UniqueConstraint, Uuid, create_engine
from sqlalchemy.orm import declarative_base, mapped_column

from app.config import settings

Base = declarative_base()


class Job(Base):
    __tablename__ = "index_jobs"
    __table_args__ = (UniqueConstraint("document_id", "revision", name="uq_index_document_revision"),)

    id = mapped_column(Uuid, primary_key=True)
    document_id = mapped_column(Uuid, nullable=False)
    revision = mapped_column(Integer, nullable=False)
    command = mapped_column(JSON, nullable=False)
    event = mapped_column(JSON, nullable=True)
    status = mapped_column(String(16), nullable=False)
    attempts = mapped_column(Integer, nullable=False)
    retry_at = mapped_column(DateTime(timezone=True))


@lru_cache(maxsize=1)
def index_engine():
    if not settings.index_database_url:
        raise RuntimeError("INDEX_DATABASE_URL must identify the document index database role")
    return create_engine(settings.index_database_url.replace("+asyncpg", ""), pool_pre_ping=True)


def migrate() -> None:
    from sqlalchemy import text

    with index_engine().begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(154128704)"))
        Base.metadata.create_all(conn)


if __name__ == "__main__":
    migrate()
