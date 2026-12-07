import functools
import logging
import mimetypes
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from minio.error import S3Error
from pydantic import BaseModel
from sqlalchemy import delete, func, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app.api.dependencies import get_current_user, get_db, is_admin
from app.api.security.rate_limiter import limiter
from app.config import settings
from app.core.concurrency import SlotTimeout, upload_slots
from app.core.database import minio_client
from app.document_index import catalog
from app.document_index import client as index_client
from app.document_index.contracts import Command, LibraryMetadata
from app.kids import library
from app.kids.family import family_member_ids
from app.models.models import Conversation, Document, KGEdge, KGNode, QuizAttempt, User
from app.rag import file_check
from app.rag.semantic_cache import semantic_cache
from app.rag.vector_store import vector_store
from app.worker.celery_app import PRIORITY_LIBRARY, PRIORITY_PERSONAL
from app.worker.tasks import task_process_document

logger = logging.getLogger(__name__)
router = APIRouter()

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".pptx", ".md"}
MAX_UPLOAD_SIZE_BYTES = 150 * 1024 * 1024  

# Magic bytes (file signatures) for allowed formats.
# Checked AFTER reading the file so we validate actual content, not just the
# client-supplied filename extension or Content-Type header.
_MAGIC_BYTES: dict[str, list[bytes]] = {
    ".pdf":  [b"%PDF"],
    ".docx": [b"PK\x03\x04"],   # ZIP-based Office Open XML
    ".pptx": [b"PK\x03\x04"],
    ".md":   [],                 # plain text — no magic bytes; extension check is enough
}


def _check_magic_bytes(extension: str, data: bytes) -> bool:
    """Return True if *data* starts with a known magic sequence for *extension*.

    For formats with no magic bytes (Markdown) this always returns True.
    """
    signatures = _MAGIC_BYTES.get(extension, [])
    if not signatures:
        return True  # no signature defined — accept
    return any(data[:len(sig)] == sig for sig in signatures)


async def _upload_size(file: UploadFile) -> int:
    """File size WITHOUT reading the content into RAM (Starlette has already spooled it to a temp file)."""
    size = getattr(file, "size", None)
    if size is not None:
        return int(size)
    file.file.seek(0, 2)
    end = file.file.tell()
    file.file.seek(0)
    return int(end)


async def _enforce_quota(db: AsyncSession, owner_id, incoming_bytes: int) -> None:
    """Per-user quota: number of documents and total size. Old documents (size_bytes NULL) count as 0 bytes.

    Library textbooks an admin uploaded are shared infrastructure and do not count against their personal quota.
    """
    count, used = (await db.execute(
        select(func.count(Document.id), func.coalesce(func.sum(Document.size_bytes), 0))
        .where(Document.owner_id == owner_id, Document.is_library.is_not(True))
    )).one()
    max_docs = settings.max_documents_per_user
    if max_docs > 0 and int(count) >= max_docs:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Document limit reached ({max_docs}). Delete some documents before uploading more.",
        )
    cap = settings.max_storage_per_user_mb * 1024 * 1024
    if cap > 0 and int(used) + incoming_bytes > cap:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Storage limit reached ({settings.max_storage_per_user_mb}MB). "
                   "Delete some documents before uploading more.",
        )


async def _readable(db: AsyncSession, user: User):
    """Which documents ``user`` may read: administrators manage everything; everyone else reads their own
    documents, those of their family (parent + children) and the shared textbook library of their grade."""
    if is_admin(user):
        return true()
    return library.readable_document_clause(user, await family_member_ids(db, user))


def _store_object(storage_path: str, fileobj, size: int, mime_type: str) -> None:
    """Write the file to MinIO (synchronous — call in a threadpool). Pass the temp file straight through without loading it all into RAM."""
    if not minio_client.bucket_exists(settings.minio_bucket):
        minio_client.make_bucket(settings.minio_bucket)
    fileobj.seek(0)
    minio_client.put_object(
        settings.minio_bucket, storage_path, fileobj, length=size, content_type=mime_type,
    )


