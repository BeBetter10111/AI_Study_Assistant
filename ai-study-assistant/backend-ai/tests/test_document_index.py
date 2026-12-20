import contextlib
import uuid
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.api.endpoints import documents
from app.config import settings
from app.core import database
from app.document_index import api, catalog, client, queue, worker
from app.document_index.contracts import COMMAND_TASK, PROBE_TASK, STATUS_TASK, Command, Event
from app.models.models import Document, DocumentIndexOutbox
from app.rag.semantic_cache import SemanticCache
from tests.test_family import _child, _parent
from tests.test_library import MATH_SAMPLE, _book, _register


def index_command(**kwargs):
    fields = {
        "job_id": uuid.uuid4(), "document_id": uuid.uuid4(), "revision": 1, "kind": "index",
        "owner_id": uuid.uuid4(), "object_key": "sample.md", "media_type": "text/markdown",
    }
    return Command(**(fields | kwargs))


def status_event(command, state, position, **kwargs):
    return Event(
        job_id=command.job_id, document_id=command.document_id, revision=command.revision,
        status=state, position=position, **kwargs,
    )


def test_queue_authenticates_payload_and_task_name(monkeypatch):
    monkeypatch.setattr(settings, "index_service_token", "test-index-secret")
    sent = []
    monkeypatch.setattr(queue.publisher, "send_task", lambda name, args, **opts: sent.append((name, args[0], opts)))
    body = index_command().model_dump(mode="json")
    queue.publish(COMMAND_TASK, body, priority=6)
    name, envelope, options = sent[0]
    assert options["queue"] == "document-index-v1" and options["priority"] == 6
    assert queue.verified_message(name, envelope) == body
    with pytest.raises(ValueError):
        queue.verified_message(STATUS_TASK, envelope)
    with pytest.raises(ValueError):
        queue.verified_message(name, {**envelope, "message": {**body, "revision": 2}})
    with pytest.raises(ValidationError):
        Command.model_validate({**body, "version": 2})


def test_catalog_rejects_late_and_duplicate_events():
    command = index_command()
    row = catalog.outbox_row(command, "ready")
    row.position = 0
    document = Document(id=command.document_id, index_revision=1, status="pending")
    db = SimpleNamespace(get=lambda model, _key, **k: row if model is DocumentIndexOutbox else document)
    with pytest.raises(ValidationError):
        status_event(command, "embedded", 1)
    assert catalog.project_event(db, status_event(command, "embedded", 2)) == command
    assert (document.status, row.state) == ("embedded", "done")
    assert catalog.project_event(db, status_event(command, "chunking", 1)) is None
    assert catalog.project_event(db, status_event(command, "failed", 2)) is None
    row.state, row.position = "ready", 0
    document.index_revision, document.status = 2, "pending"
    assert catalog.project_event(db, status_event(command, "embedded", 2)) is None
    assert document.status == "pending"


def test_delete_schedules_reconciliation_and_requires_its_ack():
    command = index_command(kind="delete", revision=2)
    row = catalog.outbox_row(command, "ready")
    row.position = 0
    db = SimpleNamespace(get=lambda model, *_a, **_k: row if model is DocumentIndexOutbox else None)
    event = status_event(command, "deleted", 2)
    catalog.project_event(db, event)
    assert row.state == "reconcile"
    catalog.project_event(db, event)
    assert row.state == "reconcile"
    catalog.project_event(db, status_event(command, "deleted", 2, reconciled=True))
    assert row.state == "done"


def test_worker_resumes_after_interrupt_and_fences_a_late_command(monkeypatch):
    command = index_command()
    deletion = index_command(kind="delete", document_id=command.document_id, revision=2)
    persisted, events, executions = [], [], []
    db = SimpleNamespace(
        scalar=lambda _query: persisted[-1] if persisted else None, add=persisted.append, commit=lambda: None,
    )
    monkeypatch.setattr(worker, "index_engine", lambda: None)
    monkeypatch.setattr(worker, "document_lock", lambda *_: contextlib.nullcontext(object()))
    monkeypatch.setattr(worker, "Session", lambda *_a, **_k: contextlib.nullcontext(db))
    monkeypatch.setattr(worker, "publish", lambda _, event: events.append(event))

    def execute(cmd):
        executions.append(cmd.kind)
        if len(executions) == 1:
            raise SystemExit("worker lost")
        return "embedded" if cmd.kind == "index" else "deleted"

    monkeypatch.setattr(worker, "_execute", execute)
    with pytest.raises(SystemExit):
        worker.process(command)
    assert persisted[0].status == "chunking"
    worker.process(command)
    worker.process(command)
    worker.process(deletion)
    worker.process(command)
    assert executions == ["index", "index", "delete"]
    assert [event["status"] for event in events] == [
        "chunking", "chunking", "embedded", "embedded", "deleted", "superseded",
    ]
    assert persisted[0].attempts == 2
    cleared = []
    monkeypatch.setattr(worker, "_clear", lambda cmd, rev: cleared.append((cmd, rev)))
    worker.process(deletion, reconcile=True)
    assert cleared == [(deletion, 2)]
    assert events[-1]["reconciled"]


