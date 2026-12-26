"""Luyện từ và câu: kinds of words, kinds of sentences, punctuation, and words of the same / opposite meaning.

Topics follow the CT GDPT 2018 programme (lớp 1 has no luyện từ và câu of its own):
* lớp 2–3 — từ chỉ sự vật / hoạt động / đặc điểm; câu giới thiệu / câu nêu hoạt động / câu nêu đặc điểm;
* lớp 2+  — dấu chấm, dấu chấm hỏi, dấu chấm than; từ trái nghĩa;
* lớp 3+  — câu kể / câu hỏi / câu cảm / câu khiến; dấu phẩy; từ đồng nghĩa (gần nghĩa);
* lớp 4+  — danh từ / động từ / tính từ (instead of sự vật / hoạt động / đặc điểm, on the same kind of sentences).

Every item is a short sentence with the word in question marked (``*mèo*``) or a gap for the punctuation mark, so
the word is judged in its sentence, as at school. Items are written by hand, never by the LLM; **only append to the
lists**, and never change a topic's code (ids are ``<topic>:<index>``). Sessions, marking and storage:
app/kids/tv_practice.py.

The topics live in ``grammar_topics/lop<grade>.json`` (the grade a topic is first taught), checked when loaded
(``load_topics``; the file format is in app/kids/spelling.py). A sentence added to ``tv_word_kind`` is added to the
end of ``tv_pos`` too, with the part of speech for its kind (sự vật → danh từ, hoạt động → động từ, đặc điểm →
tính từ): lớp 4 meets the same sentences again (tests/test_grammar.py checks the two lists agree).
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, Tuple

from app.kids.tv_practice import Bank, Item, Topic, load_topics

DATA_DIR = Path(__file__).parent / "grammar_topics"

_TOPICS: Tuple[Topic, ...] = load_topics(DATA_DIR)

BANK = Bank("words", _TOPICS, unit="câu", error_code="word_sentence")
TOPICS: Dict[str, Topic] = BANK.topics
ITEMS: Dict[str, Item] = BANK.items
