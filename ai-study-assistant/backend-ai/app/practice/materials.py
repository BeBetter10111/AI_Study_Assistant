"""Hints grounded in the LEARNER'S OWN DOCUMENTS (RAG) — connecting the practice room with the document Q&A core.

When a learner opens a level 1–2 hint, the system searches the documents they uploaded (textbooks, slides) for passages about the concept
related to the error (recursion, complexity, reading data...), puts them in the LLM prompt and cites them right under the hint:
"review slide 12 of the lecture". It follows the project's grounded principle: no web search, only the learner's documents.

Only passages with cosine similarity (dense branch) >= ``PRACTICE_MATERIAL_MIN_SIMILARITY`` are kept: the hybrid search ``score``
is normalised per query (the first passage is always ~1.0), so it cannot be used as an absolute threshold.
No documents / not relevant enough => the hint still works normally, just without citations.
"""
from __future__ import annotations

import logging
import uuid
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.document_index import client as index_client
from app.models.models import Document

logger = logging.getLogger(__name__)

SNIPPET_CHARS = 280
CITATION_HEADING = "**Review in your documents**"

# Diagnosis category -> the concept a course document would explain (Vietnamese + common English terms,
# because course material mixes both).
CONCEPTS = {
    "syntax": "cú pháp Python thụt lề syntax",
    "index_out_of_range": "chỉ số danh sách mảng index list",
    "division_by_zero": "phép chia cho 0 điều kiện",
    "recursion_depth": "đệ quy recursion điều kiện dừng",
    "input_parsing": "đọc dữ liệu đầu vào input split",
    "reads_too_much_input": "đọc dữ liệu đầu vào input",
    "missing_key": "dictionary từ điển khoá key",
    "type_or_name": "kiểu dữ liệu biến type",
    "complexity": "độ phức tạp thuật toán Big-O complexity",
    "slow_io": "đọc dữ liệu nhanh sys.stdin input",
    "infinite_loop": "vòng lặp điều kiện dừng loop",
    "memory": "bộ nhớ cấu trúc dữ liệu memory",
    "output_flood": "vòng lặp in kết quả print",
    "output_format": "định dạng đầu ra in kết quả format",
    "edge_case": "trường hợp biên edge case",
    "large_input_logic": "số lớn tràn số giới hạn",
    "logic_basic": "",
    "logic_hidden": "trường hợp đặc biệt kiểm thử",
}


def build_query(problem_title: str, topics: str, diagnosis: Dict) -> str:
    topic_words = " ".join(t.replace("-", " ") for t in (topics or "").split(",") if t)
    concept = CONCEPTS.get(diagnosis.get("category", ""), "")
    return " ".join(x for x in (topic_words, concept, problem_title) if x).strip()


def find_materials(owner_id: str, query: str, limit: int = 2) -> List[Dict]:
    """Relevant passages from the learner's own documents (synchronous — call in a threadpool)."""
    if not settings.practice_material_hints or not query:
        return []
    try:
        from app.rag.vector_store import vector_store

        hits = vector_store.search_similar_chunks(query=query, limit=limit + 2, owner_id=str(owner_id))
    except Exception:  # noqa: BLE001 - material is a bonus, never a reason to fail a hint
        logger.warning("Course-material search failed", exc_info=True)
        return []
    return _material_from_hits(hits, limit)


def _material_from_hits(hits: list[dict], limit: int) -> List[Dict]:
    out = []
    for hit in hits:
        similarity = hit.get("vector_score")
        if similarity is None or similarity < settings.practice_material_min_similarity:
            continue
        text = " ".join((hit.get("content") or "").split())
        if not text:
            continue
        out.append({
            "document_id": str(hit.get("document_id") or ""),
            "index_revision": hit.get("index_revision"),
            "snippet": text[:SNIPPET_CHARS] + ("…" if len(text) > SNIPPET_CHARS else ""),
            "page_number": hit.get("page_number"),
            "slide_number": hit.get("slide_number"),
            "section_title": hit.get("section_title") or hit.get("slide_title"),
            "similarity": round(float(similarity), 3),
        })
        if len(out) >= limit:
            break
    return out


async def search_materials(owner_id, query: str, limit: int = 2) -> List[Dict]:
    if index_client.scoped_reads_enabled():
        hits = await index_client.search(owner_id, query, limit + 2, policy="owner")
        return _material_from_hits(hits, limit)
    return await run_in_threadpool(find_materials, str(owner_id), query, limit=limit)


async def attach_filenames(db: AsyncSession, owner_id, materials: List[Dict]) -> List[Dict]:
    ids = []
    for m in materials:
        try:
            ids.append(uuid.UUID(m["document_id"]))
        except ValueError:
            continue
    query = select(Document.id, Document.filename, Document.index_revision).where(
        Document.id.in_(ids), Document.owner_id == owner_id,
    )
    if index_client.scoped_reads_enabled():
        query = query.where(Document.status == "embedded")
    names = {doc: (name, rev) for doc, name, rev in (await db.execute(query)).all()} if ids else {}
    for m in materials:
        try:
            name, revision = names.get(uuid.UUID(m["document_id"]), (None, None))
            m["filename"] = name if not index_client.scoped_reads_enabled() or revision == m.get("index_revision") else None
        except ValueError:
            m["filename"] = None
    return [m for m in materials if m.get("filename")]  # only the learner's own, still-existing documents


def _where(m: Dict) -> str:
    parts = [m["filename"]]
    if m.get("slide_number"):
        parts.append(f"slide {m['slide_number']}")
    elif m.get("page_number"):
        parts.append(f"page {m['page_number']}")
    if m.get("section_title"):
        parts.append(f"“{m['section_title']}”")
    return ", ".join(parts)


def prompt_block(materials: List[Dict]) -> str:
    return "\n".join(f"[{i + 1}] ({_where(m)}) {m['snippet']}" for i, m in enumerate(materials))


def citation_block(materials: List[Optional[Dict]]) -> str:
    materials = [m for m in materials if m]
    if not materials:
        return ""
    lines = ["", "", CITATION_HEADING, ""]
    for m in materials:
        lines.append(f"- *{_where(m)}*: {m['snippet']}")
    return "\n".join(lines)
