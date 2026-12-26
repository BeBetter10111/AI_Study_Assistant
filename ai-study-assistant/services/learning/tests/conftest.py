import os

# Refused at once instead of waiting for the names of the Compose services to be looked up.
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:1/0")
os.environ.setdefault("OLLAMA_BASE_URL", "http://127.0.0.1:1")
os.environ.setdefault("LEARNING_TOKEN", "test-learning-token")

import httpx  # noqa: E402
import pytest  # noqa: E402
from asa_common.internal import identity, study  # noqa: E402
from asa_common.testing import FakeIdentity, gateway_client  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402


@pytest.fixture
def accounts():
    """The identity service of ``app_client``."""
    return FakeIdentity()


@pytest.fixture
def recent_questions():
    """What the study service answers: user id -> questions."""
    return {}


@pytest.fixture
async def app_client(monkeypatch, accounts, recent_questions):
    """The service on in-memory SQLite, with in-memory neighbours: no Docker needed."""
    import app.core.database as coredb
    from app.events import consumer
    from app.main import app
    from app.models import Base
    from app.school import jobs

    coredb.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    coredb.async_session = async_sessionmaker(coredb.engine, expire_on_commit=False)
    async with coredb.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # In-memory SQLite has ONE connection for every session: a background job closing its session would roll back
    # what a request has not committed yet. Handing in a test starts the advice job, so here it only runs when a
    # test asks for it (tests/test_school_advice.py). Postgres gives each session its own connection.
    monkeypatch.setattr(jobs, "submit_advice", lambda: None)

    async def deliver(kind, payload):
        async with coredb.async_session() as db:
            after = await consumer.handlers[kind](db, payload)
            await db.commit()
        if after:
            await after()
    accounts.on_event = deliver
    study.transport = httpx.MockTransport(lambda request: httpx.Response(
        200, json={"questions": recent_questions.get(request.url.params["user_id"], [])}))
    async with gateway_client(app, accounts) as client:
        yield client
    identity.transport = study.transport = None
    await coredb.engine.dispose()


@pytest.fixture
def no_rate_limit(monkeypatch):
    """The slowapi counter is process-wide (in memory when Redis is absent): without this, unrelated tests that
    call the same endpoint add up and start getting 429."""
    from asa_common.rate_limiter import limiter

    monkeypatch.setattr(limiter, "enabled", False)
