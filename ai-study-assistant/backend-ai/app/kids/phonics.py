"""Học vần (lớp 1): hearing and putting together the sounds of a tiếng, before a child can read whole sentences.

Lớp 1 spends its first term on học vần (CT GDPT 2018): the âm đầu of a tiếng, its vần, its dấu thanh, putting them
together (đánh vần: b – a – ba – huyền – bà), and recognising a written tiếng when it is heard. A six-year-old in
that term cannot read the questions yet, so every item is read aloud (``say``) and comes with a picture (an emoji
at the start of the text); in "Nghe và chọn" (``listen``) the word is only heard, never shown, and the child picks
it among written tiếng that differ by one tone or one vần.

The topics live in ``phonics_topics/lop1.json`` (file format: app/kids/spelling.py; ``say`` and ``listen``:
app/kids/tv_practice.py). Items are written by hand, never by the LLM; **only append to the lists**, and never change
a topic's code (ids are ``<topic>:<index>``). Sessions, marking and storage: app/kids/tv_practice.py.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, Tuple

from app.kids.tv_practice import Bank, Item, Topic, load_topics

DATA_DIR = Path(__file__).parent / "phonics_topics"

_TOPICS: Tuple[Topic, ...] = load_topics(DATA_DIR)

BANK = Bank("phonics", _TOPICS, unit="tiếng", error_code="phonics")
TOPICS: Dict[str, Topic] = BANK.topics
ITEMS: Dict[str, Item] = BANK.items
