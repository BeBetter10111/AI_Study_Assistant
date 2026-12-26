"""Study API upload intents, command outbox and catalog status projection."""

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone

from asa_common.index_contracts import (
    COMMAND_TASK,
    PROBE_TASK,
    RECONCILE_TASK,
    Command,
    Event,
    LibraryMetadata,
)
from asa_common.index_queue import PRIORITY_LIBRARY, PRIORITY_PERSONAL, publish
from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, select, update

from app.config import settings
from app.core import database
from app.kids.library import CACHE_OWNER
from app.models import Conversation, Document, DocumentIndexOutbox, QuizAttempt
from app.rag.semantic_cache import invalidate_owner_sync

logger = logging.getLogger(__name__)
INTENT_TIMEOUT = timedelta(hours=1)
RESEND_AFTER = timedelta(minutes=2)
CLEANUP_RETRY = timedelta(minutes=5)


def utcnow():
    return datetime.now(timezone.utc)


def outbox_row(command: Command, state: str, *, remove_original: bool = False) -> DocumentIndexOutbox:
    due = utcnow() + INTENT_TIMEOUT if state == "uploading" else utcnow()
    return DocumentIndexOutbox(
        job_id=command.job_id, document_id=command.document_id, command=command.model_dump(mode="json"),
        state=state, due_at=due, remove_original=remove_original,
    )


def priority(command: Command) -> int:
    return PRIORITY_LIBRARY if command.library or command.kind == "delete" else PRIORITY_PERSONAL


def discard_upload(row: DocumentIndexOutbox, document: Document | None) -> None:
    row.state = "discarded"
    row.remove_original = True
    row.due_at = utcnow()
    if document is not None and document.index_revision == row.command["revision"]:
        document.index_revision += 1
        document.storage_path = None
        document.status = "failed"


async def complete_upload(db, document, extension, library_meta, store) -> dict:
    document.id = uuid.uuid4()
    document.index_revision = 1
    command = Command(
        job_id=uuid.uuid4(), document_id=document.id, revision=1, kind="index", owner_id=document.owner_id,
        object_key=f"{document.id}{extension}", media_type=document.mime_type, library=library_meta,
    )
    db.add_all([document, outbox_row(command, "uploading")])
    await db.commit()

    row = await db.get(DocumentIndexOutbox, command.job_id, with_for_update=True)
    if row.state != "uploading":
        raise HTTPException(503, "The upload expired. Please try again.")
    document = await db.get(Document, command.document_id, with_for_update=True)
    if document is None:
        discard_upload(row, None)
        await db.commit()
        raise HTTPException(503, "The upload expired. Please try again.")
    try:
        await run_in_threadpool(store, command.object_key)
    except Exception as exc:
        discard_upload(row, document)
        await db.commit()
        raise HTTPException(502, f"Can not upload file {document.filename}: {exc}") from exc

    # The broker acknowledgement can be ambiguous. A probe is inert, even if delivered after a 503.
    # Only the committed ready row can produce an executable command.
    try:
        await run_in_threadpool(publish, PROBE_TASK, {"job_id": str(command.job_id)}, priority(command))
    except Exception as exc:
        logger.warning("Could not enqueue document %s job %s (%s)", document.id, command.job_id, type(exc).__name__)
        discard_upload(row, document)
        await db.commit()
        raise HTTPException(
            503, "The document was saved but the processing queue is unavailable. Please try again later.",
        ) from exc

    document.storage_path = command.object_key
    row.state = "ready"
    row.due_at = utcnow()
    await db.commit()
    logger.info("Accepted document %s index job %s revision %s", command.document_id, command.job_id, command.revision)
    return {"document_id": str(document.id), "status": "pending"}


