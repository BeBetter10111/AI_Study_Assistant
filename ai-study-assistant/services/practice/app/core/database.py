from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import settings

# pool_pre_ping: after a Postgres restart every pooled connection is dead; test each one before use and replace it
# instead of failing the request with "connection is closed". pool_recycle bounds the age of idle connections.
engine = create_async_engine(settings.database_url, echo=False, pool_pre_ping=True, pool_recycle=1800)
async_session = async_sessionmaker(engine, expire_on_commit=False)

_sync_engine = None


def sync_engine():
    """For code that runs outside the event loop: the judging worker, the authoring thread, scripts."""
    global _sync_engine
    if _sync_engine is None:
        _sync_engine = create_engine(settings.database_url.replace("+asyncpg", ""), pool_pre_ping=True)
    return _sync_engine
