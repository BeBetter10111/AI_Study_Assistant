from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

import numpy as np
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.rag.hybrid import fold_diacritics

logger = logging.getLogger(__name__)

PREFIX = "asa:sc"
_COOLDOWN_S = 30.0
_DIGITS = re.compile(r"\d+")


def _numbers(text: str) -> frozenset:
    return frozenset(_DIGITS.findall(text))


# Negation words (longest first so "không phải" is one token). Cosine similarity can match a question with its negation.
_NEGATION = re.compile(
    r"(?<!\w)(not|no|never|cannot|without|except|không phải|không|chưa|chẳng|đừng)(?!\w)|(?<=\w)(n't)(?!\w)"
)


def _negations(text: str) -> frozenset:
    norm = unicodedata.normalize("NFC", text).lower().replace("\u2019", "'")
    return frozenset(m.group(1) or m.group(2) for m in _NEGATION.finditer(norm))


# Words whose opposite changes the answer. Embeddings place opposites close together ("đèn đỏ" / "đèn xanh"), so two
# questions may only share an answer when they use the same ones. An extra miss only costs a normal RAG run.
_CONTRAST_VI = (
    "đỏ", "xanh", "vàng", "trắng", "đen", "tím", "nâu", "hồng", "cam",
    "trên", "dưới", "trước", "sau", "trong", "ngoài", "trái", "phải",
    "nóng", "lạnh", "to", "nhỏ", "lớn", "bé", "cao", "thấp", "dài", "ngắn", "nhanh", "chậm", "nặng", "nhẹ",
    "nhiều", "ít", "ngày", "đêm", "sáng", "tối", "đầu tiên", "cuối cùng",
    "cộng", "trừ", "nhân", "chia", "tăng", "giảm", "chẵn", "lẻ", "thêm", "bớt", "lớn nhất", "nhỏ nhất", "bé nhất",
)
_CONTRAST_EN = (
    "red", "green", "blue", "yellow", "white", "black", "hot", "cold", "big", "small", "large", "high", "low",
    "long", "short", "fast", "slow", "heavy", "light", "before", "after", "above", "below", "inside", "outside",
    "left", "right", "day", "night", "first", "last", "more", "less", "most", "least", "even", "odd", "add",
    "subtract", "multiply", "divide", "increase", "decrease", "max", "min", "maximum", "minimum",
)
# Without diacritics these read as another common word ("đèn", "tôi").
_AMBIGUOUS_FOLDED = {"den", "toi"}
# An unaccented sentence with one of these is English, where "to", "do", "be" and "it" are not Vietnamese words.
_ENGLISH = re.compile(r"(?<!\w)(the|is|are|was|were|does|did|what|which|why|how|when|where|who|of|and|an)(?!\w)")


def _term_regex(terms) -> re.Pattern:
    longest_first = sorted(terms, key=len, reverse=True)
    return re.compile(r"(?<!\w)(" + "|".join(map(re.escape, longest_first)) + r")(?!\w)")


_CONTRAST_ACCENTED = _term_regex({*_CONTRAST_VI, *_CONTRAST_EN})
_CONTRAST_UNACCENTED = _term_regex({*map(fold_diacritics, _CONTRAST_VI), *_CONTRAST_EN} - _AMBIGUOUS_FOLDED)
_CONTRAST_ENGLISH = _term_regex(_CONTRAST_EN)


def _contrasts(text: str) -> frozenset:
    """Contrast words of a question, without diacritics so "den do" and "đèn đỏ" compare equal."""
    norm = unicodedata.normalize("NFC", text).lower()
    if fold_diacritics(norm) != norm:
        pattern = _CONTRAST_ACCENTED
    else:
        pattern = _CONTRAST_ENGLISH if _ENGLISH.search(norm) else _CONTRAST_UNACCENTED
    return frozenset(fold_diacritics(term) for term in pattern.findall(norm))


def _normalise(vec: np.ndarray) -> np.ndarray:
    vec = np.asarray(vec, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(vec))
    return vec / norm if norm > 0 else vec


def generation_key(owner_id: str) -> str:
    return f"{PREFIX}:gen:{owner_id}"


@dataclass
class CacheHit:
    payload: Dict[str, Any]
    similarity: float
    matched_query: str