async def remove(db, document: Document) -> None:
    """Take a document out of the catalog and queue the removal of its vectors, graph and original (caller commits)."""
    metadata = None
    if document.is_library and document.grade_level and document.subject:
        metadata = LibraryMetadata(grade=document.grade_level, subject=document.subject, series=document.textbook_series)
    command = Command(
        job_id=uuid.uuid4(), document_id=document.id, revision=document.index_revision + 1, kind="delete",
        owner_id=document.owner_id, object_key=document.storage_path, media_type=document.mime_type, library=metadata,
    )
    db.add(outbox_row(command, "ready", remove_original=bool(document.storage_path)))
    # Keep quiz/conversation history and only remove the document link (do not depend on ON DELETE behaviour).
    for model in (QuizAttempt, Conversation):
        await db.execute(update(model).where(model.document_id == document.id).values(document_id=None))
    # A direct DELETE (not the ORM): SQLAlchemy would lazy-load relationships, which an async session does not allow.
    await db.execute(delete(Document).where(Document.id == document.id))


async def dispatch_once() -> None:
    async with database.async_session() as db:
        rows = (await db.scalars(
            select(DocumentIndexOutbox).where(
                DocumentIndexOutbox.due_at <= utcnow(),
                (DocumentIndexOutbox.state.in_(("uploading", "ready", "reconcile"))) |
                DocumentIndexOutbox.remove_original,
            ).order_by(DocumentIndexOutbox.due_at).limit(20).with_for_update(skip_locked=True)
        )).all()
        messages = []
        for row in rows:
            command = Command.model_validate(row.command)
            if row.state == "uploading":
                discard_upload(row, await db.get(Document, row.document_id, with_for_update=True))
            if row.remove_original:
                try:
                    await run_in_threadpool(
                        database.minio_client.remove_object, settings.minio_bucket, command.object_key,
                    )
                except Exception as exc:
                    row.due_at = utcnow() + CLEANUP_RETRY
                    logger.warning("Original cleanup pending for job %s (%s)", row.job_id, type(exc).__name__)
                else:
                    row.remove_original = False
            if row.state in ("ready", "reconcile"):
                row.due_at = utcnow() + (CLEANUP_RETRY if row.remove_original else RESEND_AFTER)
                task = RECONCILE_TASK if row.state == "reconcile" else COMMAND_TASK
                messages.append((task, command))
        await db.commit()

    for task, command in messages:
        try:
            await run_in_threadpool(publish, task, command.model_dump(mode="json"), priority(command))
            logger.info("Dispatched %s for document %s job %s", task, command.document_id, command.job_id)
        except Exception as exc:
            logger.warning("Dispatch pending for job %s (%s)", command.job_id, type(exc).__name__)


async def dispatch_forever() -> None:
    while True:
        try:
            await dispatch_once()
        except Exception:
            logger.exception("Document outbox dispatch failed")
        await asyncio.sleep(settings.index_publish_interval_s)


def project_event(db, event: Event) -> Command | None:
    # Event and catalog updates share one commit, including a terminal acknowledgement to the relay.
    row = db.get(DocumentIndexOutbox, event.job_id, with_for_update=True)
    if row is None or row.state not in ("ready", "reconcile"):
        return None
    command = Command.model_validate(row.command)
    if (command.document_id, command.revision) != (event.document_id, event.revision):
        return None
    if row.state == "reconcile":
        if event.reconciled:
            row.state = "failed" if event.status == "failed" else "done"
        return None
    if event.reconciled or row.position >= event.position:
        return None
    if command.kind == "delete" and event.status not in ("deleted", "failed", "superseded"):
        return None
    if command.kind == "index" and event.status == "deleted":
        return None
    row.position = event.position
    if event.position == 2:
        row.state = "failed" if event.status == "failed" else "done"
        if event.status in ("deleted", "failed"):
            row.state = "reconcile"
            row.due_at = utcnow() + CLEANUP_RETRY

    document = db.get(Document, event.document_id, with_for_update=True)
    if command.kind != "index" or document is None or document.index_revision != event.revision:
        return None
    document.status = "failed" if event.status == "superseded" else event.status
    document.error_message = event.error
    return command if event.position == 2 else None


def invalidate(command: Command) -> None:
    if command.owner_id:
        invalidate_owner_sync(str(command.owner_id))
    if command.library:
        invalidate_owner_sync(CACHE_OWNER)
