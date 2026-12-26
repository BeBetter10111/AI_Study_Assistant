"""Nhẩm nhanh: one-minute timed rounds on the built-in fact decks, so basic facts become automatic.

Knowing that 7 + 5 = 12 is not the same as *recalling it instantly*; until the basic facts (bảng cộng / trừ trong
phạm vi 20, bảng nhân / chia) are automatic, every longer sum costs a child working memory. A round is
``ROUND_SECONDS`` long on one deck of app/kids/flashcards.py (only the decks the grade has been taught); the web app
shows one fact at a time and checks it instantly, then sends every answer with its time in milliseconds.

The server re-checks the answers (the client's marks are not trusted), keeps the round for the learner's best score,
records each answer per skill (``source="drill"``, so the parent's skill report sees it) and turns
* a wrong fact into a review card (back to box 1, like a worksheet mistake), and
* a right but slow fact (over ``SLOW_MS``) into a review card if it has none — known, but not yet automatic.

Everything here is pure (no database), so it is tested directly.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

from app.kids import flashcards as fc
from app.kids import worksheet as ws

ROUND_SECONDS = 60
ROUND_SIZE = 80          # more facts than anyone answers in a minute; the deck repeats, never twice in a row
MAX_ANSWERS = 150
SLOW_MS = 4000           # right, but slower than this: not automatic yet
MAX_MS = ROUND_SECONDS * 1000


def deck_for(code: str, grade: int) -> Optional[fc.Deck]:
    deck = fc.DECKS.get(code)
    return deck if deck is not None and deck in fc.decks_for_grade(grade) else None


def build_round(deck: fc.Deck, rng: Optional[random.Random] = None, size: int = ROUND_SIZE) -> List[Dict]:
    """``size`` facts of the deck: shuffled passes through the whole deck, no fact twice in a row."""
    rng = rng or random.Random()
    out: List[Dict] = []
    while len(out) < size:
        batch = list(deck.sums)
        rng.shuffle(batch)
        if out and len(batch) > 1 and ws.format_sum(*batch[0]) == out[-1]["q"]:
            batch[0], batch[-1] = batch[-1], batch[0]
        out += [{"q": ws.format_sum(op, a, b), "a": ws.answer_of(op, a, b)} for op, a, b in batch]
    return out[:size]


@dataclass
class Answer:
    q: str
    given: Optional[int]
    ms: int


@dataclass
class Scored:
    op: str
    a: int
    b: int
    q: str
    given: Optional[int]
    expected: int
    correct: bool
    ms: int


@dataclass
class RoundResult:
    answers: List[Scored]
    correct: int
    answered: int
    missed: List[Tuple[str, int]] = field(default_factory=list)   # (fact, right answer), each once
    slow: List[str] = field(default_factory=list)                 # right but slow, each once (not also missed)


def score(deck: fc.Deck, answers: Iterable[Answer]) -> RoundResult:
    """Check a round's answers; ValueError if a fact is not from the deck."""
    fronts = set(deck.fronts)
    scored: List[Scored] = []
    for ans in answers:
        if ans.q not in fronts:
            raise ValueError(f"Not a fact of deck {deck.code!r}: {ans.q!r}")
        op, a, b = ws.parse_sum(ans.q)
        expected = ws.answer_of(op, a, b)
        scored.append(Scored(op, a, b, ans.q, ans.given, expected, ans.given == expected,
                             max(0, min(int(ans.ms), MAX_MS))))
    missed: Dict[str, int] = {}
    slow: Dict[str, None] = {}
    for s in scored:
        if not s.correct:
            missed.setdefault(s.q, s.expected)
    for s in scored:
        if s.correct and s.ms > SLOW_MS and s.q not in missed:
            slow.setdefault(s.q, None)
    answered = sum(1 for s in scored if s.given is not None)
    return RoundResult(scored, sum(s.correct for s in scored), answered, list(missed.items()), list(slow))


def message(correct: int, best_before: Optional[int]) -> str:
    if correct == 0:
        return "Không sao đâu! Em thử lại thật bình tĩnh nhé. 💪"
    if best_before is None:
        return f"Lần đầu em nhẩm đúng {correct} phép trong 1 phút. Lần sau mình thử vượt kỷ lục này nhé! 🚀"
    if correct > best_before:
        return f"🏆 Kỷ lục mới! Em nhẩm đúng {correct} phép, hơn kỷ lục cũ {correct - best_before} phép!"
    return f"Em nhẩm đúng {correct} phép. Kỷ lục của em là {best_before} — luyện thêm chút nữa là vượt được! ✨"
