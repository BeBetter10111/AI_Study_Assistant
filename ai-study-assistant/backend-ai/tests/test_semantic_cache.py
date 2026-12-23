"""Semantic cache: correctness (hit/miss), isolation between users, invalidation, limits, fault tolerance.

Runs on fakeredis. To run on real Redis: ``TEST_REDIS_URL=redis://localhost:6379/15 pytest ...``.
"""
import os
import unicodedata

import numpy as np
import pytest

fakeredis = pytest.importorskip("fakeredis")

from app.config import settings  # noqa: E402
from app.rag import semantic_cache as sc  # noqa: E402
from app.rag.semantic_cache import SemanticCache  # noqa: E402

REAL = os.environ.get("TEST_REDIS_URL")

# Controlled mock embeddings: cosine(q, q_paraphrase) ≈ 0.97; all other sentences are orthogonal.
VECTORS = {
    "stack la gi": [1.0, 0.0, 0.0, 0.0],
    "stack nghia la gi": [0.97, 0.243, 0.0, 0.0],      # cosine ≈ 0.970
    "stack khac hoan toan": [0.8, 0.6, 0.0, 0.0],       # cosine = 0.80 (below the threshold)
    "queue la gi": [0.0, 0.0, 1.0, 0.0],
    "slide 3 noi gi": [0.0, 0.0, 0.0, 1.0],
    "slide 4 noi gi": [0.0, 0.0, 0.0, 1.0],             # IDENTICAL embedding; only the number differs
    "x là gì": [0.0, 1.0, 0.0, 0.0],
    "x không phải là gì": [0.0, 1.0, 0.0, 0.0],         # IDENTICAL embedding; only the negation differs
    "x nghĩa là gì": [0.0, 0.97, 0.243, 0.0],           # paraphrase of "x là gì", cosine ≈ 0.970
    "đèn đỏ báo hiệu điều gì": [0.0, 0.0, 1.0, 0.0],
    "đèn xanh báo hiệu điều gì": [0.0, 0.0, 1.0, 0.0],  # IDENTICAL embedding; only the colour differs
    "đèn đỏ có nghĩa là gì": [0.0, 0.0, 0.97, 0.243],   # paraphrase, cosine ≈ 0.970
    "den do bao hieu dieu gi": [0.0, 0.0, 1.0, 0.0],
    "x1": [0.0, 0.0, 0.7, 0.7],
    "x2": [0.0, 0.7, 0.7, 0.0],
    "x3": [0.7, 0.0, 0.0, 0.7],
    "x4": [0.5, 0.5, 0.5, 0.5],
    "x5": [0.1, 0.9, 0.1, 0.4],
}


def _embed(text):
    return np.array(VECTORS[text], dtype=np.float32)


@pytest.fixture
def server():
    return fakeredis.FakeServer()


@pytest.fixture
def cache(server, monkeypatch):
    monkeypatch.setattr(settings, "semantic_cache_enabled", True)
    monkeypatch.setattr(settings, "semantic_cache_threshold", 0.92)
    monkeypatch.setattr(settings, "semantic_cache_ttl_s", 3600)
    monkeypatch.setattr(settings, "semantic_cache_max_entries", 200)
    if REAL:
        import redis.asyncio as aioredis

        factory = lambda: aioredis.from_url(REAL)  # noqa: E731
    else:
        factory = lambda: fakeredis.FakeAsyncRedis(server=server)  # noqa: E731
    return SemanticCache(embed_fn=_embed, fingerprint_fn=lambda: "fp-1", client_factory=factory)


@pytest.fixture(autouse=True)
async def _flush_real():
    if REAL:
        import redis.asyncio as aioredis

        r = aioredis.from_url(REAL)
        await r.flushdb()
        await r.aclose()
    yield


async def _store(cache, query, answer="Stack là LIFO [1]", owner="u1", doc=None, intent="qa", top_k=3):
    session = await cache.open(owner, doc, intent, top_k, query)
    assert session is not None
    ok = await session.store({"answer": answer, "citations": [{"chunk_index": 1, "content": "c"}],
                              "standalone_query": query})
    assert ok
    return session


