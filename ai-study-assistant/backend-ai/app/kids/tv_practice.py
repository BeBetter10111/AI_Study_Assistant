"""Tiếng Việt practice by choosing: the engine shared by chính tả (app/kids/spelling.py) and luyện từ và câu
(app/kids/grammar.py).

An item is a short text and two to four choices, one of them right:
* with a gap (``GAP``): the choice fills it — ``con _âu`` (ch / tr), ``Bạn tên là gì_`` (. / ? / !);
* with a marked word (``*mèo*``): the question is about that word — sự vật / hoạt động / đặc điểm, a word of
  opposite meaning;
* with neither: the question is about the whole text — câu kể / hỏi / cảm / khiến.

Items are written by hand, never by the LLM. An item's id is ``<topic>:<index>`` in its list, so **only append to
the lists**: stored answers refer to the ids.

A session (``SESSION_SIZE`` items) brings back first the items the learner missed lately and has not got right since
(``MAX_AGAIN``), then items of their weak topics (``WEAK_SHARE``), then the rest, never-yet-right items first; the
order is shuffled (interleaving). Answers are stored in ``skill_attempts`` with the topic as the skill (``tv_*``) and
the item id as the question, so the next session and the parent's skill report see them.

Everything here is pure (no database), so it is tested directly.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

SESSION_SIZE = 10
MAX_AGAIN = 4            # missed lately, asked again first
WEAK_SHARE = 0.4         # of the rest, at most this share from weak topics
WINDOW, WEAK_MIN, WEAK_ACC = 10, 3, 70
STAR_SHARE = 0.8         # a star for at least this share right
GAP = "_"
MARK = "*"


def plain(text: str) -> str:
    return text.replace(MARK, "")


@dataclass(frozen=True)
class Item:
    id: str
    skill: str
    text: str
    options: Tuple[str, ...]
    answer: str

    @property
    def full(self) -> str:
        """The text written right: the gap filled, or "text → answer"."""
        if GAP in self.text:
            return plain(self.text.replace(GAP, self.answer))
        return f"{plain(self.text)} → {self.answer}"

    def index_of(self, choice: Optional[str]) -> Optional[int]:
        try:
            return self.options.index((choice or "").strip())
        except ValueError:
            return None


@dataclass(frozen=True)
class Topic:
    code: str
    title: str                   # for the child: "ch hay tr?"
    label: str                   # for the parent's report: "Chính tả: ch / tr"
    grade: int                   # first grade it is taught (CT GDPT 2018)
    rule: str                    # shown to the child after a mistake
    parent_tip: str
    items: Tuple[Item, ...]
    mistake: str = ""            # the mistake in a parent's words: "viết sai ch / tr"
    ask: Optional[str] = None    # the question above each item: "Từ in đậm là từ chỉ gì?"
    last_grade: Optional[int] = None   # replaced by another topic after this grade

    def taught(self, grade: int) -> bool:
        return self.grade <= grade and (self.last_grade is None or grade <= self.last_grade)


def _check(code: str, text: str, options: Sequence[str], answer: str) -> None:
    assert text.count(GAP) <= 1 and text.count(MARK) in (0, 2), (code, text)
    assert answer in options and len(set(options)) == len(options), (code, text)


def fixed(code: str, options: Sequence[str], rows: Sequence[Tuple[str, str]]) -> Tuple[Item, ...]:
    """Rows of (text, answer), all with the same choices."""
    out = []
    for i, (text, answer) in enumerate(rows):
        _check(code, text, options, answer)
        out.append(Item(f"{code}:{i}", code, text, tuple(options), answer))
    return tuple(out)


def pick(code: str, rows: Sequence[Tuple[str, ...]]) -> Tuple[Item, ...]:
    """Rows of (text, right, wrong, ...): each with its own choices."""
    out = []
    for i, (text, right, *wrong) in enumerate(rows):
        options = (right, *wrong)
        _check(code, text, options, right)
        out.append(Item(f"{code}:{i}", code, text, options, right))
    return tuple(out)


# --- what the history says ------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class TopicState:
    answered: int
    correct: int

    @property
    def accuracy(self) -> int:
        return round(100 * self.correct / self.answered) if self.answered else 0

    @property
    def weak(self) -> bool:
        return self.answered >= WEAK_MIN and self.accuracy < WEAK_ACC


def topic_states(rows: Iterable[Tuple[str, str, bool]]) -> Dict[str, TopicState]:
    """``rows``: (skill, item id, is_correct), newest first; the last ``WINDOW`` answers of each topic count."""
    seen: Dict[str, List[bool]] = {}
    for skill, _, ok in rows:
        answers = seen.setdefault(skill, [])
        if len(answers) < WINDOW:
            answers.append(bool(ok))
    return {s: TopicState(len(a), sum(a)) for s, a in seen.items()}


def missed_lately(rows: Iterable[Tuple[str, str, bool]]) -> List[str]:
    """Item ids whose latest answer is wrong (not put right since), most recent first."""
    latest: Dict[str, bool] = {}
    for _, item_id, ok in rows:
        latest.setdefault(item_id, bool(ok))
    return [i for i, ok in latest.items() if not ok]


def _spread(items: List[Item]) -> List[Item]:
    """Round-robin over the topics (keeping each topic's order), so a mixed session mixes topics."""
    by_topic: Dict[str, List[Item]] = {}
    for it in items:
        by_topic.setdefault(it.skill, []).append(it)
    out: List[Item] = []
    queues = list(by_topic.values())
    while any(queues):
        for q in queues:
            if q:
                out.append(q.pop(0))
    return out


def shuffled_options(it: Item, rng: random.Random) -> List[str]:
    options = list(it.options)
    rng.shuffle(options)
    return options


@dataclass(frozen=True)
class Marked:
    item: Item
    given: Optional[str]
    correct: bool


# --- a bank of topics -----------------------------------------------------------------------------------------------
class Bank:
    def __init__(self, name: str, topics: Sequence[Topic], unit: str, error_code: str):
        self.name = name
        self.unit = unit                      # what an item is, for the child: "từ", "câu"
        self.error_code = error_code
        self.topics: Dict[str, Topic] = {t.code: t for t in topics}
        self.items: Dict[str, Item] = {it.id: it for t in topics for it in t.items}
        assert len(self.topics) == len(topics) and len(self.items) == sum(len(t.items) for t in topics)

    def is_skill(self, skill: str) -> bool:
        return skill in self.topics

    def topics_for_grade(self, grade: int) -> List[Topic]:
        """Topics a learner of ``grade`` is taught now (cấp 2+ learners: those of lớp 5)."""
        return [t for t in self.topics.values() if t.taught(min(grade, 5))]

    def rule_for(self, skill: str) -> str:
        return self.topics[skill].rule

    def ask_for(self, skill: str) -> Optional[str]:
        return self.topics[skill].ask

    def build_session(self, grade: int, topic: Optional[str], history: Sequence[Tuple[str, str, bool]] = (),
                      rng: Optional[random.Random] = None, size: int = SESSION_SIZE) -> List[Item]:
        """``size`` items for the grade (or one topic): missed items again first, then weak topics, then the rest.

        ``history``: (skill, item id, is_correct) of the learner's recent answers, newest first. Raises KeyError for
        a topic the grade is not taught (or when the grade has no topic at all).
        """
        rng = rng or random.Random()
        topics = self.topics_for_grade(grade)
        if topic is not None:
            topics = [t for t in topics if t.code == topic]
        if not topics:
            raise KeyError(topic)
        pool = [it for t in topics for it in t.items]
        in_pool = {it.id for it in pool}
        size = min(size, len(pool))

        chosen: List[Item] = [self.items[i] for i in missed_lately(history) if i in in_pool][:MAX_AGAIN]
        taken = {it.id for it in chosen}

        states = topic_states(history)
        weak = {t.code for t in topics if states.get(t.code) and states[t.code].weak}
        right_before = {i for _, i, ok in history if ok}

        def fresh(items: Iterable[Item]) -> List[Item]:
            # Never-yet-right items first, in random order.
            items = [it for it in items if it.id not in taken]
            rng.shuffle(items)
            return sorted(items, key=lambda it: it.id in right_before)

        if weak and len(topics) > 1:
            quota = max(1, round(WEAK_SHARE * (size - len(chosen))))
            for it in fresh(it for it in pool if it.skill in weak)[:quota]:
                chosen.append(it)
                taken.add(it.id)
        rest = fresh(pool)
        if len(topics) > 1:
            rest = _spread(rest)
        chosen += rest[:size - len(chosen)]
        rng.shuffle(chosen)
        return chosen

    def mark(self, answers: Iterable[Tuple[str, Optional[str]]]) -> List[Marked]:
        """(item id, chosen option) pairs → marked answers; ValueError for an item not in this bank."""
        out = []
        for item_id, given in answers:
            it = self.items.get(item_id)
            if it is None:
                raise ValueError(f"Unknown {self.name} item {item_id!r}")
            given = (given or "").strip() or None
            out.append(Marked(it, given, given == it.answer))
        return out

    def message(self, correct: int, total: int) -> str:
        unit = self.unit
        if total == 0:
            return "Em chưa làm câu nào. Mình làm lại nhé! 💪"
        if correct == total:
            return f"Tuyệt vời! Em làm đúng cả {total} {unit}! 🌟"
        if correct >= STAR_SHARE * total:
            return f"Giỏi lắm! Em đúng {correct}/{total} {unit}. Nhớ lại các {unit} còn sai nhé! ✨"
        return (f"Em đúng {correct}/{total} {unit}. Đọc lại mẹo rồi luyện thêm một lượt nữa nhé, "
                f"em sẽ nhớ nhanh thôi! 💪")

    @staticmethod
    def earns_star(correct: int, total: int) -> bool:
        return total >= 5 and correct >= STAR_SHARE * total
