"""Search payload of shared textbooks, and which lesson ("Bài 12. ...") each chunk belongs to."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from asa_common.textbooks import SHARED_SERIES


def payload_for(grade: int, subject: str, series: Optional[str]) -> Dict[str, Any]:
    """Qdrant payload added to every chunk of a library document."""
    return {"library": True, "grade": int(grade), "subject": subject, "series": series or SHARED_SERIES}


# --- Lesson detection -----------------------------------------------------------------------------------------
# A textbook lesson heading: "Bài 12. Phép cộng có nhớ", "BÀI 3: CON VẬT QUANH EM", "Bài 7 – ...".
_LESSON_RE = re.compile(r"^\s*(?:BÀI|Bài)\s+(\d{1,3})\s*[.:\-–—]\s*(\S.{1,80}?)\s*$", re.MULTILINE)
# Guards against false headings (heuristic):
# * a lesson starts at the top of a page/section, so only the first lines of a chunk are looked at — exercises
#   numbered "Bài 1", "Bài 2"... further down a page are ignored;
# * lesson numbers only move forward, by small steps (a backwards or implausibly large jump is not a lesson);
# * a table of contents (many headings, or "mục lục") is skipped so it does not fast-forward the counter.
_HEADING_LINES = 2
_MAX_LESSON_JUMP = 3
_TOC_MIN_HEADINGS = 3


def _top_headings(text: str):
    top = "\n".join([line for line in (text or "").splitlines() if line.strip()][:_HEADING_LINES])
    for m in _LESSON_RE.finditer(top):
        yield int(m.group(1)), m.group(2).strip(" .:-–—")


def _is_table_of_contents(text: str) -> bool:
    lowered = (text or "").lower()
    return "mục lục" in lowered or len(_LESSON_RE.findall(text or "")) >= _TOC_MIN_HEADINGS


def tag_lessons(chunks: List[Any]) -> List[Any]:
    """Set ``extra["lesson"]`` / ``extra["lesson_title"]`` on textbook chunks (heuristic, best effort).

    Detail chunks are walked in book order; a chunk that starts with a lesson heading opens that lesson, the
    following chunks inherit it. Summary chunks take the lesson of the first detail chunk of the same location.
    """
    current: Optional[tuple] = None
    by_location: Dict[tuple, tuple] = {}
    detail = [c for c in chunks if not c.extra.get("is_summary")]
    for chunk in sorted(detail, key=lambda c: c.chunk_index):
        if _is_table_of_contents(chunk.content):
            continue
        for number, title in _top_headings(chunk.content):
            if current is None or current[0] < number <= current[0] + _MAX_LESSON_JUMP:
                current = (number, title)
                break
        lesson = current
        if lesson is not None:
            chunk.extra["lesson"] = str(lesson[0])
            chunk.extra["lesson_title"] = lesson[1]
            by_location.setdefault((chunk.page_number, chunk.slide_number, chunk.section_title), lesson)
    for chunk in chunks:
        if chunk.extra.get("is_summary"):
            lesson = by_location.get((chunk.page_number, chunk.slide_number, chunk.section_title))
            if lesson is not None:
                chunk.extra["lesson"] = str(lesson[0])
                chunk.extra["lesson_title"] = lesson[1]
    return chunks
