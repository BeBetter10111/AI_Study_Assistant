"""Database and object storage of the document index (synchronous: used by the Celery worker and in threads)."""
import asyncio
from functools import lru_cache
from pathlib import Path

from asa_common.schema import ensure_schema
from minio import Minio
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import settings

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"

minio_client = Minio(
    settings.minio_endpoint,
    access_key=settings.minio_root_user,
    secret_key=settings.minio_root_password,
    secure=False,
)


@lru_cache(maxsize=1)
def index_engine():
    # pre_ping: a task can run for 20+ minutes; a pooled connection dropped meanwhile must not fail the task.
    return create_engine(settings.database_url.replace("+asyncpg", ""), pool_pre_ping=True)


async def _migrate() -> None:
    engine = create_async_engine(settings.database_url)
    try:
        await ensure_schema(engine, MIGRATIONS_DIR)
    finally:
        await engine.dispose()


def migrate() -> None:
    asyncio.run(_migrate())


if __name__ == "__main__":
    migrate()
