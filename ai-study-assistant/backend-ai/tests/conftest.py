"""Shared fixtures for the test suite.

The heavy AI libraries (torch, vllm, outlines, qdrant-client,
sentence-transformers, langchain-text-splitters, PyMuPDF, python-docx,
python-pptx) are stubbed out before any module in `app`
is imported, because CI has no GPU and not enough time/disk space to install
these packages (see requirements-ci.txt). The test suite can still check all
of the API's real logic (auth, upload, chat, quiz, RL) because those modules only
CALL these libraries through thin functions — the real behaviour is tested separately
manually / by integration tests on an environment with a real GPU before release.
"""
import sys
import types

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def _install_stub(name: str, **attrs) -> types.ModuleType:
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    sys.modules[name] = module
    return module


def _install_heavy_stubs() -> None:
    if "torch" in sys.modules:
        return  # Already stubbed (e.g. by another test module).

    class _Cuda:
        @staticmethod
        def is_available():
            return False

    _install_stub("torch", cuda=_Cuda)

    class _LLM:
        def __init__(self, *a, **k):
            pass

        def generate(self, *a, **k):
            return []

    class _SamplingParams:
        def __init__(self, *a, **k):
            pass

    _install_stub("vllm", LLM=_LLM, SamplingParams=_SamplingParams)

    class _OutlineModels:
        @staticmethod
        def vllm(llm):
            return object()

    class _OutlineGenerate:
        @staticmethod
        def json(model, schema_class):
            def _gen(prompt, temperature=0.1):
                raise RuntimeError("stub generator — not used in tests")

            return _gen

    _install_stub("outlines", models=_OutlineModels, generate=_OutlineGenerate)

    class _QdrantClient:
        def __init__(self, *a, **k):
            pass

        def get_collections(self):
            class _R:
                collections = []

            return _R()

        def create_collection(self, *a, **k):
            pass

        def upsert(self, *a, **k):
            pass

        def search(self, *a, **k):
            return []

    qdrant_client = _install_stub("qdrant_client", QdrantClient=_QdrantClient)
    qdrant_http = _install_stub("qdrant_client.http")
    _install_stub(
        "qdrant_client.http.models",
        VectorParams=lambda *a, **k: None,
        Distance=types.SimpleNamespace(COSINE="Cosine"),
        PointStruct=lambda *a, **k: None,
        Filter=lambda *a, **k: None,
        FieldCondition=lambda *a, **k: None,
        MatchValue=lambda *a, **k: None,
        MatchAny=lambda *a, **k: None,
    )
    qdrant_client.http = qdrant_http

    class _SentenceTransformer:
        def __init__(self, *a, **k):
            pass

        def encode(self, *a, **k):
            return []

    _install_stub("sentence_transformers", SentenceTransformer=_SentenceTransformer)

    class _Splitter:
        def __init__(self, *a, **k):
            pass

        @classmethod
        def from_tiktoken_encoder(cls, *a, **k):
            return cls()

        def split_text(self, text):
            return [text]

    _install_stub("langchain_text_splitters", RecursiveCharacterTextSplitter=_Splitter)

    # Note: fitz (PyMuPDF), docx, pptx, and pytesseract are NOT stubbed here —
    # these lightweight packages (no GPU required) are installed through
    # requirements-ci.txt so tests/test_ingestion_ocr.py checks REAL extraction/OCR behavior
    # instead of mocked behavior.


_install_heavy_stubs()


@pytest.fixture(autouse=True)
def _skip_upload_readability_check(monkeypatch):
    """Most upload tests send tiny fake files (b"%PDF-1.4 ..."); the real readability check (app/rag/file_check.py,
    real PyMuPDF) is switched back on and tested in tests/test_file_check.py."""
    from app.config import settings

    monkeypatch.setattr(settings, "upload_check_readable", False)


@pytest.fixture
async def app_client(monkeypatch):
    """AsyncClient attached directly to the FastAPI app, using in-memory SQLite instead
    of real Postgres — enough to check the route/DB logic without Docker.
    """
    from httpx import ASGITransport, AsyncClient

    import app.api.dependencies as deps
    import app.core.database as coredb
    from app.models.models import Base

    test_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    test_session_maker = async_sessionmaker(test_engine, expire_on_commit=False)

    coredb.engine = test_engine
    coredb.async_session = test_session_maker
    deps.async_session = test_session_maker

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    import app.main as m
    from app.school import jobs

    # In-memory SQLite has ONE connection for every session: a background job closing its session would roll back
    # what a request has not committed yet. Handing in a test starts the advice job, so here it only runs when a
    # test asks for it (tests/test_school_advice.py). Postgres gives each session its own connection.
    monkeypatch.setattr(jobs, "submit_advice", lambda: None)

    transport = ASGITransport(app=m.app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    await test_engine.dispose()


@pytest.fixture
def no_rate_limit(monkeypatch):
    """The slowapi counter is process-wide (in memory when Redis is absent): without this, unrelated tests that
    call the same endpoint add up and start getting 429."""
    from app.api.security.rate_limiter import limiter

    monkeypatch.setattr(limiter, "enabled", False)


@pytest.fixture
async def auth_headers(app_client, no_rate_limit):
    """Bearer header of a freshly registered user (most endpoints require login)."""
    res = await app_client.post(
        "/api/auth/register",
        json={"username": "testuser", "email": "testuser@example.com", "password": "hunter22"},
    )
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


# Practice-room integration fixture (shared SQLite file between the async API and the sync worker).
from tests.practice_fixtures import practice  # noqa: E402,F401
