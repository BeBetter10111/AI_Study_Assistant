import logging
import mimetypes
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional
from urllib.parse import quote

from asa_common import file_check
from asa_common.concurrency import SlotTimeout, upload_slots
from asa_common.internal import identity
from asa_common.principal import Principal, is_admin
from asa_common.rate_limiter import limiter
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from minio.error import S3Error
from pydantic import BaseModel
from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app.api.dependencies import get_current_user, get_db
from app.config import settings
from app.core.database import minio_client
from app.document_index import catalog
from app.document_index import client as index_client
from app.kids import library
from app.models import Document
from app.rag.semantic_cache import semantic_cache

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


def _readable(user: Principal):
    """Which documents ``user`` may read: administrators manage everything; everyone else reads their own
    documents, those of their family (parent + children) and the shared textbook library of their grade."""
    if is_admin(user):
        return true()
    return library.readable_document_clause(user)


def _store_object(storage_path: str, fileobj, size: int, mime_type: str) -> None:
    """Write the file to MinIO (synchronous — call in a threadpool). Pass the temp file straight through without loading it all into RAM."""
    if not minio_client.bucket_exists(settings.minio_bucket):
        minio_client.make_bucket(settings.minio_bucket)
    fileobj.seek(0)
    minio_client.put_object(
        settings.minio_bucket, storage_path, fileobj, length=size, content_type=mime_type,
    )


def _library_meta(
    user: Principal, library_book: bool, grade_level: Optional[int], subject: Optional[str], series: Optional[str],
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
    current_user: Principal = Depends(get_current_user),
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
            return await catalog.complete_upload(
                db, document, extension, library_meta,
                lambda path: _store_object(path, file.file, size, mime_type),
            )
    except SlotTimeout as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The server is busy handling other uploads. Please try again in a moment.",
            headers={"Retry-After": "5"},
        ) from exc


@router.get("/{document_id}/status")
@limiter.limit("120/minute")
async def get_document_status(
    request: Request,
    document_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: Principal = Depends(get_current_user),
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
        select(Document).where(Document.id == doc_uuid, _readable(current_user))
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
    current_user: Principal = Depends(get_current_user),
):
    """Download the original file referenced by a citation, subject to the current read scope."""
    document = (await db.execute(select(Document).where(
        Document.id == document_id, library.readable_document_clause(current_user),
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
    current_user: Principal = Depends(get_current_user),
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
        select(Document).where(Document.id == doc_uuid, _readable(current_user))
    )).scalar_one_or_none()
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    if not settings.kg_enabled:
        return MindmapResponse(
            document_id=str(document.id), enabled=False, nodes=[], edges=[], stats={"nodes": 0, "edges": 0},
        )

    graph = await index_client.mindmap(current_user, document.id, document.owner_id)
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
    current_user: Principal = Depends(get_current_user),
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


async def _accounts(ids) -> Dict[uuid.UUID, Principal]:
    if not ids:
        return {}
    found = await identity.post("/internal/v1/users", {"ids": sorted(map(str, ids))})
    return {user.id: user for user in map(Principal.model_validate, found["users"])}


async def _owner_names(documents, except_id=None) -> Dict[uuid.UUID, str]:
    accounts = await _accounts({d.owner_id for d in documents} - {except_id})
    return {uid: user.username for uid, user in accounts.items()}


@router.get("", response_model=List[DocumentOut])
@limiter.limit("120/minute")
async def list_documents(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: Principal = Depends(get_current_user),
):
    """The current user's documents plus those of the rest of their family, newest first (so the UI can restore the
    list after a reload). Documents of unrelated accounts are never listed.

    Library textbooks are listed by GET /documents/library instead (also for the admin who uploaded them).
    """
    rows = (await db.scalars(
        select(Document).where(Document.owner_id.in_(current_user.family_ids), Document.is_library.is_not(True))
        .order_by(Document.created_at.desc())
        .limit(LIST_LIMIT)
    )).all()
    names = await _owner_names(rows, except_id=current_user.id)
    return [
        DocumentOut(
            id=str(d.id), filename=d.filename, status=d.status or "pending", created_at=d.created_at,
            error=_error_of(d),
            owner_name=names.get(d.owner_id), shared=d.owner_id != current_user.id,
        )
        for d in rows
    ]


@router.get("/admin/all", response_model=List[DocumentOut])
@limiter.limit("60/minute")
async def list_all_documents(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: Principal = Depends(get_current_user),
):
    """Administrators only: every user's personal documents, so they can review and remove them."""
    if not is_admin(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required.")
    rows = (await db.scalars(
        select(Document).where(Document.owner_id.is_not(None), Document.is_library.is_not(True))
        .order_by(Document.created_at.desc())
        .limit(LIST_LIMIT)
    )).all()
    names = await _owner_names(rows)
    return [
        DocumentOut(
            id=str(d.id), filename=d.filename, status=d.status or "pending", created_at=d.created_at,
            error=_error_of(d),
            owner_name=names.get(d.owner_id), shared=d.owner_id != current_user.id,
        )
        for d in rows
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
    current_user: Principal = Depends(get_current_user),
):
    """Remove catalog access and clean up the original, graph and vectors."""
    try:
        doc_uuid = uuid.UUID(document_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="document_id is not a valid UUID."
        ) from exc

    # Only the owner deletes a document (family members only read it); administrators may delete any document.
    query = select(Document).where(Document.id == doc_uuid).with_for_update()
    if not is_admin(current_user):
        query = query.where(Document.owner_id == current_user.id)
    document = (await db.execute(query)).scalar_one_or_none()
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    if document.status == "pending" and _is_recent(document.created_at):
        # Preserve the existing conflict for a newly queued document.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document is still being processed. Please try again in a moment.",
        )

    try:
        await index_client.check_available()
    except index_client.IndexUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not remove the document from the search index. Please try again.",
        ) from exc

    # The owner is asked for before the commit: when identity is down nothing is deleted.
    owner_id, is_library = document.owner_id, document.is_library
    owner = (await _accounts({owner_id} - {None})).get(owner_id)
    await catalog.remove(db, document)
    await db.commit()

    # Cached answers of every family member may cite this document, not only the owner's.
    for member in {owner_id, *(owner.family_ids if owner else ())} - {None}:
        await semantic_cache.invalidate_owner(str(member))
    if is_library:  # learners' cached answers may cite this textbook
        await semantic_cache.invalidate_owner(library.CACHE_OWNER)
    return None
