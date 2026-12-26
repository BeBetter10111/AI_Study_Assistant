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

import json
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

SESSION_SIZE = 10
MAX_AGAIN = 4            # missed lately, asked again first
WEAK_SHARE = 0.4         # of the rest, at most this share from weak topics
PREDICT_TARGET = 0.75    # with Elo: the chance of a right answer a new item should have (app/kids/elo.py)
PREDICT_BUCKET = 0.05    # chances this close count as equal (random order among them)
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
    say: Optional[str] = None    # read aloud with each item (see SAY_FIELDS): "Tiếng {word} có vần gì?"
    listen: bool = False         # the child hears the text instead of reading it, and picks what they heard

    def taught(self, grade: int) -> bool:
        return self.grade <= grade and (self.last_grade is None or grade <= self.last_grade)


SAY_FIELDS = ("full", "word", "text", "answer")


def marked_word(text: str) -> Optional[str]:
    """The word between the two ``MARK`` of a text, or None."""
    parts = text.split(MARK)
    return parts[1] if len(parts) == 3 else None


def say_text(template: str, it: Item) -> str:
    """What the speech engine reads for ``it``: ``template`` with {full} (the text written right), {word} (the marked
    word), {text} (the text, gap left out) and {answer}. KeyError for a field that is not one of these (or {word} on
    an item without a marked word)."""
    word = marked_word(it.text)
    fields = {
        "full": it.full if GAP in it.text else plain(it.text),
        "text": " ".join(plain(it.text).replace(GAP, " ").split()),
        "answer": it.answer,
    }
    if word is not None:
        fields["word"] = word
    return template.format_map(fields)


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


# --- topics kept in files ------------------------------------------------------------------------------------------
class BankFileError(ValueError):
    """A topic file that cannot be served: says which file, topic and item, and what is wrong."""


_CODE = re.compile(r"^tv_[a-z0-9_]{1,30}$")
_TOPIC_KEYS = {"code", "title", "label", "rule", "parent_tip", "mistake", "ask", "last_grade", "options", "items",
               "say", "listen"}