def test_worker_resends_persisted_result_after_broker_returns(monkeypatch):
    command, persisted = index_command(), []
    db = SimpleNamespace(
        scalar=lambda _query: persisted[-1] if persisted else None, add=persisted.append, commit=lambda: None,
    )
    monkeypatch.setattr(worker, "index_engine", lambda: None)
    monkeypatch.setattr(worker, "document_lock", lambda *_: contextlib.nullcontext(object()))
    monkeypatch.setattr(worker, "Session", lambda *_a, **_k: contextlib.nullcontext(db))

    def offline(*_args):
        raise OSError("broker offline")

    monkeypatch.setattr(worker, "publish", offline)
    attempts = []
    monkeypatch.setattr(worker, "_execute", lambda cmd: attempts.append(cmd) or "embedded")
    worker.process(command)
    assert persisted[0].event["status"] == "embedded"
    delivered = []
    monkeypatch.setattr(worker, "publish", lambda _, event: delivered.append(event))
    worker.process(command)
    assert delivered == [persisted[0].event]
    assert attempts == [command]


async def test_private_search_requires_auth_and_returns_only_requested_revisions(monkeypatch):
    command = index_command()
    doc = str(command.document_id)
    monkeypatch.setattr(settings, "index_service_token", "test-index-secret")
    scope = []

    def retrieve(**kwargs):
        scope.append(kwargs["published"])
        return [
            {"document_id": doc, "index_revision": 0},
            {"document_id": doc, "index_revision": 1, "content": "Current passage", "page_number": 2},
            {"document_id": str(uuid.uuid4()), "index_revision": 1},
        ]

    monkeypatch.setattr(api.vector_store, "search_similar_chunks", retrieve)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://index") as http:
        payload = {"version": 1, "query": "fraction", "limit": 3, "documents": [{"document_id": doc, "revision": 1}]}
        assert (await http.post("/v1/search", json=payload)).status_code == 401
        headers = {"Authorization": "Bearer test-index-secret"}
        response = await http.post("/v1/search", json=payload, headers=headers)
        assert (await http.post("/v1/search", json={**payload, "version": 2}, headers=headers)).status_code == 422
    assert scope == [{doc: 1}]
    assert response.json()["hits"] == [
        {"document_id": doc, "index_revision": 1, "content": "Current passage", "page_number": 2},
    ]


async def test_study_filters_stale_and_unrequested_hits_after_the_service_returns(monkeypatch):
    monkeypatch.setattr(settings, "index_service_url", "http://index")
    keep, replaced, removed, denied = (str(uuid.uuid4()) for _ in range(4))
    reads = iter(({keep: 1, replaced: 2, removed: 0}, {keep: 1, replaced: 3, denied: 1}))

    async def published(*_args, **_kwargs):
        return next(reads)

    async def call(path, request):
        assert path == "/v1/search"
        assert {str(ref.document_id) for ref in request.documents} == {keep, replaced, removed}
        return {"hits": [{"document_id": doc, "index_revision": rev} for doc, rev in (
            (keep, 1), (replaced, 2), (removed, 0), (denied, 1), (keep, True),
        )]}

    monkeypatch.setattr(client, "published", published)
    monkeypatch.setattr(client, "_call", call)
    assert await client.search(uuid.uuid4(), "fraction", 5) == [{"document_id": keep, "index_revision": 1}]


async def test_cache_keys_include_remote_embedding_and_active_inference_model(monkeypatch):
    monkeypatch.setattr(settings, "index_service_url", "http://index")
    monkeypatch.setattr(settings, "llm_backend", "ollama")
    fingerprint = "embedding-v1"

    async def embed(query):
        assert query == "fraction"
        return SimpleNamespace(vector=[1, 0], fingerprint=fingerprint)

    async def get(_key):
        return 0

    monkeypatch.setattr(client, "embedding", embed)
    cache = SemanticCache(client_factory=lambda: SimpleNamespace(get=get))
    first = await cache.open("user", None, "qa", 4, "fraction")
    fingerprint = "embedding-v2"
    second = await cache.open("user", None, "qa", 4, "fraction")
    monkeypatch.setattr(settings, "ollama_model_name", "new-model")
    third = await cache.open("user", None, "qa", 4, "fraction")
    assert len({item.index_key for item in (first, second, third)}) == 3


