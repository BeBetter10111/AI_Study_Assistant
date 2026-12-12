"""Tiếng Anh for young learners (from lớp 1): first words, learnt by ear and by picture.

A child in lớp 1 cannot read English (nor, in the first term, much Vietnamese), so English here is heard, never
read: each word has a picture (an emoji) and its Vietnamese meaning.
* **Học từ** (``GET /api/kids/english/words``): the words of a topic as picture cards; a tap says the English word,
  then its meaning in Vietnamese.
* **Luyện nghe** (the ``english`` bank, on the engine of app/kids/tv_practice.py): the child hears a word and picks
  its picture among three. Missed words come back next time and the parent's report shows each topic.

The words live in ``english_topics/lop<grade>.json``: a topic is ``{"code": "en_…", "title", "label", "parent_tip",
"words": [[word, picture, meaning], …]}``. Items are written by hand, never by the LLM. An item's id is
``<topic>:<index>`` in its list, and the two wrong pictures of an item come from words before it when it has three
before it (from the first words otherwise), so **only append words**, and never change a topic's code: stored answers
refer to the ids and to the choices.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.kids.tv_practice import Bank, BankFileError, Item, Topic

DATA_DIR = Path(__file__).parent / "english_topics"
ASK = "Em nghe rồi chọn hình đúng nhé!"
RULE = "Bấm 🔊 để nghe lại từ, rồi nhìn kĩ từng hình."
MIN_WORDS = 4

_CODE = re.compile(r"^en_[a-z0-9_]{1,29}$")
_KEYS = {"code", "title", "label", "parent_tip", "mistake", "words"}


@dataclass(frozen=True)
class Word:
    word: str          # English, as said: "cat", "good morning"
    picture: str       # an emoji: "🐱"
    meaning: str       # Vietnamese: "con mèo"


@dataclass(frozen=True)
class WordTopic:
    code: str
    title: str
    words: Tuple[Word, ...]


def _wrong_pictures(words: List[Word], i: int) -> List[str]:
    """Two pictures of other words of the topic: the words 1 and 3 before (fixed once written), else the first."""
    out: List[str] = []
    for j in (i - 1, i - 3, i + 1, i + 2, i - 2, i + 3):
        if 0 <= j < len(words) and j != i and words[j].picture not in out:
            out.append(words[j].picture)
        if len(out) == 2:
            return out
    raise BankFileError(f"not enough words for the choices of {words[i].word!r}")


def _text(value, where: str, what: str) -> str:
    if not isinstance(value, str) or not value.strip() or value.strip() != value:
        raise BankFileError(f"{where}: {what} must be a non-empty text without spaces around it")
    return value


def load(directory: Path = DATA_DIR) -> Tuple[List[Topic], List[WordTopic], Dict[str, Word]]:
    """The topics (for the practice engine), the word lists (for Học từ) and each item's word, checked."""
    topics: List[Topic] = []
    word_topics: List[WordTopic] = []
    word_of: Dict[str, Word] = {}
    seen: Dict[str, str] = {}
    files = sorted(directory.glob("lop*.json"))
    if not files:
        raise BankFileError(f"no lop*.json word file in {directory}")
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise BankFileError(f"{path.name}: not valid JSON: {exc}") from exc
        grade = data.get("grade") if isinstance(data, dict) else None
        if type(grade) is not int or not 1 <= grade <= 5 or path.stem != f"lop{grade}":
            raise BankFileError(f"{path.name}: \"grade\" must be the grade in the file name (1 to 5)")
        for n, raw in enumerate(data.get("topics") or []):
            where = f"{path.name}, topic {n + 1}"
            if not isinstance(raw, dict):
                raise BankFileError(f"{where}: a topic must be an object")
            code = raw.get("code")
            if not isinstance(code, str) or not _CODE.match(code):
                raise BankFileError(f"{where}: code {code!r} must look like en_ten_chu_de (a-z, 0-9, _)")
            where = f"{where} ({code})"
            if code in seen:
                raise BankFileError(f"{where}: code is already used in {seen[code]}")
            seen[code] = path.name
            unknown = set(raw) - _KEYS
            if unknown:
                raise BankFileError(f"{where}: unknown field(s) {', '.join(sorted(unknown))}")
            title, label = _text(raw.get("title"), where, "title"), _text(raw.get("label"), where, "label")
            tip = _text(raw.get("parent_tip"), where, "parent_tip")
            mistake = _text(raw.get("mistake", "chưa nhớ từ khi nghe"), where, "mistake")
            rows = raw.get("words")
            if not isinstance(rows, list) or len(rows) < MIN_WORDS:
                raise BankFileError(f"{where}: words must be a list of at least {MIN_WORDS} words")
            words: List[Word] = []
            for i, row in enumerate(rows):
                at = f"{where}, word {i + 1}"
                if not isinstance(row, list) or len(row) != 3:
                    raise BankFileError(f"{at}: a word is [word, picture, meaning]")
                w = Word(*(_text(x, at, part) for x, part in zip(row, ("word", "picture", "meaning"))))
                if any(w.word == o.word for o in words) or any(w.picture == o.picture for o in words):
                    raise BankFileError(f"{at}: {w.word!r} or its picture is already in this topic")
                words.append(w)
            items = []
            for i, w in enumerate(words):
                item = Item(f"{code}:{i}", code, w.word, (w.picture, *_wrong_pictures(words, i)), w.picture)
                items.append(item)
                word_of[item.id] = w
            topics.append(Topic(code, title, label, grade, RULE, tip, tuple(items), mistake=mistake, ask=ASK,
                                say="{text}", listen=True))
            word_topics.append(WordTopic(code, title, tuple(words)))
    return topics, word_topics, word_of


class _EnglishBank(Bank):
    """Each item says its English word; after a mistake, its picture, word and meaning."""

    def __init__(self, topics: List[Topic], word_of: Dict[str, Word]):
        self._word_of = word_of
        super().__init__("english", topics, unit="từ", error_code="english_word")

    def rule_for_item(self, it: Item) -> str:
        w = self._word_of[it.id]
        return f"{w.picture} “{w.word}” nghĩa là {w.meaning}."

    def meaning_for(self, it: Item) -> Optional[str]:
        return self._word_of[it.id].meaning


_TOPICS, WORD_TOPICS, _WORD_OF = load()
BANK = _EnglishBank(_TOPICS, _WORD_OF)
TOPICS: Dict[str, Topic] = BANK.topics
ITEMS: Dict[str, Item] = BANK.items


def word_topics_for_grade(grade: int) -> List[WordTopic]:
    taught = {t.code for t in BANK.topics_for_grade(grade)}
    return [t for t in WORD_TOPICS if t.code in taught]
