"""Đọc hiểu: short passages for each grade, each with questions that train one reading skill each.

Reading questions at primary school (CT GDPT 2018) ask the child to
* find a detail the text states (``tv_read_detail``),
* understand a word or an image in context (``tv_read_word``),
* grasp what the text is about (``tv_read_main``),
* infer what the text does not say outright — why, what it shows (``tv_read_infer``).
These are the four "topics" here, so the parent's report says which skill is weak ("con hay bỏ sót chi tiết"),
not only that reading is.

Passages are original (not copied from textbooks), written for the grade's reading length: a few sentences in lớp 1,
a short story or description in lớp 2–3, a story or an informative text in lớp 4–5. Questions are multiple choice,
in reading order. A question about a stated detail carries its ``evidence``: the sentence of the passage that
answers it, highlighted after a wrong answer so the child learns to look back in the text instead of guessing.

The passages live in ``reading_passages/lop<grade>.json``, one file a grade, checked when loaded (``load_passages``):
a file with a mistake stops the server from starting, with a message naming the file, passage and question. A
question is ``{"kind": "detail" | "word" | "main" | "infer", "ask": ..., "options": [right, wrong, ...],
"evidence": sentence copied from the text, or null}``.

A session is one passage with all its questions (app/api/endpoints/kids_vietnamese.py): unread passages of the
learner's grade first, then of lower grades, then passages with questions missed and not put right, then the one read
longest ago. Answers are marked and stored like the other Tiếng Việt practice (app/kids/tv_practice.py); an item id
is ``<passage id>:<question index>``, so **only append** passages and questions, and never change an id.
"""
from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from app.kids.tv_practice import Bank, Item, Topic, missed_lately

KINDS = {
    "tv_read_detail": ("Tìm chi tiết trong bài", "Đọc hiểu: tìm chi tiết", "bỏ sót chi tiết trong bài",
                       "Tìm lại câu trong bài có chứa câu trả lời rồi mới chọn nhé.",
                       "Khi con đọc truyện, hỏi con “ai, ở đâu, làm gì, khi nào?” và nhờ con chỉ vào câu trong bài "
                       "có câu trả lời."),
    "tv_read_word": ("Hiểu nghĩa từ ngữ", "Đọc hiểu: hiểu nghĩa từ ngữ", "chưa hiểu nghĩa từ ngữ trong bài",
                     "Đọc lại câu có từ đó, thử thay từ ấy bằng từng đáp án xem câu nào vẫn đúng nghĩa.",
                     "Khi gặp từ mới, cùng con đoán nghĩa từ câu văn trước, rồi tra từ điển để kiểm tra."),
    "tv_read_main": ("Hiểu ý chính", "Đọc hiểu: nắm ý chính", "chưa nắm được ý chính của bài",
                     "Hỏi mình: cả bài nói về ai hoặc cái gì là chính? Đáp án đúng phải nói được cả bài, không chỉ "
                     "một câu.",
                     "Đọc xong, nhờ con kể lại bài bằng một câu và đặt tên khác cho bài."),
    "tv_read_infer": ("Suy luận", "Đọc hiểu: suy luận", "chưa suy luận được điều bài muốn nói",
                      "Bài không nói thẳng ra, em dựa vào những gì nhân vật làm và nói để đoán nhé.",
                      "Hỏi con “vì sao?”, “điều đó cho thấy gì?” về việc làm của nhân vật, và để con giải thích "
                      "bằng lời của mình."),
}


@dataclass(frozen=True)
class Passage:
    id: str
    grade: int
    title: str
    text: str
    questions: Tuple[Item, ...]
    evidence: Tuple[Optional[str], ...]     # per question: the sentence that answers it (detail questions)


DATA_DIR = Path(__file__).parent / "reading_passages"
KIND_NAMES = {"detail": "tv_read_detail", "word": "tv_read_word", "main": "tv_read_main", "infer": "tv_read_infer"}
_ID = re.compile(r"^rd_[a-z0-9_]{1,33}$")      # with ":<index>" it stays within the 40 characters an id may have


class PassageError(ValueError):
    """A passage file that cannot be served: says which file, passage and question, and what is wrong."""


