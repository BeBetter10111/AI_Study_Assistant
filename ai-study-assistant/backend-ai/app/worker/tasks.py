import logging
import os
import tempfile

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import settings
from app.core.database import minio_client
from app.models.models import Document
from app.rag import ingestion
from app.rag.file_check import UnreadableDocument
from app.rag.semantic_cache import invalidate_owner_sync
from app.rag.vector_store import vector_store
from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)

# Celery worker is synchronous — use a separate sync SQLAlchemy engine.
# Lazy-init to avoid import-time side effects (no driver needed until first task).
_sync_engine = None


def _get_sync_engine():
    global _sync_engine
    if _sync_engine is None:
        # pre_ping: a task can run for 20+ minutes; a pooled connection dropped meanwhile must not fail the task.
        _sync_engine = create_engine(settings.database_url.replace("+asyncpg", ""), pool_pre_ping=True)
    return _sync_engine


def _document_status(document_id: str) -> str | None:
    """Current status, or None when the document no longer exists."""
    with Session(_get_sync_engine()) as session:
        document = session.get(Document, document_id)
        return None if document is None else (document.status or "pending")


def _update_document_status(document_id: str, status: str, error: str | None = None) -> None:
    """Set the status; ``error`` is kept only with "failed" (a retry or success clears the old reason)."""
    with Session(_get_sync_engine()) as session:
        document = session.get(Document, document_id)
        if document is None:
            logger.warning(f"Document {document_id} not found to update status.")
            return
        document.status = status
        document.error_message = (error[:500] if error else None) if status == "failed" else None
        session.commit()


def failure_reason(exc: BaseException) -> str:
    """Why processing failed, in words for the uploader (shown on the document list and the admin library page)."""
    if isinstance(exc, UnreadableDocument):
        return str(exc)
    name = type(exc).__name__
    text = str(exc)
    if isinstance(exc, ValueError) and "No valid chunks" in text:
        return ("No text could be extracted: the file is empty, damaged, or only has images that OCR could not "
                "read.")
    if "Unsupported file format" in text:
        return "This file format is not supported."
    if "timed out" in text.lower() or "Timeout" in name:
        return "A service timed out while indexing the document (the server was busy). Please upload it again."
    if name == "OperationalError":
        return "The database connection dropped while processing. Please upload the document again."
    if name in ("S3Error", "NoSuchKey") or "NoSuchKey" in text:
        return "The stored file could not be found. Please upload the document again."
    return f"Processing failed ({name}). Please upload the document again; if it keeps failing, contact support."


@celery_app.task(name="task_process_document", bind=True, max_retries=3)
def task_process_document(
    self, document_id: str, storage_path: str, mime_type: str, owner_id: str = "",
    library_meta: dict | None = None,
):
    """Extract, chunk, embed and index one document.

    ``library_meta`` ({"grade", "subject", "series"}) marks a shared textbook (app/kids/library.py): every chunk
    gets the library payload and, when detected, the lesson ("Bài 12. ...") it belongs to.
    """
    # Skip stale messages: the document was deleted while queued, or a duplicate delivery of a finished job.
    current = _document_status(document_id)
    if current is None:
        logger.info("Document %s no longer exists — skipping queued processing.", document_id)
        return
    if current == "embedded":
        logger.info("Document %s is already embedded — skipping duplicate processing.", document_id)
        return

    _update_document_status(document_id, "chunking")

    suffix = os.path.splitext(storage_path)[1]
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp_file:
            tmp_path = tmp_file.name

        minio_client.fget_object(settings.minio_bucket, storage_path, tmp_path)

        # Structured ingestion — returns List[ChunkData]
        chunks = ingestion.extract_and_chunk(tmp_path, mime_type)
        if not chunks:
            raise ValueError("No valid chunks created after processing the document.")

        if library_meta:
            from app.kids import library

            chunks = library.tag_lessons(chunks)
            payload = library.payload_for(
                library_meta["grade"], library_meta["subject"], library_meta.get("series"),
            )
            for chunk in chunks:
                chunk.extra.update(payload)

        # Pass owner_id so every Qdrant point carries the owner for access-control filtering.
        vector_store.upsert_chunks(chunks, document_id, owner_id=owner_id or None)

        # GraphRAG: extract concept relations after vectors are stored (fail-open inside).
        try:
            from app.rag import knowledge_graph

            kg_stats = knowledge_graph.build_and_store(chunks, document_id, owner_id or "")
            if kg_stats.get("nodes"):
                logger.info(
                    "Document %s knowledge graph: %s nodes, %s edges",
                    document_id, kg_stats.get("nodes"), kg_stats.get("edges"),
                )
        except Exception as kg_exc:  # noqa: BLE001
            logger.warning("Knowledge-graph build skipped for %s: %s", document_id, kg_exc)

        invalidate_owner_sync(owner_id)
        if library_meta:  # every learner of that grade may now get different answers
            from app.kids.library import CACHE_OWNER

            invalidate_owner_sync(CACHE_OWNER)
        _update_document_status(document_id, "embedded")
        logger.info(
            f"Document {document_id} processed successfully: {len(chunks)} chunks "
            f"(includes per-segment summary chunks)."
        )

    except Exception as exc:
        logger.exception(f"Error processing document {document_id}: {exc}")
        _update_document_status(document_id, "failed", failure_reason(exc))
        raise
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)
