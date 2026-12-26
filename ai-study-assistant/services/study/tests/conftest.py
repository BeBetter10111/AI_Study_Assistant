import os

# Refused at once instead of waiting for the names of the Compose services to be looked up.
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:1/0")
os.environ.setdefault("OLLAMA_BASE_URL", "http://127.0.0.1:1")
os.environ.setdefault("INDEX_SERVICE_URL", "http://127.0.0.1:1")
os.environ.setdefault("INDEX_SERVICE_TOKEN", "test-index-token")
os.environ.setdefault("STUDY_TOKEN", "test-study-token")

import json  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402
from asa_common.internal import identity, learning  # noqa: E402
from asa_common.testing import FakeIdentity, gateway_client  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402


@pytest.fixture(autouse=True)
def _skip_upload_readability_check(monkeypatch):
    """Most upload tests send tiny fake files (b"%PDF-1.4 ..."); tests/test_file_check.py switches the check on."""
    from app.config import settings

    monkeypatch.setattr(settings, "upload_check_readable", False)


@pytest.fixture
def accounts():
    """The identity service of ``app_client``."""
    return FakeIdentity()


class FakeLearning:
    """The learning service: ``reply`` answers chat/start; ``asked`` keeps what it was sent."""

    def __init__(self):
        self.reply, self.asked, self.down = {"intent": None, "answer": None}, [], False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down")
        assert request.url.path == "/internal/v1/chat/start"
        self.asked.append(json.loads(request.content))
        return httpx.Response(200, json=self.reply)


@pytest.fixture
def lessons():
    return FakeLearning()


@pytest.fixture
async def app_client(accounts, lessons, tmp_path):
    """The service on SQLite, with in-memory neighbours: no Docker needed. A file, so that parallel requests have a
    connection each, as on Postgres; in memory they would share one and disturb each other."""
    import app.core.database as coredb
    from app.events import consumer
    from app.main import app
    from app.models import Base

    coredb.engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/study.db")
    coredb.async_session = async_sessionmaker(coredb.engine, expire_on_commit=False)
    async with coredb.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def deliver(kind, payload):
        if kind in consumer.handlers:
            async with coredb.async_session() as db:
                after = await consumer.handlers[kind](db, payload)
                await db.commit()
            if after:
                await after()
    accounts.on_event = deliver
    learning.transport = httpx.MockTransport(lessons)
    async with gateway_client(app, accounts) as client:
        yield client
    identity.transport = learning.transport = None
    await coredb.engine.dispose()


@pytest.fixture
def no_rate_limit(monkeypatch):
    """The slowapi counter is process-wide (in memory when Redis is absent): without this, unrelated tests that
    call the same endpoint add up and start getting 429."""
    from asa_common.rate_limiter import limiter

    monkeypatch.setattr(limiter, "enabled", False)


@pytest.fixture
def auth_headers(accounts, app_client, no_rate_limit):
    """Bearer header of a signed-in user (most endpoints require login)."""
    return accounts.headers(accounts.add("testuser", email="testuser@example.com"))