async def _lookup(cache, query, owner="u1", doc=None, intent="qa", top_k=3):
    session = await cache.open(owner, doc, intent, top_k, query)
    return await session.lookup() if session else None


async def test_similar_question_hits_and_returns_payload(cache):
    await _store(cache, "stack la gi")
    hit = await _lookup(cache, "stack nghia la gi")
    assert hit is not None
    assert hit.payload["answer"] == "Stack là LIFO [1]"
    assert hit.payload["citations"][0]["chunk_index"] == 1
    assert hit.similarity > 0.96
    assert hit.matched_query == "stack la gi"


async def test_identical_question_hits(cache):
    await _store(cache, "stack la gi")
    assert (await _lookup(cache, "stack la gi")).similarity == pytest.approx(1.0, abs=1e-4)


async def test_below_threshold_and_unrelated_miss(cache):
    await _store(cache, "stack la gi")
    assert await _lookup(cache, "stack khac hoan toan") is None   # cosine 0.80 < 0.92
    assert await _lookup(cache, "queue la gi") is None            # Orthogonal


async def test_threshold_is_configurable(cache, monkeypatch):
    await _store(cache, "stack la gi")
    monkeypatch.setattr(settings, "semantic_cache_threshold", 0.75)
    assert await _lookup(cache, "stack khac hoan toan") is not None


async def test_questions_differing_only_in_numbers_never_match(cache):
    await _store(cache, "slide 3 noi gi", answer="Slide 3: ...")
    assert await _lookup(cache, "slide 4 noi gi") is None
    hit = await _lookup(cache, "slide 3 noi gi")
    assert hit is not None and hit.payload["answer"] == "Slide 3: ..."


async def test_question_and_its_negation_never_match(cache):
    await _store(cache, "x là gì", answer="X là ...")
    assert await _lookup(cache, "x không phải là gì") is None
    hit = await _lookup(cache, "x là gì")
    assert hit is not None and hit.payload["answer"] == "X là ..."
    await _store(cache, "x không phải là gì", answer="X không phải ...")
    assert (await _lookup(cache, "x không phải là gì")).payload["answer"] == "X không phải ..."


async def test_paraphrases_without_negation_still_hit(cache):
    await _store(cache, "x là gì", answer="X là ...")
    hit = await _lookup(cache, "x nghĩa là gì")
    assert hit is not None and hit.payload["answer"] == "X là ..."


def test_negation_signature():
    assert sc._negations("X là gì") == frozenset()
    assert sc._negations("X Không Phải là gì") == frozenset({"không phải"})
    assert sc._negations("It isn't X, and not Y; no way") == frozenset({"n't", "not", "no"})
    assert sc._negations("nothing, note, cannot") == frozenset({"cannot"})  # word boundaries only


async def test_questions_with_opposite_words_never_match(cache):
    await _store(cache, "đèn đỏ báo hiệu điều gì", answer="Dừng lại")
    assert await _lookup(cache, "đèn xanh báo hiệu điều gì") is None
    for same in ("đèn đỏ báo hiệu điều gì", "đèn đỏ có nghĩa là gì", "den do bao hieu dieu gi"):
        hit = await _lookup(cache, same)
        assert hit is not None and hit.payload["answer"] == "Dừng lại"


def test_contrast_signature():
    assert sc._contrasts("Đèn ĐỎ là gì") == frozenset({"do"})
    assert sc._contrasts(unicodedata.normalize("NFD", "đèn đỏ")) == frozenset({"do"})
    assert sc._contrasts("den do") == sc._contrasts("đèn đỏ")
    assert sc._contrasts("den do") != sc._contrasts("den xanh")
    assert sc._contrasts("tôi là ai") == frozenset()          # "tôi" is not "tối"
    assert sc._contrasts("buổi tối") == frozenset({"toi"})
    assert sc._contrasts("bên trái") != sc._contrasts("bên phải")
    assert sc._contrasts("số lớn nhất") != sc._contrasts("số bé nhất")
    assert sc._contrasts("what is it to do") == frozenset()   # English words, not "ít", "to", "đỏ"
    assert sc._contrasts("is it hot") != sc._contrasts("is it cold")
    assert sc._contrasts("hotel, address") == frozenset()     # word boundaries only


