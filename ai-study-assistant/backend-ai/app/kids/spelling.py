"""Chính tả: short practice sessions on the spellings Vietnamese pupils mix up, with the rule (or mẹo) for each.

Spelling is where primary pupils lose the most marks in Tiếng Việt, and it is learnt by rule and by repetition, not
by explanation, so it is practised here like the arithmetic facts: a short session, instant marking, the rule right
after a mistake, and the words a learner got wrong coming back next time until they are right.

Topics (CT GDPT 2018, the grade a topic is first taught):
* lớp 1 — c / k, g / gh, ng / ngh: a rule (k, gh, ngh before i, e, ê);
* lớp 2 — ch / tr, s / x, l / n, r / d / gi (dialect pairs: learnt word by word, with mẹo), dấu hỏi / dấu ngã;
* lớp 3 — vần an / ang, at / ac.

Each item is a short phrase with one gap (``_``) and the choices for it: a letter (``con _âu``: ch / tr) or, for
tones and rhymes, the whole word (``Bé uống _ mỗi sáng.``: sữa / sửa). Choosing beats typing at this age: the point
is telling the two spellings apart, and a tablet keyboard with Telex would test typing instead. Items are written by
hand, never by the LLM; an item's id is ``<skill>:<index>`` in its list, so **only append to the lists**, and never
change a topic's code: stored answers refer to the ids.

The topics live in ``spelling_topics/lop<grade>.json`` (the grade a topic is first taught), checked when loaded
(app/kids/tv_practice.py ``load_topics``): a file with a mistake stops the server from starting, with a message naming
the file, topic and item. A topic with ``"options"`` (a letter to choose: ``["c", "k"]``) has items ``[text,
answer]``; one without has items ``[text, right, wrong, ...]`` (a word to choose: ``["Bé uống _ mỗi sáng.", "sữa",
"sửa"]``).

Sessions, marking and storage are shared with luyện từ và câu: app/kids/tv_practice.py.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, Tuple

from app.kids.tv_practice import (  # noqa: F401  (re-exported for callers and tests)
    GAP,
    SESSION_SIZE,
    Bank,
    Item,
    Topic,
    fixed,
    load_topics,
    missed_lately,
    pick,
    shuffled_options,
    topic_states,
)


DATA_DIR = Path(__file__).parent / "spelling_topics"

_TOPICS: Tuple[Topic, ...] = load_topics(DATA_DIR, need_gap=True)

# Each item is read aloud written right (nghe – viết): the child hears the word and chooses how it is spelt.
BANK = Bank("spelling", _TOPICS, unit="từ", error_code="spelling", say="{full}")
TOPICS: Dict[str, Topic] = BANK.topics
ITEMS: Dict[str, Item] = BANK.items
ERROR_CODE = BANK.error_code
is_skill = BANK.is_skill
topics_for_grade = BANK.topics_for_grade
rule_for = BANK.rule_for
build_session = BANK.build_session
mark = BANK.mark
message = BANK.message
earns_star = BANK.earns_star
