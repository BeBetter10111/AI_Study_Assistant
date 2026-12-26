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

from dataclasses import dataclass
from typing import Any, List, Optional

from asa_common.education import grade_of
from asa_common.principal import is_admin
from asa_common.textbooks import (  # noqa: F401 - part of this module's interface
    SERIES,
    SHARED_SERIES,
    SUBJECTS,
)
from sqlalchemy import and_, or_

from app.models import Document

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
    library = and_(Document.is_library.is_(True), Document.grade_level == scope.grade)
    allowed = scope.allowed_series()
    if allowed is not None:
        library = and_(library, or_(Document.textbook_series.in_(allowed), Document.textbook_series.is_(None)))
    return library


def readable_document_clause(user: Any):
    """Personal documents from the user's family and textbooks in the user's library scope."""
    owners = Document.owner_id.in_(user.family_ids or [user.id])
    clauses = [and_(owners, Document.is_library.is_not(True))]
    if managed_library_owner(user) is not None:
        clauses.append(and_(Document.owner_id == user.id, Document.is_library.is_(True)))
    scope = scope_for(user)
    if scope is not None:
        clauses.append(library_document_clause(scope))
    return or_(*clauses)
