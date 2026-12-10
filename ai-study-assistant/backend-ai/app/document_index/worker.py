import logging
import sys
from contextlib import contextmanager
from datetime import timedelta, timezone

from billiard.exceptions import SoftTimeLimitExceeded
from minio.error import S3Error
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.document_index.catalog import utcnow
from app.document_index.contracts import (
    COMMAND_TASK,
    POSITION,
    PROBE_TASK,
    RECONCILE_TASK,
    STATUS_TASK,
    Command,
    Event,
    Status,
)
from app.document_index.pipeline import extract_chunks
from app.document_index.queue import publish, verified_message, worker_app
from app.document_index.state import Job, index_engine, migrate
from app.rag import knowledge_graph
from app.rag.file_check import UnreadableDocument
from app.rag.vector_store import vector_store
from app.worker.tasks import failure_reason

logger = logging.getLogger(__name__)
app = worker_app("document_index")
MAX_ATTEMPTS = 4


@contextmanager
def document_lock(engine, document_id):
    """Serialize writes across workers, including retries and cleanup of earlier revisions."""
    with engine.connect() as conn:
        if conn.dialect.name != "postgresql":
            yield conn
            return
        key = {"key": int.from_bytes(document_id.bytes[-8:], "big", signed=True)}
        acquired = conn.scalar(text("SELECT pg_try_advisory_lock(:key)"), key)
        conn.commit()
        try:
            yield conn if acquired else None
        finally:
            if acquired:
                try:
                    conn.execute(text("SELECT pg_advisory_unlock(:key)"), key)
                    conn.commit()
                except Exception:
                    conn.invalidate()
                    raise


def _send(event: dict | None) -> None:
    if event is None:
        return
    try:
        publish(STATUS_TASK, event)
    except Exception as exc:
        logger.warning("Status publication pending for job %s (%s)", event["job_id"], type(exc).__name__)


def _record(db: Session, job: Job, command: Command, status: Status, error: str | None = None) -> None:
    job.status = status
    job.event = Event(
        job_id=command.job_id, document_id=command.document_id, revision=command.revision,
        status=status, position=POSITION[status], error=error,
    ).model_dump(mode="json")
    db.commit()
    logger.info("Index job %s document %s revision %s: %s", command.job_id, command.document_id, command.revision, status)
    _send(job.event)


def _clear(command: Command, through_revision: int) -> None:
    document_id = str(command.document_id)
    vector_store.delete_document(document_id, through_revision=through_revision)
    knowledge_graph.delete_document_graph(document_id, through_revision)


def _execute(command: Command) -> Status:
    if command.kind == "delete":
        _clear(command, command.revision)
        return "deleted"
    meta = command.library.model_dump() if command.library else None
    chunks = extract_chunks(command.object_key, command.media_type, meta)
    _clear(command, command.revision)
    document_id, owner_id = str(command.document_id), str(command.owner_id)
    if not vector_store.upsert_chunks(chunks, document_id, owner_id=owner_id, index_revision=command.revision):
        raise ValueError("No valid chunks created after processing the document.")
    knowledge_graph.build_and_store(chunks, document_id, owner_id, index_revision=command.revision)
    return "embedded"


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, (UnreadableDocument, ValueError)):
        return False
    if isinstance(exc, S3Error):
        return exc.code not in ("NoSuchKey", "NoSuchBucket", "AccessDenied")
    return True


def process(command: Command, *, reconcile: bool = False) -> None:
    with document_lock(index_engine(), command.document_id) as conn:
        if conn is None:
            return  # Study will redeliver until it receives a terminal event.
        with Session(conn, expire_on_commit=False) as db:
            latest = db.scalar(
                select(Job).where(Job.document_id == command.document_id).order_by(Job.revision.desc()).limit(1)
            )
            if latest is not None and latest.revision > command.revision:
                _send(Event(
                    job_id=command.job_id, document_id=command.document_id, revision=command.revision,
                    status="superseded", position=2, reconciled=reconcile,
                ).model_dump(mode="json"))
                return
            job = latest if latest is not None and latest.revision == command.revision else None
            if reconcile:
                if job is not None and job.id == command.job_id and job.status in ("deleted", "failed"):
                    _clear(command, command.revision)
                    _send({**job.event, "reconciled": True})
                return
            if job is None:
                job = Job(
                    id=command.job_id, document_id=command.document_id, revision=command.revision,
                    command=command.model_dump(mode="json"), status="pending", attempts=0,
                )
                db.add(job)
                db.commit()
            if job.id != command.job_id or job.command != command.model_dump(mode="json"):
                logger.error("Conflicting command for document %s revision %s", command.document_id, command.revision)
                return
            if job.status in ("embedded", "deleted", "failed"):
                _send(job.event)
                return
            retry_at = job.retry_at
            if retry_at is not None and retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            if retry_at is not None and retry_at > utcnow():
                _send(job.event)
                return
            if job.attempts >= MAX_ATTEMPTS and command.kind == "index":
                _record(db, job, command, "failed", "Indexing was interrupted. Please upload the document again.")
                return

            job.attempts += 1
            job.retry_at = None
            if command.kind == "index":
                _record(db, job, command, "chunking")
            else:
                db.commit()
            try:
                outcome = _execute(command)
            except Exception as exc:
                logger.warning(
                    "Index job %s document %s revision %s attempt %s failed (%s)",
                    command.job_id, command.document_id, command.revision, job.attempts, type(exc).__name__,
                )
                if command.kind == "delete" or (job.attempts < MAX_ATTEMPTS and _retryable(exc)):
                    job.retry_at = utcnow() + timedelta(seconds=min(900, 15 * 2 ** min(job.attempts, 6)))
                    db.commit()
                    return
                message = (failure_reason(TimeoutError()) if isinstance(exc, SoftTimeLimitExceeded)
                           else failure_reason(exc))
                _record(db, job, command, "failed", message)
                return
            _record(db, job, command, outcome)


@app.task(
    name=COMMAND_TASK, soft_time_limit=settings.index_soft_timeout_s, time_limit=settings.index_hard_timeout_s,
)
def consume_command(envelope: dict) -> None:
    process(Command.model_validate(verified_message(COMMAND_TASK, envelope)))


@app.task(
    name=RECONCILE_TASK, soft_time_limit=settings.index_soft_timeout_s, time_limit=settings.index_hard_timeout_s,
)
def reconcile_command(envelope: dict) -> None:
    message = verified_message(RECONCILE_TASK, envelope)
    try:
        process(Command.model_validate(message), reconcile=True)
    except Exception as exc:
        logger.warning("Cleanup pending for job %s (%s)", message.get("job_id"), type(exc).__name__)


@app.task(name=PROBE_TASK)
def probe(envelope: dict) -> None:
    """Verify broker acceptance without authorizing an indexing attempt."""
    verified_message(PROBE_TASK, envelope)


if __name__ == "__main__":
    migrate()
    app.worker_main(sys.argv[1:])
