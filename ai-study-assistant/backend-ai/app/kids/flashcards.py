"""Review cards (thẻ ghi nhớ) for school learners: a Leitner box schedule over arithmetic facts.

Where cards come from:
* **mistakes** — every sum answered wrongly on a worksheet becomes a card (app/api/endpoints/kids_practice.py), so the
  facts a learner actually gets wrong come back until they stick;
* **decks** — built-in sets the learner adds: bảng cộng / trừ trong phạm vi 10, cộng / trừ qua 10, bảng nhân, bảng
  chia. New deck cards are spread over the following days (``NEW_PER_DAY``) so a 45-card deck does not land at once.

Schedule (Leitner, 5 boxes): a right answer moves the card one box up and it comes back after ``INTERVAL_DAYS`` of
its new box; a wrong answer sends it back to box 1, due tomorrow. A card right again in the last box is "mastered"
and only comes back after ``MASTERED_DAYS``. Boxes are easy to explain to a child and to a parent ("con đã thuộc
12/20 thẻ bảng nhân 7"), which matters more here than the finer tuning of SM-2.

Everything here is pure (no database), so it is tested directly.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, List, Tuple

from app.kids import worksheet as ws

TOP_BOX = 5
INTERVAL_DAYS = {1: 1, 2: 2, 3: 4, 4: 7, 5: 14}
MASTERED_DAYS = 30
SESSION_SIZE = 10        # cards in one day's review
NEW_PER_DAY = 5          # new deck cards introduced per day


def after_review(box: int, correct: bool, today: date) -> Tuple[int, date]:
    """(new box, next due date) after one review."""
    if not correct:
        return 1, today + timedelta(days=1)
    if box >= TOP_BOX:
        return TOP_BOX, today + timedelta(days=MASTERED_DAYS)
    new_box = box + 1
    return new_box, today + timedelta(days=INTERVAL_DAYS[new_box])


def new_card_due_dates(count: int, today: date) -> List[date]:
    """Due dates for ``count`` new deck cards: ``NEW_PER_DAY`` today, the next ones on the following days."""
    return [today + timedelta(days=i // NEW_PER_DAY) for i in range(count)]


# --- built-in decks --------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Deck:
    code: str
    title: str
    grade: int                      # first grade the deck is offered to (CT 2018)
    sums: Tuple[Tuple[str, int, int], ...]

    @property
    def fronts(self) -> List[str]:
        return [ws.format_sum(op, a, b) for op, a, b in self.sums]


def _build_decks() -> Dict[str, Deck]:
    decks = [
        Deck("add_10", "Cộng trong phạm vi 10", 1,
             tuple(("add", a, b) for a in range(1, 10) for b in range(1, a + 1) if a + b <= 10)),
        Deck("sub_10", "Trừ trong phạm vi 10", 1,
             tuple(("sub", a, b) for a in range(2, 11) for b in range(1, a))),
        Deck("add_carry_20", "Cộng qua 10 (trong phạm vi 20)", 2,
             tuple(("add", a, b) for a in range(2, 10) for b in range(2, a + 1) if a + b > 10)),
        Deck("sub_borrow_20", "Trừ qua 10 (trong phạm vi 20)", 2,
             tuple(("sub", a, b) for a in range(11, 19) for b in range(2, 10) if a % 10 < b and a - b <= 9)),
    ]
    for n in range(2, 10):
        grade = 2 if n in (2, 5) else 3
        decks.append(Deck(f"mul_{n}", f"Bảng nhân {n}", grade, tuple(("mul", n, k) for k in range(1, 11))))
        decks.append(Deck(f"div_{n}", f"Bảng chia {n}", grade, tuple(("div", n * k, n) for k in range(1, 11))))
    return {d.code: d for d in decks}


DECKS: Dict[str, Deck] = _build_decks()


def decks_for_grade(grade: int) -> List[Deck]:
    """Decks a learner of ``grade`` has been taught (cấp 2+ learners see every deck)."""
    return [d for d in DECKS.values() if d.grade <= grade]


def box_label(box: int) -> str:
    return {1: "🌱", 2: "🌿", 3: "🪴", 4: "🌳", 5: "🏆"}.get(box, "🌱")
