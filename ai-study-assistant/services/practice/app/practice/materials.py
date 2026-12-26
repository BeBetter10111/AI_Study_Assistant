"""Hints grounded in the LEARNER'S OWN DOCUMENTS (RAG) — searched by the study service, which owns the documents.

When a learner opens a level 1–2 hint, the system searches the documents they uploaded (textbooks, slides) for passages about the concept
related to the error (recursion, complexity, reading data...), puts them in the LLM prompt and cites them right under the hint:
"review slide 12 of the lecture". It follows the project's grounded principle: no web search, only the learner's documents.

Only passages with cosine similarity (dense branch) >= ``PRACTICE_MATERIAL_MIN_SIMILARITY`` are kept: the hybrid search ``score``
is normalised per query (the first passage is always ~1.0), so it cannot be used as an absolute threshold.
No documents / not relevant enough => the hint still works normally, just without citations.
"""
from __future__ import annotations

import logging
from typing import Dict, List, Optional

from asa_common.internal import Rejected, ServiceUnavailable, study

from app.config import settings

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


def _material_from_hits(hits: list[dict], limit: int) -> List[Dict]:
    out = []
    for hit in hits:
        similarity = hit.get("vector_score")
        if similarity is None or similarity < settings.practice_material_min_similarity:
            continue
        text = " ".join((hit.get("content") or "").split())
        filename = hit.get("filename")
        if not text or not filename:
            continue
        out.append({
            "document_id": str(hit.get("document_id") or ""),
            "index_revision": hit.get("index_revision"),
            "filename": filename,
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
    """Relevant passages of the learner's OWN documents. Material is a bonus, never a reason to fail a hint."""
    if not settings.practice_material_hints or not query:
        return []
    try:
        found = await study.post("/internal/v1/materials/search",
                                 {"user_id": str(owner_id), "query": query, "limit": limit + 2})
    except (ServiceUnavailable, Rejected):
        logger.warning("Course-material search failed")
        return []
    return _material_from_hits(found["hits"], limit)


def source_revisions(materials: List[Dict]) -> Dict[str, int]:
    return {m["document_id"]: m["index_revision"] for m in materials if type(m.get("index_revision")) is int}


async def current_sources(owner_id, sources: Dict[str, int]) -> Dict[str, int]:
    """Which of the quoted documents the learner still has, unchanged. Unknown (study is down) counts as no."""
    try:
        return (await study.post("/internal/v1/materials/current",
                                 {"user_id": str(owner_id), "sources": sources}))["sources"]
    except (ServiceUnavailable, Rejected):
        return {}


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
