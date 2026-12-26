import os

# Refused at once instead of waiting for the names of the Compose services to be looked up.
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:1/0")
os.environ.setdefault("IDENTITY_TOKEN", "test-identity-token")

import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402


@pytest.fixture(autouse=True, scope="session")
def _cheap_password_hashes():
    """Real bcrypt with the minimum number of rounds: hashing took most of the suite's time."""
    from app.core.passwords import pwd_context

    pwd_context.update(bcrypt__rounds=4)


@pytest.fixture
async def app_client():
    """The service on in-memory SQLite: enough to check the route/DB logic without Docker."""
    import app.core.database as coredb
    from app.main import app
    from app.models import Base

    coredb.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    coredb.async_session = async_sessionmaker(coredb.engine, expire_on_commit=False)
    async with coredb.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    await coredb.engine.dispose()


@pytest.fixture
def no_rate_limit(monkeypatch):
    """The slowapi counter is process-wide (in memory when Redis is absent): without this, unrelated tests that
    call the same endpoint add up and start getting 429."""
    from asa_common.rate_limiter import limiter

    monkeypatch.setattr(limiter, "enabled", False)
