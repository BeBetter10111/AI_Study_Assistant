"""VectorStoreManager.expand_textbook_continuations with an in-memory stand-in for Qdrant."""
from types import SimpleNamespace

import pytest

from app.rag.vector_store import VectorStoreManager

PUBLISHED = {"tv": 1, "math": 1, "a": 1, "b": 1, "p": 1}


@pytest.fixture(autouse=True)
def plain_filters(monkeypatch):
    """conftest may stub qdrant models with no-op factories: use plain objects the fake client can read."""
    from qdrant_client.http import models

    monkeypatch.setattr(models, "Filter", lambda must=None, should=None, must_not=None:
                        SimpleNamespace(must=must or [], should=should or [], must_not=must_not or []), raising=False)
    monkeypatch.setattr(models, "FieldCondition", lambda key, match: SimpleNamespace(key=key, match=match),
                        raising=False)
    monkeypatch.setattr(models, "MatchValue", lambda value: SimpleNamespace(value=value), raising=False)


def _payload(doc, idx, content, library=True, summary=False):
    return {"document_id": doc, "chunk_index": idx, "content": content, "library": library, "is_summary": summary}


class FakeClient:
    def __init__(self, payloads):
        self.payloads = payloads
        self.calls = 0

    def scroll(self, collection_name, scroll_filter, limit, with_payload, with_vectors):
        self.calls += 1
        conds = {c.key: c.match.value for c in scroll_filter.must if getattr(c, "key", None)}
        points = [SimpleNamespace(payload=p) for p in self.payloads
                  if p["document_id"] == conds["document_id"] and p["chunk_index"] == conds["chunk_index"]]
        return points, None


def _store(payloads):
    store = object.__new__(VectorStoreManager)
    store._client = FakeClient(payloads)
    store.collection_name = "test"
    store._ensure_collection = lambda: None
    return store


def _hit(doc, idx, content, **kw):
    return {**_payload(doc, idx, content, **kw), "score": 0.9}


def test_next_chunk_inserted_after_its_hit():
    store = _store([_payload("tv", 91, "Mỗi khi nhìn thấy anh, chúng tôi đều bỏ chạy vì anh hay gây gổ.")])
    hits = [_hit("tv", 90, "Câu hỏi của sói. Sói túm lấy sóc."), _hit("math", 3, "5 + 3")]
    out = store.expand_textbook_continuations(hits, max_extra=2, published=PUBLISHED)
    assert [(h["document_id"], h["chunk_index"]) for h in out] == [("tv", 90), ("tv", 91), ("math", 3)]
    assert out[1]["expanded"] is True


def test_budget_present_chunks_and_non_library_hits():
    store = _store([_payload("a", 2, "next of a"), _payload("b", 6, "next of b"), _payload("p", 1, "next of p")])
    hits = [_hit("a", 1, "a1"), _hit("a", 2, "already here"), _hit("p", 0, "personal", library=False),
            _hit("b", 5, "b5")]
    out = store.expand_textbook_continuations(hits, max_extra=1, published=PUBLISHED)
    # a1's next chunk is already a hit; the personal document is not expanded; budget 1 goes to b5
    assert [(h["document_id"], h["chunk_index"]) for h in out] == [("a", 1), ("a", 2), ("p", 0), ("b", 5), ("b", 6)]


def test_disabled_or_no_library_hits_does_not_query():
    store = _store([])
    hits = [_hit("p", 0, "personal", library=False)]
    assert store.expand_textbook_continuations(hits, max_extra=2, published=PUBLISHED) == hits
    assert store.expand_textbook_continuations([_hit("a", 1, "a1")], max_extra=0, published=PUBLISHED) == [_hit("a", 1, "a1")]
    assert store.client.calls == 0
