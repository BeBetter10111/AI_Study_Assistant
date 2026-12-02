"""task_process_document must skip stale queue messages (deleted document / duplicate of a finished job)."""
import pytest

from app.worker import tasks


@pytest.mark.parametrize("status", [None, "embedded"])
def test_stale_messages_are_skipped(monkeypatch, status):
    monkeypatch.setattr(tasks, "_document_status", lambda _id: status)
    touched = []
    monkeypatch.setattr(tasks, "_update_document_status", lambda *a: touched.append(a))
    monkeypatch.setattr(tasks.minio_client, "fget_object", lambda *a, **k: touched.append(a), raising=False)

    tasks.task_process_document.run("doc-1", "doc-1.pdf", "application/pdf", "owner-1")

    assert touched == []


@pytest.mark.parametrize("status", ["pending", "failed"])
def test_pending_or_failed_documents_are_processed(monkeypatch, status):
    monkeypatch.setattr(tasks, "_document_status", lambda _id: status)
    statuses = []
    monkeypatch.setattr(tasks, "_update_document_status", lambda _id, s, error=None: statuses.append((s, error)))

    def boom(*a, **k):
        raise RuntimeError("download failed")

    monkeypatch.setattr(tasks.minio_client, "fget_object", boom, raising=False)

    with pytest.raises(RuntimeError):
        tasks.task_process_document.run("doc-1", "doc-1.pdf", "application/pdf", "owner-1")

    assert [s for s, _ in statuses] == ["chunking", "failed"]
    assert statuses[-1][1].startswith("Processing failed (RuntimeError)")
