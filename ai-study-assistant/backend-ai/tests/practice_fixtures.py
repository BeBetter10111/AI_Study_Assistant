"""Fixtures for the practice-room integration tests.

The API (async, aiosqlite) and the "worker" (sync, pysqlite) SHARE one SQLite file to mimic the real flow:
the API writes the submission -> the worker judges & awards rewards -> the API reads the result. Judge = ``LocalJudgeClient`` (runs real code).
"""
import json
import types
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session

PROBLEMS_DIR = Path(__file__).resolve().parents[1] / "problems"


def load_spec(slug: str) -> dict:
    return json.loads((PROBLEMS_DIR / f"{slug}.json").read_text(encoding="utf-8"))


def _sqlite_savepoint_fix(engine):
    # pysqlite's own transaction handling breaks SAVEPOINT (session.begin_nested); documented SQLAlchemy recipe.
    @event.listens_for(engine, "connect")
    def _connect(dbapi_connection, _record):
        dbapi_connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def _begin(conn):
        conn.exec_driver_sql("BEGIN")


@pytest.fixture
async def practice(tmp_path, monkeypatch):
    from httpx import ASGITransport, AsyncClient

    import app.api.dependencies as deps
    import app.api.endpoints.practice as practice_api
    import app.core.database as coredb
    import app.practice.events as events
    import app.worker.tasks as worker_tasks
    from app.api.security.rate_limiter import limiter
    from app.models.models import Base
    from app.practice.judge_client import LocalJudgeClient, set_judge_client

    db_file = tmp_path / "practice.db"
    async_engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
    sync_engine = create_engine(f"sqlite:///{db_file}")
    _sqlite_savepoint_fix(sync_engine)
    session_maker = async_sessionmaker(async_engine, expire_on_commit=False)
    monkeypatch.setattr(coredb, "engine", async_engine)
    monkeypatch.setattr(coredb, "async_session", session_maker)
    monkeypatch.setattr(deps, "async_session", session_maker)
    monkeypatch.setattr(worker_tasks, "_sync_engine", sync_engine)
    monkeypatch.setattr(limiter, "enabled", False)
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    judge = LocalJudgeClient()
    set_judge_client(judge)
    enqueued, published = [], []
    monkeypatch.setattr(practice_api, "enqueue_judge", enqueued.append)
    monkeypatch.setattr(events, "publish", lambda user_id, event: published.append(event))

    import app.main as m

    ns = types.SimpleNamespace(enqueued=enqueued, published=published, sync_engine=sync_engine, judge=judge)

    def run_worker():
        """Judge every pending submission, like practice-worker."""
        from app.practice import judging

        results = []
        while enqueued:
            sid = enqueued.pop(0)
            with Session(sync_engine) as session:
                import uuid

                results.append(judging.judge_submission(session, uuid.UUID(sid), judge,
                                                        lambda uid, ev: published.append(ev)))
        return results

    def seed(slug: str, status: str = "published"):
        from app.practice.problem_io import materialize, save_problem

        spec = load_spec(slug)
        materialized = materialize(judge, spec)
        with Session(sync_engine) as session:
            problem = save_problem(session, spec, materialized, status=status, source="manual")
            session.commit()
            return problem.id

    async def register(username: str, admin: bool = False) -> dict:
        res = await ns.client.post("/api/auth/register", json={
            "username": username, "email": f"{username}@example.com", "password": "password123"})
        assert res.status_code == 201, res.text
        if admin:
            from app.models.models import User

            with Session(sync_engine) as session:
                user = session.query(User).filter_by(username=username).one()
                user.role = "Admin"
                session.commit()
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    ns.run_worker, ns.seed, ns.register = run_worker, seed, register
    async with AsyncClient(transport=ASGITransport(app=m.app), base_url="http://test") as client:
        ns.client = client
        yield ns

    set_judge_client(None)
    await async_engine.dispose()
    sync_engine.dispose()
