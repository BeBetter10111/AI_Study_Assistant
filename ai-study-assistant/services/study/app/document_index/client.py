"""Study-side authorization and private index reads."""

import asyncio
import hashlib
import logging
import uuid
from typing import Literal

import httpx
from asa_common.index_contracts import (
    DocumentRef,
    Embedding,
    EmbeddingRead,
    Embeddings,
    EmbeddingsRead,
    FactsRead,
    GraphRead,
    Search,
)
from asa_common.principal import is_admin
from pydantic import BaseModel
from sqlalchemy import select, true

from app.config import settings
from app.core import database
from app.kids.library import readable_document_clause
from app.models import Document

logger = logging.getLogger(__name__)
Scope = Literal["study", "owner", "manage"]    # manage: administrators get every document


class IndexUnavailable(RuntimeError):
    pass


async def _call(path: str, payload: BaseModel | None = None) -> dict:
    try:
        async with asyncio.timeout(settings.index_http_timeout_s), httpx.AsyncClient(
            base_url=settings.index_service_url, timeout=settings.index_http_timeout_s,
            headers={"Authorization": f"Bearer {settings.index_service_token}"}, trust_env=False,
        ) as client:
            response = (await client.get(path) if payload is None else
                        await client.post(path, json=payload.model_dump(mode="json")))
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or (payload is not None and data.get("version") != 1):
                raise ValueError("Unexpected response version")
            return data
    except (httpx.HTTPError, TimeoutError, ValueError) as exc:
        logger.warning("Index request to %s failed (%s)", path, type(exc).__name__)
        raise IndexUnavailable("Document index temporarily unavailable") from exc


async def check_available() -> None:
    await _call("/v1/ready")


def _document_uuid(document_id) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(document_id))
    except (TypeError, ValueError):
        return None


async def published(user, document_id=None, *, policy: Scope = "study", candidates=None) -> dict[str, int]:
    """Ready documents ``user`` (a ``Principal``; for policy "owner" its ``id`` is enough) may read, with their current
    revision. Always read afresh: a document may be deleted or replaced while a request runs."""
    condition = select(Document.id, Document.index_revision).where(Document.status == "embedded")
    if document_id is not None:
        doc_uuid = _document_uuid(document_id)
        if doc_uuid is None:
            return {}
        condition = condition.where(Document.id == doc_uuid)
    if candidates is not None:
        ids = {_document_uuid(value) for value in candidates}
        ids.discard(None)
        if not ids:
            return {}
        condition = condition.where(Document.id.in_(ids))

    async with database.async_session() as db:
        if policy == "owner":
            clause = Document.owner_id == user.id
        elif policy == "manage" and is_admin(user):
            clause = true()
        else:
            clause = readable_document_clause(user)
        return {str(doc_id): revision for doc_id, revision in (await db.execute(condition.where(clause))).all()}


def fingerprint(documents: dict[str, int]) -> str:
    return hashlib.sha256("|".join(f"{doc}:{rev}" for doc, rev in sorted(documents.items())).encode()).hexdigest()


def source_revisions(hits: list[dict]) -> dict[str, int]:
    return {
        item["document_id"]: item["index_revision"]
        for item in hits if isinstance(item.get("document_id"), str) and type(item.get("index_revision")) is int
    }


def _refs(documents: dict[str, int]) -> list[DocumentRef]:
    return [DocumentRef(document_id=doc_id, revision=revision) for doc_id, revision in documents.items()]


async def search(
    user, query: str, limit: int, document_id=None, *, policy: Scope = "study",
    expansion_terms: list[str] | None = None, expand_articles: bool = False,
    alpha: float | None = None,
) -> list[dict]:
    scope = await published(user, document_id, policy=policy)
    if not scope or not query.strip():
        return []
    refs = _refs(scope)
    hits = []
    limit = min(100, max(1, limit))
    try:
        for offset in range(0, len(refs), 5000):
            data = await _call("/v1/search", Search(
                documents=refs[offset:offset + 5000], query=query, limit=limit,
                expansion_terms=[term[:256] for term in (expansion_terms or [])[:32]],
                expand_articles=expand_articles, alpha=alpha,
            ))
            hits.extend(hit for hit in data.get("hits", []) if isinstance(hit, dict))
    except IndexUnavailable:
        return []
    current = await published(user, document_id, policy=policy, candidates=source_revisions(hits))
    valid = [hit for hit in hits if hit.get("document_id") in current
             and type(hit.get("index_revision")) is int
             and current[hit["document_id"]] == scope.get(hit["document_id"]) == hit["index_revision"]]
    if len(refs) <= 5000:
        return valid
    return sorted(valid, key=lambda hit: hit.get("score", 0.0), reverse=True)[:limit]


async def facts(user, query: str, hits: list[dict]) -> list[str]:
    revisions = source_revisions(hits)
    current = await published(user, candidates=revisions)
    scope = {doc: rev for doc, rev in revisions.items() if current.get(doc) == rev}
    if not scope:
        return []
    try:
        data = await _call("/v1/facts", FactsRead(query=query, documents=_refs(scope)))
    except IndexUnavailable:
        return []
    facts = data.get("facts", [])
    current = await published(user, candidates=scope)
    return facts if current == scope else []


async def mindmap(user, document_id, owner_id) -> dict:
    scope = await published(user, document_id, policy="manage")
    if not scope or owner_id is None:
        return {}
    ref = _refs(scope)[0]
    try:
        data = await _call("/v1/mindmap", GraphRead(document=ref, owner_id=owner_id))
    except IndexUnavailable:
        return {}
    if data.get("document") != ref.model_dump(mode="json"):
        return {}
    graph = data.get("graph", {})
    current = await published(user, document_id, policy="manage")
    return graph if current == scope else {}


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Normalised vectors; blocking, for code that already runs in a worker thread (answer verification)."""
    try:
        response = httpx.post(
            f"{settings.index_service_url}/v1/embeddings", timeout=settings.index_http_timeout_s, trust_env=False,
            headers={"Authorization": f"Bearer {settings.index_service_token}"},
            json=EmbeddingsRead(texts=[text[:8192] for text in texts]).model_dump(mode="json"),
        )
        response.raise_for_status()
        return Embeddings.model_validate(response.json()).vectors
    except (httpx.HTTPError, ValueError) as exc:
        raise IndexUnavailable("Document index temporarily unavailable") from exc


async def embedding(query: str) -> Embedding:
    return Embedding.model_validate(await _call("/v1/embedding", EmbeddingRead(query=query)))