async def test_other_user_never_sees_my_answers(cache):
    await _store(cache, "stack la gi", owner="alice")
    assert await _lookup(cache, "stack la gi", owner="bob") is None
    assert await _lookup(cache, "stack la gi", owner="alice") is not None


async def test_scope_document_intent_topk_must_match(cache):
    await _store(cache, "stack la gi", doc="doc-A", intent="qa", top_k=3)
    assert await _lookup(cache, "stack la gi", doc="doc-A", intent="qa", top_k=3) is not None
    assert await _lookup(cache, "stack la gi", doc="doc-B") is None
    assert await _lookup(cache, "stack la gi", doc=None) is None           # "All documents" is a different scope.
    assert await _lookup(cache, "stack la gi", doc="doc-A", intent="summarization") is None
    assert await _lookup(cache, "stack la gi", doc="doc-A", top_k=5) is None


async def test_model_change_invalidates(cache):
    await _store(cache, "stack la gi")
    cache._fingerprint_fn = lambda: "fp-2-int8"
    assert await _lookup(cache, "stack la gi") is None


async def test_invalidate_owner_drops_old_answers_only_for_that_owner(cache):
    await _store(cache, "stack la gi", owner="alice")
    await _store(cache, "stack la gi", owner="bob")
    await cache.invalidate_owner("alice")
    assert await _lookup(cache, "stack la gi", owner="alice") is None
    assert await _lookup(cache, "stack la gi", owner="bob") is not None
    # A new answer is usable after invalidation.
    await _store(cache, "stack la gi", owner="alice", answer="mới")
    assert (await _lookup(cache, "stack la gi", owner="alice")).payload["answer"] == "mới"


async def test_family_membership_and_generations_define_the_cache_scope(cache):
    async def open_scope(family):
        return await cache.open("alice", None, "qa", 3, "stack la gi", family_owners=family)

    session = await open_scope(("alice", "bob"))
    assert await session.store({"answer": "Stack là LIFO [1]"})
    assert await (await open_scope(("bob", "alice"))).lookup() is not None
    assert await (await open_scope(("alice",))).lookup() is None
    assert await (await open_scope(("alice", "charlie"))).lookup() is None

    await cache.invalidate_owner("bob")
    assert await (await open_scope(("alice", "bob"))).lookup() is None


async def test_generation_captured_at_open_so_stale_answers_stay_stale(cache):
    session = await cache.open("alice", None, "qa", 3, "stack la gi")   # Before the new document is ready
    await cache.invalidate_owner("alice")                                # The new document has been embedded
    await session.store({"answer": "cũ", "citations": [], "standalone_query": "stack la gi"})
    assert await _lookup(cache, "stack la gi", owner="alice") is None    # The old answer must not reappear.


async def test_ttl_is_set_on_entry_and_index(cache, server):
    session = await _store(cache, "stack la gi")
    r = cache._redis()
    assert 0 < await r.ttl(session.index_key) <= 3600
    keys = [k async for k in r.scan_iter(f"{sc.PREFIX}:e:*")]
    assert len(keys) == 1 and 0 < await r.ttl(keys[0]) <= 3600


async def test_size_cap_evicts_oldest(cache, monkeypatch):
    monkeypatch.setattr(settings, "semantic_cache_max_entries", 3)
    for q in ["x1", "x2", "x3", "x4", "x5"]:
        await _store(cache, q, answer=q)
    session = await cache.open("u1", None, "qa", 3, "x1")
    r = cache._redis()
    assert await r.zcard(session.index_key) == 3
    assert len([k async for k in r.scan_iter(f"{sc.PREFIX}:e:*")]) == 3   # Evicted entries are deleted too.
    assert await _lookup(cache, "x1") is None                              # The oldest entry was evicted.
    assert await _lookup(cache, "x5") is not None