def _library_meta(
    user: User, library_book: bool, grade_level: Optional[int], subject: Optional[str], series: Optional[str],
) -> Optional[dict]:
    """Validate the textbook fields of an upload. None = a normal personal document."""
    if not library_book:
        return None
    if not is_admin(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only administrators can add textbooks.")
    if grade_level is None or not 1 <= grade_level <= 12:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="grade_level must be 1–12.")
    if subject not in library.SUBJECTS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown subject. Choose one of: {', '.join(library.SUBJECTS)}.",
        )
    series = (series or "").strip() or library.SHARED_SERIES
    if series not in library.SERIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown textbook series. Choose one of: {', '.join(library.SERIES)}.",
        )
    return {"grade": grade_level, "subject": subject, "series": series}


@router.post("/upload", status_code=status.HTTP_201_CREATED)
@limiter.limit("20/minute")
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    # Shared textbook library (admins only): the book is searchable by every learner of that grade / series.
    library_book: bool = Form(False),
    grade_level: Optional[int] = Form(None),
    subject: Optional[str] = Form(None),
    textbook_series: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    library_meta = _library_meta(current_user, library_book, grade_level, subject, textbook_series)
    filename = file.filename or ""
    if not filename.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Filename is empty.")

    extension = os.path.splitext(filename)[1].lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f" '{extension or 'no extension'}' not supported. "
            f"Recommended: {', '.join(sorted(ALLOWED_EXTENSIONS))}.",
        )

    mime_type = file.content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"

    size = await _upload_size(file)
    if size <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File is empty.")
    if size > MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File {filename} exceeds the maximum size of {MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)}MB.",
        )

    # Security: validate actual file content via magic bytes, not just the
    # client-supplied extension/Content-Type which can be trivially spoofed.
    # The signature is only in the first few bytes, so read only the beginning of the file.
    await file.seek(0)
    header = await file.read(16)
    await file.seek(0)
    if not _check_magic_bytes(extension, header):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=(
                f"File content does not match the expected format for '{extension}'. "
                "Please upload a valid file."
            ),
        )

    # Open the file the way ingestion will: a cut-off download passes the magic-byte check but has no pages.
    if settings.upload_check_readable:
        try:
            await run_in_threadpool(file_check.check_readable, file.file, extension)
        except file_check.UnreadableDocument as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    owner_id = current_user.id
    if library_meta is None:  # textbooks are shared infrastructure, not the admin's personal storage
        await _enforce_quota(db, owner_id, size)
        await db.commit()

    try:
        async with upload_slots.slot(settings.upload_slot_wait_s):
            document = Document(
                owner_id=owner_id, filename=filename, mime_type=mime_type, status="pending", size_bytes=size,
            )
            if library_meta is not None:
                document.is_library = True
                document.grade_level = library_meta["grade"]
                document.subject = library_meta["subject"]
                document.textbook_series = library_meta["series"]
            if settings.index_jobs_enabled:
                return await catalog.complete_upload(
                    db, document, extension, library_meta,
                    lambda path: _store_object(path, file.file, size, mime_type),
                )
            db.add(document)
            await db.commit()
            await db.refresh(document)

            storage_path = f"{document.id}{extension}"
            try:
                await run_in_threadpool(_store_object, storage_path, file.file, size, mime_type)
            except Exception as exc:
                document.status = "failed"
                await db.commit()
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Can not upload file {filename}: {exc}",
                ) from exc

            document.storage_path = storage_path
            await db.commit()
    except SlotTimeout as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The server is busy handling other uploads. Please try again in a moment.",
            headers={"Retry-After": "5"},
        ) from exc

    # Pass owner_id to Celery so the worker can store it in every Qdrant point.
    # .delay() makes a synchronous network call to the Redis broker: run it in a thread pool, and
    # return a clear 503 if the broker fails (previously: 500 after the file was saved, leaving the document "pending").
    # Library textbooks get a higher priority so a backlog of large personal PDFs does not hold them up.
    try:
        await run_in_threadpool(
            functools.partial(
                task_process_document.apply_async,
                args=(str(document.id), storage_path, mime_type, str(owner_id)),
                kwargs={} if library_meta is None else {"library_meta": library_meta},
                priority=PRIORITY_PERSONAL if library_meta is None else PRIORITY_LIBRARY,
            )
        )
    except Exception as exc:
        logger.exception("Could not enqueue processing for document %s", document.id)
        document.status = "failed"
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The document was saved but the processing queue is unavailable. Please try again later.",
        ) from exc

    return {"document_id": str(document.id), "status": document.status}


