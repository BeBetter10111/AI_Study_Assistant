"""Curriculum scope of the primary-school practice tests (``curriculum/lop<grade>.json``).

A test may only cover the learning outcomes (yêu cầu cần đạt) listed here, so neither the AI nor a teacher can put
content outside the programme into a blueprint: ``app.school.blueprint`` drops any outcome id not in the scope.

Each outcome has a stable id, the term from which it is taught (1 = giữa HK1 … 4 = cuối HK2), the assessment
levels it can be tested at (Thông tư 27/2020: M1 nhận biết, M2 kết nối, M3 vận dụng), the auto-gradable question
types that suit it, optionally the largest number a question may use (``max_number``) and whether its questions
are about a reading passage (``passage``).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

LEVELS = ("M1", "M2", "M3")
LEVEL_NAMES = {"M1": "Mức 1 – Nhận biết", "M2": "Mức 2 – Kết nối", "M3": "Mức 3 – Vận dụng"}
QTYPES = ("mcq", "dung_sai", "dien_so", "dien_nhieu")
QTYPE_NAMES = {"mcq": "Trắc nghiệm", "dung_sai": "Đúng/Sai", "dien_so": "Điền số",
               "dien_nhieu": "Điền nhiều ô"}
SUBJECTS = ("toan", "tieng_viet")
TERMS = {"giua_hk1": 1, "cuoi_hk1": 2, "giua_hk2": 3, "cuoi_hk2": 4}
TERM_NAMES = {"giua_hk1": "Giữa học kì I", "cuoi_hk1": "Cuối học kì I",
              "giua_hk2": "Giữa học kì II", "cuoi_hk2": "Cuối học kì II"}

_DIR = Path(__file__).resolve().parent / "curriculum"
_ID_RE = re.compile(r"^[A-Z]\d\.[A-Z]{2}\.\d{2}$")


class CurriculumError(ValueError):
    pass


@dataclass(frozen=True)
class Outcome:
    id: str
    text: str
    term: int
    levels: Tuple[str, ...]
    types: Tuple[str, ...]
    topic_code: str
    topic: str
    content: str
    max_number: Optional[int] = None
    passage: bool = False


@dataclass(frozen=True)
class Subject:
    code: str
    title: str
    note: str
    topics: Tuple[Tuple[str, str], ...]        # (code, title) in programme order
    outcomes: Tuple[Outcome, ...]              # programme order


def _load_file(path: Path) -> Tuple[int, Dict[str, Subject]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    grade = data.get("grade")
    if not isinstance(grade, int) or not 1 <= grade <= 5:
        raise CurriculumError(f"{path.name}: grade must be 1..5")
    subjects: Dict[str, Subject] = {}
    seen = set()
    for code, raw in (data.get("subjects") or {}).items():
        if code not in SUBJECTS:
            raise CurriculumError(f"{path.name}: unknown subject {code!r}")
        topics: List[Tuple[str, str]] = []
        outcomes: List[Outcome] = []
        for topic in raw.get("topics") or []:
            topics.append((topic["code"], topic["title"]))
            for content in topic.get("contents") or []:
                for o in content.get("outcomes") or []:
                    oid = o.get("id", "")
                    if not _ID_RE.match(oid) or oid in seen:
                        raise CurriculumError(f"{path.name}: bad or duplicate outcome id {oid!r}")
                    seen.add(oid)
                    levels = tuple(o.get("levels") or ())
                    types = tuple(o.get("types") or ())
                    if not levels or any(lv not in LEVELS for lv in levels) or list(levels) != sorted(set(levels)):
                        raise CurriculumError(f"{path.name}: {oid}: levels must be a sorted subset of {LEVELS}")
                    if not types or any(t not in QTYPES for t in types):
                        raise CurriculumError(f"{path.name}: {oid}: types must be a subset of {QTYPES}")
                    term = o.get("term")
                    if term not in (1, 2, 3, 4):
                        raise CurriculumError(f"{path.name}: {oid}: term must be 1..4")
                    if not str(o.get("text") or "").strip():
                        raise CurriculumError(f"{path.name}: {oid}: text is required")
                    outcomes.append(Outcome(
                        id=oid, text=o["text"].strip(), term=term, levels=levels, types=types,
                        topic_code=topic["code"], topic=topic["title"], content=content["title"],
                        max_number=o.get("max_number"), passage=bool(o.get("passage")),
                    ))
        if not outcomes:
            raise CurriculumError(f"{path.name}: subject {code} has no outcomes")
        subjects[code] = Subject(code=code, title=raw["title"], note=raw.get("note", ""), topics=tuple(topics),
                                 outcomes=tuple(outcomes))
    return grade, subjects


def _load_all() -> Dict[int, Dict[str, Subject]]:
    out: Dict[int, Dict[str, Subject]] = {}
    for path in sorted(_DIR.glob("lop*.json")):
        grade, subjects = _load_file(path)
        out[grade] = subjects
    return out


CURRICULUM: Dict[int, Dict[str, Subject]] = _load_all()
OUTCOMES: Dict[str, Outcome] = {o.id: o for g in CURRICULUM.values() for s in g.values() for o in s.outcomes}


def has_scope(grade: int, subject: str) -> bool:
    return subject in CURRICULUM.get(grade, {})


def subject(grade: int, code: str) -> Optional[Subject]:
    return CURRICULUM.get(grade, {}).get(code)


def scope(grade: int, subject_code: str, term: str) -> List[Outcome]:
    """Outcomes a test at ``term`` may cover: everything taught up to the end of that term."""
    subj = subject(grade, subject_code)
    if subj is None or term not in TERMS:
        return []
    upto = TERMS[term]
    return [o for o in subj.outcomes if o.term <= upto]


def scope_json(grade: int, subject_code: str, term: str) -> dict:
    subj = subject(grade, subject_code)
    return {
        "grade": grade, "subject": subject_code, "term": term,
        "title": subj.title if subj else "", "note": subj.note if subj else "",
        "outcomes": [{
            "id": o.id, "text": o.text, "topic": o.topic, "topic_code": o.topic_code, "content": o.content,
            "levels": list(o.levels), "types": list(o.types), "passage": o.passage,
        } for o in scope(grade, subject_code, term)],
    }
