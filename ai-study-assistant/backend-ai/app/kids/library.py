"""Shared textbook library (sách giáo khoa) for school learners.

Children do not upload their own study material, so administrators load the textbooks once and every learner of
the matching grade searches them alongside their own documents:

* a library document is a normal ``documents`` row with ``is_library = true`` + ``grade_level`` / ``subject`` /
  ``textbook_series`` (bộ sách). It is owned by the administrator who uploaded it (so the normal delete path works);
* every Qdrant point of it carries ``library / grade / subject / series`` (+ ``lesson`` when detected), and the
  learner searches combine personal/family documents with textbooks of the matching grade and series;
* administrators retain access to the textbooks they uploaded.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, or_

from app.api.dependencies import is_admin
from app.kids import grade_of

# Subjects of the GDPT 2018 programme (code -> display name). Codes are stored; names are for the UI.
SUBJECTS: Dict[str, str] = {
    "toan": "Toán",
    "tieng_viet": "Tiếng Việt",
    "tieng_anh": "Tiếng Anh",
    "tnxh": "Tự nhiên và Xã hội",
    "khoa_hoc": "Khoa học",
    "lich_su_dia_li": "Lịch sử và Địa lí",
    "dao_duc": "Đạo đức",
    "tin_hoc": "Tin học",
    "cong_nghe": "Công nghệ",
    "am_nhac": "Âm nhạc",
    "mi_thuat": "Mĩ thuật",
    "giao_duc_the_chat": "Giáo dục thể chất",
    "hdtn": "Hoạt động trải nghiệm",
    "khac": "Khác",
}

# Textbook series (bộ sách). "chung" = material shared by every series (e.g. a teacher's handout).
SHARED_SERIES = "chung"
SERIES: Dict[str, str] = {
    "ket_noi": "Kết nối tri thức với cuộc sống",
    "chan_troi": "Chân trời sáng tạo",
    "canh_dieu": "Cánh Diều",
    SHARED_SERIES: "Dùng chung cho mọi bộ sách",
}

# Pseudo-owner whose semantic-cache generation is bumped whenever the library changes (see chat.py).
CACHE_OWNER = "__library__"


@dataclass(frozen=True)
class LibraryScope:
    grade: int
    series: Optional[str] = None     # None = the learner did not pick a series -> every series of that grade

    def allowed_series(self) -> Optional[List[str]]:
        return None if self.series is None else [self.series, SHARED_SERIES]


def scope_for(user: Any) -> Optional[LibraryScope]:
    """Library scope of a learner, or None for adults."""
    grade = grade_of(user)
    if grade is None:
        return None
    series = getattr(user, "textbook_series", None)
    return LibraryScope(grade=grade, series=series if series in SERIES else None)


def managed_library_owner(user: Any) -> Optional[str]:
    """An administrator can also use textbooks they uploaded themselves."""
    return str(user.id) if is_admin(user) else None


def library_document_clause(scope: LibraryScope):
    from app.models.models import Document

    library = and_(Document.is_library.is_(True), Document.grade_level == scope.grade)
    allowed = scope.allowed_series()
    if allowed is not None:
        library = and_(library, or_(Document.textbook_series.in_(allowed), Document.textbook_series.is_(None)))
    return library


def readable_document_clause(user: Any, owner_ids: Optional[List[Any]] = None):
    """Personal documents from the user's family and textbooks in the user's library scope."""
    from app.models.models import Document

    owners = Document.owner_id.in_(owner_ids) if owner_ids else Document.owner_id == user.id
    clauses = [and_(owners, Document.is_library.is_not(True))]
    if managed_library_owner(user) is not None:
        clauses.append(and_(Document.owner_id == user.id, Document.is_library.is_(True)))
    scope = scope_for(user)
    if scope is not None:
        clauses.append(library_document_clause(scope))
    return or_(*clauses)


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