def _text(value, where: str, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BankFileError(f"{where}: {what} must be a non-empty text")
    return value


def _topic_from(raw, grade: int, where: str, need_gap: bool) -> Topic:
    if not isinstance(raw, dict):
        raise BankFileError(f"{where}: a topic must be an object")
    code = raw.get("code")
    if not isinstance(code, str) or not _CODE.match(code):
        raise BankFileError(f"{where}: code {code!r} must look like tv_ten_chu_de (a-z, 0-9, _)")
    where = f"{where} ({code})"
    unknown = set(raw) - _TOPIC_KEYS
    if unknown:
        raise BankFileError(f"{where}: unknown field(s) {', '.join(sorted(unknown))}")
    title, label = _text(raw.get("title"), where, "title"), _text(raw.get("label"), where, "label")
    rule, tip = _text(raw.get("rule"), where, "rule"), _text(raw.get("parent_tip"), where, "parent_tip")
    mistake = _text(raw.get("mistake"), where, "mistake")
    ask = raw.get("ask")
    if ask is not None:
        _text(ask, where, "ask")
    say = raw.get("say")
    if say is not None:
        _text(say, where, "say")
    listen = raw.get("listen", False)
    if type(listen) is not bool:
        raise BankFileError(f"{where}: listen must be true or false")
    if listen and say is None:
        raise BankFileError(f"{where}: a listen topic needs say (what the child hears)")
    last_grade = raw.get("last_grade")
    if last_grade is not None and (type(last_grade) is not int or not grade <= last_grade <= 5):
        raise BankFileError(f"{where}: last_grade must be a grade from {grade} to 5")
    shared = raw.get("options")
    if shared is not None and (not isinstance(shared, list) or len(shared) < 2
                               or not all(isinstance(o, str) and o.strip() == o != "" for o in shared)
                               or len(set(shared)) != len(shared)):
        raise BankFileError(f"{where}: options must be at least 2 different texts")
    rows = raw.get("items")
    if not isinstance(rows, list) or not rows:
        raise BankFileError(f"{where}: items must be a non-empty list")
    items, texts = [], set()
    for i, row in enumerate(rows):
        at = f"{where}, item {i + 1}"
        if not isinstance(row, list) or not all(isinstance(x, str) and x.strip() == x != "" for x in row):
            raise BankFileError(f"{at}: an item must be a list of texts, without spaces around them")
        if shared is not None:
            if len(row) != 2:
                raise BankFileError(f"{at}: with the topic's options an item is [text, answer]")
            text, answer, options = row[0], row[1], tuple(shared)
        else:
            if len(row) < 3:
                raise BankFileError(f"{at}: an item is [text, right, wrong, ...] (or give the topic options)")
            text, answer, options = row[0], row[1], tuple(row[1:])
        if answer not in options:
            raise BankFileError(f"{at}: answer {answer!r} is not one of the options {list(options)}")
        if len(set(options)) != len(options):
            raise BankFileError(f"{at}: the choices must differ")
        if text.count(MARK) not in (0, 2) or text.count(GAP) > 1 or (need_gap and text.count(GAP) != 1):
            raise BankFileError(f"{at}: {text!r} must have {'exactly one' if need_gap else 'at most one'} "
                                f"gap {GAP!r} (and a marked word between two {MARK!r}, if any)")
        if text in texts:
            raise BankFileError(f"{at}: {text!r} is already in this topic")
        texts.add(text)
        item = Item(f"{code}:{i}", code, text, options, answer)
        if say is not None:
            try:
                say_text(say, item)
            except (KeyError, IndexError, ValueError) as exc:
                raise BankFileError(f"{at}: say {say!r} cannot be read for this item "
                                    f"(fields: {', '.join('{' + f + '}' for f in SAY_FIELDS)})") from exc
        items.append(item)
    return Topic(code, title, label, grade, rule, tip, tuple(items), mistake=mistake, ask=ask, last_grade=last_grade,
                 say=say, listen=listen)


def load_topics(directory: Path, need_gap: bool = False) -> Tuple[Topic, ...]:
    """Every topic of ``lop<grade>.json`` in ``directory`` (the grade it is first taught), grade by grade."""
    files = sorted(directory.glob("lop*.json"))
    if not files:
        raise BankFileError(f"no lop*.json topic file in {directory}")
    topics: List[Topic] = []
    seen: Dict[str, str] = {}
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise BankFileError(f"{path.name}: not valid JSON: {exc}") from exc
        grade = data.get("grade") if isinstance(data, dict) else None
        if type(grade) is not int or not 1 <= grade <= 5 or path.stem != f"lop{grade}":
            raise BankFileError(f"{path.name}: \"grade\" must be the grade in the file name (1 to 5)")
        raws = data.get("topics")
        if not isinstance(raws, list):
            raise BankFileError(f"{path.name}: \"topics\" must be a list")
        for n, raw in enumerate(raws):
            t = _topic_from(raw, grade, f"{path.name}, topic {n + 1}", need_gap)
            if t.code in seen:
                raise BankFileError(f"{path.name}: code {t.code} is already used in {seen[t.code]}")
            seen[t.code] = path.name
            topics.append(t)
    return tuple(sorted(topics, key=lambda t: t.grade))


def dump_topics(grade: int, topics: Sequence[dict]) -> str:
    """A topic file's text, one item a line, so a file stays easy to read and to add to by hand."""
    def line(value) -> str:
        return json.dumps(value, ensure_ascii=False)

    parts = []
    for t in topics:
        fields = [f'      "{k}": {line(v)}' for k, v in t.items() if k != "items"]
        rows = ",\n".join(f"        {line(r)}" for r in t["items"])
        fields.append(f'      "items": [\n{rows}\n      ]')
        parts.append("    {\n" + ",\n".join(fields) + "\n    }")
    return f'{{\n  "grade": {grade},\n  "topics": [\n' + ",\n".join(parts) + "\n  ]\n}\n"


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
    def __init__(self, name: str, topics: Sequence[Topic], unit: str, error_code: str, say: Optional[str] = None):
        self.name = name
        self.say = say                        # read aloud with an item whose topic has no say of its own
        self.unit = unit                      # what an item is, for the child: "từ", "câu"
        self.error_code = error_code
        self.topics: Dict[str, Topic] = {t.code: t for t in topics}
        self.items: Dict[str, Item] = {it.id: it for t in topics for it in t.items}
        assert len(self.topics) == len(topics) and len(self.items) == sum(len(t.items) for t in topics)
        for it in self.items.values():
            self.say_for(it)                  # a template that cannot be read fails at start-up, not in a session

    def is_skill(self, skill: str) -> bool:
        return skill in self.topics

    def topics_for_grade(self, grade: int) -> List[Topic]:
        """Topics a learner of ``grade`` is taught now (cấp 2+ learners: those of lớp 5)."""
        return [t for t in self.topics.values() if t.taught(min(grade, 5))]

    def rule_for(self, skill: str) -> str:
        return self.topics[skill].rule

    def ask_for(self, skill: str) -> Optional[str]:
        return self.topics[skill].ask

    def rule_for_item(self, it: Item) -> str:
        """What is shown after a wrong answer: the topic's rule (a bank may say something about the item itself)."""
        return self.rule_for(it.skill)

    def meaning_for(self, it: Item) -> Optional[str]:
        """The meaning of the item's word, for a bank of foreign words (Tiếng Anh); None elsewhere."""
        return None

    def listen_for(self, skill: str) -> bool:
        return self.topics[skill].listen

    def say_for(self, it: Item) -> Optional[str]:
        """What to read aloud with ``it`` (the topic's say, else the bank's), or None."""
        template = self.topics[it.skill].say or self.say
        return say_text(template, it) if template else None

    def build_session(self, grade: int, topic: Optional[str], history: Sequence[Tuple[str, str, bool]] = (),
                      rng: Optional[random.Random] = None, size: int = SESSION_SIZE,
                      predict: Optional[Callable[[Item], float]] = None) -> List[Item]:
        """``size`` items for the grade (or one topic): missed items again first, then weak topics, then the rest.

        ``history``: (skill, item id, is_correct) of the learner's recent answers, newest first. Raises KeyError for
        a topic the grade is not taught (or when the grade has no topic at all).
        ``predict``: the learner's chance of getting an item right (app/kids/elo.py). Given, the new items are
        ordered by how close that chance is to ``PREDICT_TARGET`` before "never yet right"; None = that order only.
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
            # Never-yet-right items first, in random order (by Elo: the items nearest the target chance first).
            items = [it for it in items if it.id not in taken]
            rng.shuffle(items)
            if predict is None:
                return sorted(items, key=lambda it: it.id in right_before)
            return sorted(items, key=lambda it: (round(abs(predict(it) - PREDICT_TARGET) / PREDICT_BUCKET),
                                                 it.id in right_before))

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