async def test_expired_entries_are_skipped_and_cleaned_from_index(cache):
    session = await _store(cache, "stack la gi")
    r = cache._redis()
    for key in [k async for k in r.scan_iter(f"{sc.PREFIX}:e:*")]:
        await r.delete(key)                                                # Simulate TTL expiration.
    assert await _lookup(cache, "stack la gi") is None
    assert await r.zcard(session.index_key) == 0


async def test_hit_refreshes_lru_and_counts_hits(cache):
    await _store(cache, "stack la gi")
    await _lookup(cache, "stack la gi")
    await _lookup(cache, "stack la gi")
    r = cache._redis()
    key = [k async for k in r.scan_iter(f"{sc.PREFIX}:e:*")][0]
    assert int(await r.hget(key, "hits")) == 2


async def test_disabled_cache_is_a_noop(cache, monkeypatch):
    monkeypatch.setattr(settings, "semantic_cache_enabled", False)
    assert await cache.open("u1", None, "qa", 3, "stack la gi") is None


async def test_redis_failure_is_fail_open_and_trips_breaker():
    calls = {"n": 0}

    class Broken:
        async def get(self, *_a, **_k):
            calls["n"] += 1
            raise ConnectionError("redis is down")

    cache = SemanticCache(embed_fn=_embed, fingerprint_fn=lambda: "fp", client_factory=Broken)
    assert await cache.open("u1", None, "qa", 3, "stack la gi") is None   # Does not raise.
    assert calls["n"] == 1
    assert await cache.open("u1", None, "qa", 3, "stack la gi") is None   # Circuit breaker: do not call Redis again.
    assert calls["n"] == 1


async def test_failure_during_lookup_or_store_never_raises(cache):
    session = await cache.open("u1", None, "qa", 3, "stack la gi")

    class Broken:
        def pipeline(self, *a, **k):
            raise ConnectionError("gone")

        async def zrevrange(self, *a, **k):
            raise ConnectionError("gone")

    cache._client = Broken()
    assert await session.lookup() is None
    cache._down_until = 0.0
    assert await session.store({"answer": "x", "citations": [], "standalone_query": "q"}) is False


async def test_invalidate_owner_sync_bumps_the_same_generation_key(server, monkeypatch):
    if REAL:
        pytest.skip("sync path is covered on fakeredis")
    import redis

    monkeypatch.setattr(settings, "semantic_cache_enabled", True)
    monkeypatch.setattr(redis.Redis, "from_url", classmethod(lambda cls, *a, **k: fakeredis.FakeRedis(server=server)))
    sc.invalidate_owner_sync("alice")
    sc.invalidate_owner_sync("alice")
    check = fakeredis.FakeAsyncRedis(server=server)
    assert int(await check.get(sc.generation_key("alice"))) == 2
    sc.invalidate_owner_sync("")            # Empty owner: no action and no error.


async def test_invalidate_owner_does_nothing_when_disabled_or_redis_is_down(cache, monkeypatch):
    calls = {"n": 0}

    class Spy:
        async def incr(self, *_a, **_k):
            calls["n"] += 1

    cache._client, cache._client_loop = Spy(), __import__("asyncio").get_running_loop()
    monkeypatch.setattr(settings, "semantic_cache_enabled", False)
    await cache.invalidate_owner("alice")
    assert calls["n"] == 0                                   # Cache disabled => do not touch Redis.

    monkeypatch.setattr(settings, "semantic_cache_enabled", True)
    cache._down_until = __import__("time").monotonic() + 60   # Circuit breaker is open.
    await cache.invalidate_owner("alice")
    assert calls["n"] == 0

    cache._down_until = 0.0
    await cache.invalidate_owner("alice")
    assert calls["n"] == 1                                   # Normally, Redis is called.
