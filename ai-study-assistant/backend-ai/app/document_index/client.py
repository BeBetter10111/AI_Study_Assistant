"""Study-side authorization and private index reads."""

import asyncio
import hashlib
import logging
import uuid
from typing import Literal

import httpx
from pydantic import BaseModel
from sqlalchemy import select, true
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import is_admin
from app.config import settings
from app.core import database
from app.document_index.contracts import DocumentRef, Embedding, EmbeddingRead, FactsRead, GraphRead, Search
from app.kids.family import family_member_ids
from app.kids.library import readable_document_clause
from app.models.models import Document, User

logger = logging.getLogger(__name__)
Scope = Literal["study", "owner", "mindmap"]


class IndexUnavailable(RuntimeError):
    pass


def scoped_reads_enabled() -> bool:
    return bool(settings.index_jobs_enabled or settings.index_relay_enabled or settings.index_service_url)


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


async def published(user_id, document_id=None, *, policy: Scope = "study", candidates=None) -> dict[str, int]:
    """Read the current authorized/published revisions with a fresh catalog transaction."""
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
            clause = Document.owner_id == user_id
        else:
            user = await db.get(User, user_id)
            if user is None:
                return {}
            clause = (true() if policy == "mindmap" and is_admin(user)
                      else readable_document_clause(user, await family_member_ids(db, user)))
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
    user_id, query: str, limit: int, document_id=None, *, policy: Scope = "study",
    expansion_terms: list[str] | None = None, expand_articles: bool = False,
) -> list[dict]:
    scope = await published(user_id, document_id, policy=policy)
    if not scope or not query.strip():
        return []
    refs = _refs(scope)
    hits = []
    limit = min(100, max(1, limit))
    if settings.index_service_url:
        try:
            for offset in range(0, len(refs), 5000):
                data = await _call("/v1/search", Search(
                    documents=refs[offset:offset + 5000], query=query, limit=limit,
                    expansion_terms=[term[:256] for term in (expansion_terms or [])[:32]],
                    expand_articles=expand_articles,
                ))
                hits.extend(hit for hit in data.get("hits", []) if isinstance(hit, dict))
        except IndexUnavailable:
            return []
    else:
        from app.rag.vector_store import vector_store

        hits = await run_in_threadpool(
            vector_store.search_similar_chunks, query=query, limit=limit, expansion_terms=expansion_terms,
            published=scope,
        )
        if expand_articles:
            hits = await run_in_threadpool(vector_store.expand_legal_articles, hits, published=scope)
            hits = await run_in_threadpool(vector_store.expand_textbook_continuations, hits, published=scope)
    current = await published(user_id, document_id, policy=policy, candidates=source_revisions(hits))
    valid = [hit for hit in hits if hit.get("document_id") in current
             and type(hit.get("index_revision")) is int
             and current[hit["document_id"]] == scope.get(hit["document_id"]) == hit["index_revision"]]
    if not settings.index_service_url or len(refs) <= 5000:
        return valid
    return sorted(valid, key=lambda hit: hit.get("score", 0.0), reverse=True)[:limit]


async def facts(user_id, query: str, hits: list[dict]) -> list[str]:
    revisions = source_revisions(hits)
    current = await published(user_id, candidates=revisions)
    scope = {doc: rev for doc, rev in revisions.items() if current.get(doc) == rev}
    if not scope:
        return []
    if settings.index_service_url:
        try:
            data = await _call("/v1/facts", FactsRead(query=query, documents=_refs(scope)))
        except IndexUnavailable:
            return []
        facts = data.get("facts", [])
    else:
        from app.rag import knowledge_graph

        facts = await run_in_threadpool(
            knowledge_graph.facts_for_query, query, owner_id=None,
            published=[(uuid.UUID(doc), rev) for doc, rev in scope.items()],
        )
    current = await published(user_id, candidates=scope)
    return facts if current == scope else []


async def mindmap(user_id, document_id, owner_id) -> dict:
    scope = await published(user_id, document_id, policy="mindmap")
    if not scope or owner_id is None:
        return {}
    ref = _refs(scope)[0]
    if settings.index_service_url:
        try:
            data = await _call("/v1/mindmap", GraphRead(document=ref, owner_id=owner_id))
        except IndexUnavailable:
            return {}
        if data.get("document") != ref.model_dump(mode="json"):
            return {}
        graph = data.get("graph", {})
    else:
        from app.rag import knowledge_graph

        graph = await run_in_threadpool(
            knowledge_graph.mindmap_for_document, str(document_id), str(owner_id), index_revision=ref.revision,
        )
    current = await published(user_id, document_id, policy="mindmap")
    return graph if current == scope else {}


async def embedding(query: str) -> Embedding:
    return Embedding.model_validate(await _call("/v1/embedding", EmbeddingRead(query=query)))