@pytest.mark.parametrize("failure, expected", [(None, 201), ("storage", 502), ("broker", 503)])
async def test_upload_intent_and_outbox_in_public_route(app_client, auth_headers, monkeypatch, failure, expected):
    monkeypatch.setattr(settings, "index_jobs_enabled", True)
    broker, removed = [], []

    def store(*_args):
        if failure == "storage":
            raise OSError("storage offline")

    def publish(name, payload, priority):
        broker.append((name, payload, priority))
        if failure == "broker":
            raise OSError("connection lost after send")

    monkeypatch.setattr(documents, "_store_object", store)
    monkeypatch.setattr(catalog, "publish", publish)
    monkeypatch.setattr(database.minio_client, "remove_object", lambda _bucket, key: removed.append(key))
    response = await app_client.post(
        "/api/documents/upload", headers=auth_headers,
        files={"file": (MATH_SAMPLE.name, MATH_SAMPLE.read_bytes(), "text/markdown")},
    )
    assert response.status_code == expected, response.text
    await catalog.dispatch_once()
    async with database.async_session() as db:
        row = (await db.scalars(select(DocumentIndexOutbox))).one()
        document = await db.get(Document, row.document_id)
    command = Command.model_validate(row.command)
    if failure:
        assert (row.state, document.status, document.index_revision) == ("discarded", "failed", 2)
        assert removed == [command.object_key]
        assert [name for name, _, _ in broker] == ([PROBE_TASK] if failure == "broker" else [])
    else:
        assert (row.state, document.status, document.index_revision) == ("ready", "pending", 1)
        assert [name for name, _, _ in broker] == [PROBE_TASK, COMMAND_TASK]
        assert broker[-1][1] == row.command and broker[-1][2] == 6


async def test_old_shared_textbooks_and_direct_ids_obey_current_catalog_scope(app_client, no_rate_limit):
    _, admin_id = await _register(app_client, "indexadmin", admin=True)
    matching = await _book(admin_id, 6)
    shared = await _book(admin_id, 6, None)
    other = await _book(admin_id, 6, "chan_troi")
    primary, primary_id = await _register(app_client, "indexprimary", grade=4)
    learner, learner_id = await _register(app_client, "indexlearner", grade=6, series="ket_noi")
    _, adult_id = await _register(app_client, "indexadult")
    assert await client.published(uuid.UUID(primary_id)) == {}
    assert await client.published(uuid.UUID(adult_id), matching) == {}
    assert await client.published(uuid.UUID(learner_id), other) == {}
    assert await client.published(uuid.UUID(learner_id)) == {matching: 0, shared: 0}
    assert (await app_client.patch(
        "/api/auth/me", headers=learner, json={"textbook_series": "chan_troi"},
    )).status_code == 200
    assert await client.published(uuid.UUID(learner_id)) == {other: 0, shared: 0}
    assert (await app_client.get(f"/api/documents/{matching}/file", headers=primary)).status_code == 404


async def test_parent_scope_and_running_delete_keep_catalog_and_index_consistent(app_client, no_rate_limit, monkeypatch):
    monkeypatch.setattr(settings, "index_jobs_enabled", True)
    monkeypatch.setattr(settings, "index_service_url", "http://index")
    parent = await _parent(app_client, "indexparent")
    child = await _child(app_client, parent)
    parent_id = (await app_client.get("/api/auth/me", headers=parent)).json()["id"]
    owner_id = uuid.UUID(child["id"])
    async with database.async_session() as db:
        queued = Document(owner_id=owner_id, filename="queued.md", status="pending", index_revision=1)
        running = Document(
            owner_id=owner_id, filename="running.md", status="chunking", index_revision=1, storage_path="running.md",
        )
        done = Document(owner_id=owner_id, filename="done.md", status="embedded", index_revision=1)
        db.add_all([queued, running, done])
        await db.commit()
    assert await client.published(uuid.UUID(parent_id)) == {str(done.id): 1}
    assert await client.published(uuid.UUID(parent_id), policy="owner") == {}
    assert (await app_client.delete(f"/api/documents/{running.id}", headers=parent)).status_code == 404

    signed_in = await app_client.post(f"/api/family/children/{child['id']}/session", headers=parent)
    headers = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}
    assert (await app_client.delete(f"/api/documents/{queued.id}", headers=headers)).status_code == 409

    async def down():
        raise client.IndexUnavailable()

    async def up():
        return None

    monkeypatch.setattr(client, "check_available", down)
    assert (await app_client.delete(f"/api/documents/{running.id}", headers=headers)).status_code == 502
    monkeypatch.setattr(client, "check_available", up)
    assert (await app_client.delete(f"/api/documents/{running.id}", headers=headers)).status_code == 204
    assert (await app_client.get(f"/api/documents/{running.id}/status", headers=headers)).status_code == 404
    async with database.async_session() as db:
        row = (await db.scalars(select(DocumentIndexOutbox))).one()
    command = Command.model_validate(row.command)
    assert (command.kind, command.revision, row.remove_original) == ("delete", 2, True)