def _str(value, where: str, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PassageError(f"{where}: {what} must be a non-empty text")
    return value


def _passage(raw: dict, grade: int, where: str) -> Passage:
    if not isinstance(raw, dict):
        raise PassageError(f"{where}: a passage must be an object")
    pid = raw.get("id")
    if not isinstance(pid, str) or not _ID.match(pid):
        raise PassageError(f"{where}: id {pid!r} must look like rd_ten_bai (a-z, 0-9, _; at most 36 characters)")
    where = f"{where} ({pid})"
    title, text = _str(raw.get("title"), where, "title"), _str(raw.get("text"), where, "text")
    questions = raw.get("questions")
    if not isinstance(questions, list) or len(questions) < 3:
        raise PassageError(f"{where}: needs at least 3 questions")
    items, evidence = [], []
    for i, q in enumerate(questions):
        at = f"{where}, question {i + 1}"
        if not isinstance(q, dict):
            raise PassageError(f"{at}: a question must be an object")
        kind = KIND_NAMES.get(q.get("kind"))
        if kind is None:
            raise PassageError(f"{at}: kind {q.get('kind')!r} must be one of {', '.join(KIND_NAMES)}")
        ask = _str(q.get("ask"), at, "ask")
        options = q.get("options")
        if (not isinstance(options, list) or len(options) < 3
                or not all(isinstance(o, str) and o.strip() for o in options)):
            raise PassageError(f"{at}: options must be at least 3 texts, the right one first")
        if len({o.strip() for o in options}) != len(options) or any(o != o.strip() for o in options):
            raise PassageError(f"{at}: options must differ and have no spaces around them")
        ev = q.get("evidence")
        if ev is not None and (not isinstance(ev, str) or ev not in text):
            raise PassageError(f"{at}: evidence must be copied exactly from the text: {ev!r}")
        if kind == "tv_read_detail" and not ev:
            raise PassageError(f"{at}: a detail question needs its evidence (the sentence that answers it)")
        items.append(Item(f"{pid}:{i}", kind, ask, tuple(options), options[0]))
        evidence.append(ev)
    if not {it.skill for it in items} & {"tv_read_main", "tv_read_infer"}:
        raise PassageError(f"{where}: needs at least one main or infer question")
    return Passage(pid, grade, title, text, tuple(items), tuple(evidence))


def load_passages(directory: Path = DATA_DIR) -> Tuple[Passage, ...]:
    """Every passage of ``lop<grade>.json`` in ``directory``, grade by grade, each file in its own order."""
    passages: List[Passage] = []
    seen: Dict[str, str] = {}
    files = sorted(directory.glob("lop*.json"))
    if not files:
        raise PassageError(f"no lop*.json passage file in {directory}")
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise PassageError(f"{path.name}: not valid JSON: {exc}") from exc
        grade = data.get("grade") if isinstance(data, dict) else None
        if type(grade) is not int or not 1 <= grade <= 5 or path.stem != f"lop{grade}":
            raise PassageError(f"{path.name}: \"grade\" must be the grade in the file name (1 to 5)")
        raws = data.get("passages")
        if not isinstance(raws, list):
            raise PassageError(f"{path.name}: \"passages\" must be a list")
        for n, raw in enumerate(raws):
            p = _passage(raw, grade, f"{path.name}, passage {n + 1}")
            if p.id in seen:
                raise PassageError(f"{path.name}: id {p.id} is already used in {seen[p.id]}")
            seen[p.id] = path.name
            passages.append(p)
    return tuple(sorted(passages, key=lambda p: p.grade))


_PASSAGES = load_passages()
PASSAGES: Dict[str, Passage] = {p.id: p for p in _PASSAGES}

_TOPICS = tuple(
    Topic(code, title, label, min(p.grade for p in _PASSAGES if any(q.skill == code for q in p.questions)),
          rule, tip, tuple(q for p in _PASSAGES for q in p.questions if q.skill == code), mistake=mistake)
    for code, (title, label, mistake, rule, tip) in KINDS.items()
)
BANK = Bank("reading", _TOPICS, unit="câu", error_code="reading")
TOPICS: Dict[str, Topic] = BANK.topics
ITEMS: Dict[str, Item] = BANK.items


def passage_of(item_id: str) -> Optional[Passage]:
    return PASSAGES.get(item_id.split(":", 1)[0])


def evidence_for(item_id: str) -> Optional[str]:
    p = passage_of(item_id)
    if p is None:
        return None
    index = int(item_id.split(":", 1)[1])
    return p.evidence[index] if index < len(p.evidence) else None


def passages_for_grade(grade: int) -> List[Passage]:
    """Passages up to the learner's grade (cấp 2+: up to lớp 5), the grade's own first."""
    g = min(grade, 5)
    return sorted((p for p in _PASSAGES if p.grade <= g), key=lambda p: -p.grade)


def choose(grade: int, history: Sequence[Tuple[str, str, bool]] = (),
           rng: Optional[random.Random] = None) -> Passage:
    """Next passage: unread ones (own grade first), then ones with questions missed and not put right since, then
    the one read longest ago. ``history``: (skill, item id, is_correct), newest first."""
    rng = rng or random.Random()
    passages = passages_for_grade(grade)
    order = []                                   # passage ids, most recently read first
    for _, item_id, _ in history:
        pid = item_id.split(":", 1)[0]
        if pid not in order:
            order.append(pid)
    unread = [p for p in passages if p.id not in order]
    if unread:
        top = unread[0].grade
        return rng.choice([p for p in unread if p.grade == top])
    missed = {i.split(":", 1)[0] for i in missed_lately(history)}
    with_missed = [p for p in passages if p.id in missed and p.id != order[0]]
    if with_missed:
        return rng.choice(with_missed)
    by_age = sorted(passages, key=lambda p: -order.index(p.id))
    return by_age[0]
