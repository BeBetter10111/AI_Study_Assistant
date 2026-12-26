"""The private API, the queue and the worker's job handling."""
import contextlib
import uuid
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from asa_common import index_queue as queue
from asa_common.index_contracts import COMMAND_TASK, STATUS_TASK, Command
from pydantic import ValidationError

from app import api, worker
from app.config import settings


def index_command(**kwargs):
    fields = {
        "job_id": uuid.uuid4(), "document_id": uuid.uuid4(), "revision": 1, "kind": "index",
        "owner_id": uuid.uuid4(), "object_key": "sample.md", "media_type": "text/markdown",
    }
    return Command(**(fields | kwargs))


def test_queue_authenticates_payload_and_task_name(monkeypatch):
    monkeypatch.setattr(settings, "index_service_token", "test-index-secret")
    sent = []
    monkeypatch.setattr(queue, "publisher", lambda: SimpleNamespace(
        send_task=lambda name, args, **opts: sent.append((name, args[0], opts))))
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


async def test_batch_embeddings(monkeypatch):
    monkeypatch.setattr(api, "embed_texts", lambda texts: np.ones((len(texts), 2)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://index") as http:
        headers = {"Authorization": f"Bearer {settings.index_service_token}"}
        response = await http.post("/v1/embeddings", json={"texts": ["a", "b"]}, headers=headers)
        assert (await http.post("/v1/embeddings", json={"texts": []}, headers=headers)).status_code == 422
        assert (await http.post("/v1/embeddings", json={"texts": ["a"]})).status_code == 401
    assert response.json()["vectors"] == [[1.0, 1.0], [1.0, 1.0]]


@pytest.mark.parametrize("error, words", [
    (ValueError("No valid chunks created"), "No text could be extracted"),
    (TimeoutError(), "timed out"),
    (RuntimeError("download failed"), "Processing failed (RuntimeError)"),
])
def test_failure_reasons_are_written_for_the_uploader(error, words):
    assert words in worker.failure_reason(error)


def test_models_are_loaded_at_startup_and_a_failure_is_harmless(monkeypatch):
    from app import api

    loaded = []
    monkeypatch.setattr(api, "embed_texts", loaded.append)
    monkeypatch.setattr(api.search_engine, "_get_reranker", lambda: None)
    api.warm_up()
    assert loaded == [["warm-up"]]

    def broken(_texts):
        raise OSError("no model")
    monkeypatch.setattr(api, "embed_texts", broken)
    api.warm_up()