@router.get("/{document_id}/status")
@limiter.limit("120/minute")
async def get_document_status(
    request: Request,
    document_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return processing status for a document owned by the calling user.

    Security: ownership check prevents one user from polling the status of
    another user's document and inferring what files are being processed.
    """
    try:
        doc_uuid = uuid.UUID(document_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="document_id is not a valid UUID."
        ) from exc

    result = await db.execute(
        select(Document).where(Document.id == doc_uuid, await _readable(db, current_user))
    )
    document = result.scalar_one_or_none()
    if document is None:
        # Return 404 for both "not found" and "not yours" — avoids leaking existence
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    return {
        "document_id": str(document.id),
        "filename": document.filename,
        "status": document.status,
        "error": _error_of(document),
    }


@router.get("/{document_id}/file", response_class=StreamingResponse)
@limiter.limit("30/minute")
async def download_document(
    request: Request,
    document_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Download the original file referenced by a citation, subject to the current read scope."""
    members = await family_member_ids(db, current_user)
    document = (await db.execute(select(Document).where(
        Document.id == document_id, library.readable_document_clause(current_user, members),
    ))).scalar_one_or_none()
    if document is None or not document.storage_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document file not found.")
    storage_path, filename = document.storage_path, document.filename
    await db.close()

    try:
        source = await run_in_threadpool(minio_client.get_object, settings.minio_bucket, storage_path)
    except S3Error as exc:
        if exc.code == "NoSuchKey":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document file not found.") from exc
        logger.exception("Could not read document %s from MinIO", document_id)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Document storage unavailable.") from exc
    except Exception as exc:
        logger.exception("Could not read document %s from MinIO", document_id)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Document storage unavailable.") from exc

    def close_source():
        source.close()
        source.release_conn()

    return StreamingResponse(
        source.stream(64 * 1024),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
            "Cache-Control": "private, no-store",
        },
        background=BackgroundTask(close_source),
    )


class MindmapNode(BaseModel):
    id: str
    name: str
    type: str = "concept"
    chunk_indices: List[int] = []


class MindmapEdge(BaseModel):
    id: str
    source: str
    target: str
    relation: str
    weight: float = 1.0
    chunk_index: Optional[int] = None


class MindmapResponse(BaseModel):
    document_id: str
    enabled: bool
    nodes: List[MindmapNode]
    edges: List[MindmapEdge]
    stats: dict


