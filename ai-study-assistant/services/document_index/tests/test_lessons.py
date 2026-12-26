"""Lesson detection in textbooks."""
from dataclasses import dataclass, field
from typing import Optional

from app import lessons


@dataclass
class _Chunk:
    content: str
    page_number: Optional[int] = None
    slide_number: Optional[int] = None
    section_title: Optional[str] = None
    chunk_index: int = 0
    extra: dict = field(default_factory=dict)


def test_tag_lessons_skips_toc_and_exercises():
    pages = [
        "Mục lục\nBài 1. Các số từ 0 đến 10\nBài 2. Nhiều hơn, ít hơn",   # table of contents
        "Bài 1. Các số từ 0 đến 10\nĐếm số quả táo.",
        "Luyện tập\nBài 1: Tính\nBài 2: Điền số",                          # exercises inside lesson 1
        "Chủ đề 2\nBài 2. Nhiều hơn, ít hơn\nSo sánh hai nhóm.",
        "Bài 3. Phép cộng\nGộp lại.",
    ]
    chunks = [_Chunk(content=p, page_number=i + 1, chunk_index=i) for i, p in enumerate(pages)]
    chunks.append(_Chunk(content="tóm tắt", page_number=5, chunk_index=99, extra={"is_summary": True}))

    lessons.tag_lessons(chunks)

    assert [c.extra.get("lesson") for c in chunks] == [None, "1", "1", "2", "3", "3"]
    assert chunks[4].extra["lesson_title"] == "Phép cộng"