class CacheSession:
    """One query turn: holds the embedding + key already computed so lookup() then store() don't recompute them."""

    def __init__(self, cache: "SemanticCache", embedding: np.ndarray, query: str, index_key: str):
        self._cache = cache
        self.embedding = embedding
        self.query = query
        self.index_key = index_key

    async def lookup(self) -> Optional[CacheHit]:
        return await self._cache._lookup(self)

    async def store(self, payload: Dict[str, Any]) -> bool:
        return await self._cache._store(self, payload)


class SemanticCache:
    def __init__(
        self,
        embed_fn: Optional[Callable[[str], np.ndarray]] = None,
        fingerprint_fn: Optional[Callable[[], str]] = None,
        client_factory: Optional[Callable[[], Any]] = None,
    ):
        self._embed_fn = embed_fn
        self._fingerprint_fn = fingerprint_fn
        self._client_factory = client_factory
        self._client: Any = None
        self._client_loop: Optional[asyncio.AbstractEventLoop] = None
        self._down_until = 0.0

    # ---- infrastructure ------------------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(settings.semantic_cache_enabled)

    def _available(self) -> bool:
        return self.enabled and time.monotonic() >= self._down_until

    def _trip(self, exc: BaseException) -> None:
        self._down_until = time.monotonic() + _COOLDOWN_S
        logger.warning(f"Semantic cache unavailable ({type(exc).__name__}: {exc}) — "
                       f"skipping it for {int(_COOLDOWN_S)}s; chat continues without cache.")

    def _redis(self):
        # An asyncio client is tied to the event loop that created it -> recreate it if the loop changes (e.g. between tests).
        loop = asyncio.get_running_loop()
        if self._client is None or self._client_loop is not loop:
            if self._client_factory is not None:
                self._client = self._client_factory()
            else:
                import redis.asyncio as aioredis

                self._client = aioredis.from_url(
                    settings.redis_url,
                    socket_timeout=settings.semantic_cache_timeout_s,
                    socket_connect_timeout=settings.semantic_cache_timeout_s,
                    health_check_interval=0,
                )
            self._client_loop = loop
        return self._client

    def _embed(self, text: str) -> np.ndarray:
        if self._embed_fn is not None:
            return self._embed_fn(text)
        from app.rag import vector_store as vs

        return vs.embed_query(text)

    def _fingerprint(self) -> str:
        if self._fingerprint_fn is not None:
            return self._fingerprint_fn()
        from app.rag import vector_store as vs

        llm = settings.ollama_model_name if settings.llm_backend == "ollama" else settings.llm_model_name
        return f"{settings.llm_backend}:{llm}|{vs.model_fingerprint()}"

    # ---- API ----------------------------------------------------------------------
    async def open(
        self, owner_id: str, document_id: Optional[str], intent: str, top_k: int, query: str,
        shared_owner: Optional[str] = None, family_owners: tuple[str, ...] = (),
    ) -> Optional[CacheSession]:
        """Prepare a lookup. Returns None if the cache is off/unusable.

        ``shared_owner``: a second generation counter the answers also depend on (the shared textbook library for
        school learners) — bumping it invalidates these entries too.
        ``family_owners``: other owners whose personal documents are shared with the caller.
        """
        if not self._available() or not query.strip():
            return None
        try:
            if settings.index_service_url:
                from app.document_index import client

                remote = await client.embedding(query)
                embedding = _normalise(remote.vector)
                llm = settings.ollama_model_name if settings.llm_backend == "ollama" else settings.llm_model_name
                fingerprint = f"{settings.llm_backend}:{llm}|{remote.fingerprint}"
            else:
                embedding, fingerprint = await run_in_threadpool(
                    lambda: (_normalise(self._embed(query)), self._fingerprint())
                )
            related = sorted(set(family_owners).difference({owner_id}))
            if shared_owner:
                related.append(shared_owner)
            owners = [owner_id, *related]
            redis = self._redis()
            values = await asyncio.gather(*(redis.get(generation_key(owner)) for owner in owners))
            generations = [int(value or 0) for value in values]
        except Exception as exc:  # noqa: BLE001 - The cache must NOT break chat.
            self._trip(exc)
            return None
        raw_scope = f"{document_id or '*'}|{intent}|{top_k}|{fingerprint}"
        for owner, generation in zip(related, generations[1:]):
            raw_scope += f"|{owner}:{generation}"
        scope = hashlib.sha1(raw_scope.encode("utf-8")).hexdigest()[:16]
        return CacheSession(self, embedding, query, f"{PREFIX}:idx:{owner_id}:{generations[0]}:{scope}")

    async def _lookup(self, session: CacheSession) -> Optional[CacheHit]:
        threshold = float(settings.semantic_cache_threshold)
        try:
            r = self._redis()
            ids: List[bytes] = await r.zrevrange(session.index_key, 0, settings.semantic_cache_max_entries - 1)
            if not ids:
                return None
            pipe = r.pipeline(transaction=False)
            for entry_id in ids:
                pipe.hmget(self._entry_key(entry_id), "emb", "q")
            rows = await pipe.execute()

            query_numbers = _numbers(session.query)
            query_negations = _negations(session.query)
            query_contrasts = _contrasts(session.query)
            best_id, best_sim, best_q = None, -1.0, ""
            stale: List[bytes] = []
            for entry_id, (emb, q) in zip(ids, rows):
                if emb is None:  # The entry expired by TTL but remains in the index.
                    stale.append(entry_id)
                    continue
                vec = np.frombuffer(emb, dtype=np.float32)
                if vec.shape != session.embedding.shape:
                    continue  # Embedding model has a different dimension -> skip this entry.
                sim = float(np.dot(vec, session.embedding))
                matched = q.decode("utf-8") if isinstance(q, (bytes, bytearray)) else str(q or "")
                if (sim > best_sim and _numbers(matched) == query_numbers and _negations(matched) == query_negations
                        and _contrasts(matched) == query_contrasts):
                    best_id, best_sim, best_q = entry_id, sim, matched
            if stale:
                await r.zrem(session.index_key, *stale)
            if best_id is None or best_sim < threshold:
                return None

            raw = await r.hget(self._entry_key(best_id), "payload")
            if raw is None:
                return None
            payload = json.loads(raw)
            # LRU: move the recently used entry to the front and count hits for easier monitoring.
            await r.zadd(session.index_key, {best_id: time.time()})
            await r.hincrby(self._entry_key(best_id), "hits", 1)
            return CacheHit(payload=payload, similarity=best_sim, matched_query=best_q)
        except Exception as exc:  # noqa: BLE001
            self._trip(exc)
            return None

    async def _store(self, session: CacheSession, payload: Dict[str, Any]) -> bool:
        try:
            r = self._redis()
            entry_id = uuid.uuid4().hex
            key = self._entry_key(entry_id)
            ttl = int(settings.semantic_cache_ttl_s)
            pipe = r.pipeline(transaction=False)
            pipe.hset(key, mapping={
                "q": session.query,
                "emb": session.embedding.astype(np.float32).tobytes(),
                "payload": json.dumps(payload, ensure_ascii=False),
                "hits": 0,
            })
            pipe.expire(key, ttl)
            pipe.zadd(session.index_key, {entry_id: time.time()})
            pipe.expire(session.index_key, ttl)
            await pipe.execute()

            # Enforce the scope-size limit by removing the oldest (least recently used) entries.
            limit = int(settings.semantic_cache_max_entries)
            extra = int(await r.zcard(session.index_key)) - limit
            if extra > 0:
                old = await r.zrange(session.index_key, 0, extra - 1)
                if old:
                    await r.zrem(session.index_key, *old)
                    await r.delete(*[self._entry_key(o) for o in old])
            return True
        except Exception as exc:  # noqa: BLE001
            self._trip(exc)
            return False

    @staticmethod
    def _entry_key(entry_id) -> str:
        if isinstance(entry_id, (bytes, bytearray)):
            entry_id = entry_id.decode("ascii")
        return f"{PREFIX}:e:{entry_id}"

    async def invalidate_owner(self, owner_id: str) -> None:
        """Invalidate all of a user's cache (bump the generation; old entries expire by TTL).

        Cache off or Redis failing (breaker) => do nothing, so deleting a document doesn't have to wait for Redis.
        """
        if not self._available():
            return
        try:
            await self._redis().incr(generation_key(owner_id))
        except Exception as exc:  # noqa: BLE001
            self._trip(exc)


def invalidate_owner_sync(owner_id: str) -> None:
    """Synchronous version for the Celery worker: call it after a new document has been embedded.

    Never raises — if Redis is unavailable the cache is not active either, and old entries expire by themselves.
    """
    if not settings.semantic_cache_enabled or not owner_id:
        return
    try:
        import redis

        client = redis.Redis.from_url(
            settings.redis_url,
            socket_timeout=settings.semantic_cache_timeout_s,
            socket_connect_timeout=settings.semantic_cache_timeout_s,
        )
        try:
            client.incr(generation_key(owner_id))
        finally:
            client.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"Could not invalidate semantic cache for owner {owner_id}: {exc}")


semantic_cache = SemanticCache()