@router.get("/{document_id}/mindmap", response_model=MindmapResponse)
@limiter.limit("30/minute")
async def get_document_mindmap(
    request: Request,
    document_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Knowledge-graph mindmap for one readable document (own, or a library textbook of the learner's grade).

    Empty when KG is off or not built yet.
    """
    try:
        doc_uuid = uuid.UUID(document_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="document_id is not a valid UUID."
        ) from exc

    document = (await db.execute(
        select(Document).where(Document.id == doc_uuid, await _readable(db, current_user))
    )).scalar_one_or_none()
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    if not settings.kg_enabled:
        return MindmapResponse(
            document_id=str(document.id), enabled=False, nodes=[], edges=[], stats={"nodes": 0, "edges": 0},
        )

    if index_client.scoped_reads_enabled():
        graph = await index_client.mindmap(current_user.id, document.id, document.owner_id)
    else:
        from app.rag import knowledge_graph

        graph = await run_in_threadpool(
            knowledge_graph.mindmap_for_document, str(document.id), str(document.owner_id),
        )
    return MindmapResponse(
        document_id=str(document.id),
        enabled=True,
        nodes=[MindmapNode(**n) for n in graph.get("nodes") or []],
        edges=[MindmapEdge(**e) for e in graph.get("edges") or []],
        stats=graph.get("stats") or {"nodes": 0, "edges": 0},
    )


# List & delete documents
LIST_LIMIT = 200
# A document left "pending" longer than this is assumed to have been abandoned by a worker -> allow deletion to unblock it.
STUCK_PENDING_AFTER = timedelta(minutes=30)


def _error_of(document: Document) -> Optional[str]:
    """Why processing failed (only for failed documents; older failures have no stored reason)."""
    return (document.error_message or None) if document.status == "failed" else None


class DocumentOut(BaseModel):
    id: str
    filename: str
    status: str
    error: Optional[str] = None        # why processing failed, for status "failed"
    created_at: Optional[datetime] = None
    owner_name: Optional[str] = None   # set for documents of another family member / (admin view) any user
    shared: bool = False               # True = belongs to another member of my family (read-only for me)


class LibraryDocumentOut(DocumentOut):
    grade_level: int
    subject: str
    subject_name: str
    textbook_series: Optional[str] = None
    series_name: Optional[str] = None


@router.get("/library", response_model=List[LibraryDocumentOut])
@limiter.limit("120/minute")
async def list_library(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Textbooks of the shared library.

    Administrators see every book (any status, to manage them). Learners see the ready books of their grade and
    series; adults without a grade get an empty list.
    """
    query = select(Document).where(Document.is_library.is_(True))
    if not is_admin(current_user):
        scope = library.scope_for(current_user)
        if scope is None:
            return []
        query = query.where(library.library_document_clause(scope), Document.status == "embedded")
    rows = (await db.execute(
        query.order_by(Document.grade_level, Document.subject, Document.filename).limit(LIST_LIMIT)
    )).scalars().all()
    return [
        LibraryDocumentOut(
            id=str(d.id), filename=d.filename, status=d.status or "pending", created_at=d.created_at,
            error=_error_of(d),
            grade_level=d.grade_level or 0, subject=d.subject or "khac",
            subject_name=library.SUBJECTS.get(d.subject or "", d.subject or ""),
            textbook_series=d.textbook_series, series_name=library.SERIES.get(d.textbook_series or ""),
        )
        for d in rows
    ]


@router.get("", response_model=List[DocumentOut])
@limiter.limit("120/minute")
async def list_documents(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The current user's documents plus those of the rest of their family, newest first (so the UI can restore the
    list after a reload). Documents of unrelated accounts are never listed.

    Library textbooks are listed by GET /documents/library instead (also for the admin who uploaded them).
    """
    members = await family_member_ids(db, current_user)
    rows = (await db.execute(
        select(Document, User.username)
        .join(User, User.id == Document.owner_id)
        .where(Document.owner_id.in_(members), Document.is_library.is_not(True))
        .order_by(Document.created_at.desc())
        .limit(LIST_LIMIT)
    )).all()
    return [
        DocumentOut(
            id=str(d.id), filename=d.filename, status=d.status or "pending", created_at=d.created_at,
            error=_error_of(d),
            owner_name=None if d.owner_id == current_user.id else name, shared=d.owner_id != current_user.id,
        )
        for d, name in rows
    ]


@router.get("/admin/all", response_model=List[DocumentOut])
@limiter.limit("60/minute")
async def list_all_documents(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Administrators only: every user's personal documents, so they can review and remove them."""
    if not is_admin(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required.")
    rows = (await db.execute(
        select(Document, User.username)
        .join(User, User.id == Document.owner_id)
        .where(Document.is_library.is_not(True))
        .order_by(Document.created_at.desc())
        .limit(LIST_LIMIT)
    )).all()
    return [
        DocumentOut(
            id=str(d.id), filename=d.filename, status=d.status or "pending", created_at=d.created_at,
            error=_error_of(d),
            owner_name=name, shared=d.owner_id != current_user.id,
        )
        for d, name in rows
    ]


def _is_recent(moment: Optional[datetime]) -> bool:
    if moment is None:
        return False
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - moment < STUCK_PENDING_AFTER


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("30/minute")
async def delete_document(
    request: Request,
    document_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove catalog access and clean up the original, graph and vectors."""
    try:
        doc_uuid = uuid.UUID(document_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="document_id is not a valid UUID."
        ) from exc

    # Only the owner deletes a document (family members only read it); administrators may delete any document.
    query = select(Document).where(Document.id == doc_uuid)
    if not is_admin(current_user):
        query = query.where(Document.owner_id == current_user.id)
    if settings.index_jobs_enabled or settings.index_relay_enabled:
        query = query.with_for_update()
    document = (await db.execute(query)).scalar_one_or_none()
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    versioned_delete = settings.index_jobs_enabled or (settings.index_relay_enabled and document.index_revision > 0)
    doc_owner = await db.get(User, document.owner_id)
    # Cached answers of every family member may cite this document, not only the owner's.
    family_ids = (
        [str(i) for i in await family_member_ids(db, doc_owner)] if doc_owner is not None else [str(document.owner_id)]
    )

    if document.status == "pending" and _is_recent(document.created_at):
        # Preserve the existing conflict for a newly queued document.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document is still being processed. Please try again in a moment.",
        )

    owner_id = str(document.owner_id)   # the document's owner (an admin may be deleting someone else's file)
    try:
        if versioned_delete:
            if settings.index_service_url:
                await index_client.check_available()
            else:
                await run_in_threadpool(vector_store.check_available)
        else:
            await run_in_threadpool(vector_store.delete_document, str(document.id), owner_id)
    except Exception as exc:
        logger.exception("Could not delete vectors of document %s", document.id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not remove the document from the search index. Please try again.",
        ) from exc

    storage_path = document.storage_path
    if versioned_delete:
        metadata = None
        if document.is_library and document.grade_level and document.subject:
            metadata = LibraryMetadata(
                grade=document.grade_level, subject=document.subject, series=document.textbook_series,
            )
        command = Command(
            job_id=uuid.uuid4(), document_id=document.id, revision=document.index_revision + 1, kind="delete",
            owner_id=document.owner_id, object_key=storage_path, media_type=document.mime_type, library=metadata,
        )
        db.add(catalog.outbox_row(command, "ready", remove_original=bool(storage_path)))
    else:
        # The graph tables can outlive the catalog FK after ownership has been transferred.
        for model in (KGEdge, KGNode):
            await db.execute(delete(model).where(model.document_id == document.id))
    # Keep quiz/conversation history and only remove the document link (do not depend on database ON DELETE behavior).
    await db.execute(update(QuizAttempt).where(QuizAttempt.document_id == document.id).values(document_id=None))
    await db.execute(update(Conversation).where(Conversation.document_id == document.id).values(document_id=None))
    # Use a direct DELETE statement (not the ORM) so SQLAlchemy does not lazy-load Document relationships,
    # which is not allowed in an async session.
    await db.execute(delete(Document).where(Document.id == document.id))
    await db.commit()

    if storage_path and not versioned_delete:
        try:
            await run_in_threadpool(minio_client.remove_object, settings.minio_bucket, storage_path)
        except Exception:  # noqa: BLE001 - The record is already deleted; an orphaned file is harmless, just log it.
            logger.warning("Could not remove object %s from MinIO", storage_path, exc_info=True)

    for member in dict.fromkeys([owner_id, *family_ids]):
        await semantic_cache.invalidate_owner(member)
    if document.is_library:  # learners' cached answers may cite this textbook
        await semantic_cache.invalidate_owner(library.CACHE_OWNER)
    return None
