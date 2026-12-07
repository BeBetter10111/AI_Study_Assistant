"""GraphRAG: extract a per-document knowledge graph, persist it, and use it at query time.

Students in social sciences / biomed / philosophy often need *relations* between concepts
(``X causes Y``, ``A is a kind of B``), not only nearest passages.  After chunks are embedded
we extract (subject, relation, object) triples — heuristically by default, optionally with one
structured LLM call per batch — store them in Postgres (``kg_nodes`` / ``kg_edges``; Neo4j is
optional), then:

* ``facts_for_query``  — 1-hop (or ``kg_hops``) neighbourhood as prompt context;
* ``mindmap_for_document`` — nodes + edges for a study mindmap UI.

Fail-open everywhere: extraction / lookup errors never fail document processing or chat.
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, create_engine, delete, select, tuple_
from sqlalchemy.orm import Session

from app.config import settings
from app.models.models import Document, KGEdge, KGNode
from app.rag.hybrid import fold_diacritics

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
_STOP = frozenset(
    """
    a an and are as at be by for from has have in is it its of on or that the this to was were
    will with what which who how why when where do does did not no
    và là của có các một những được trong cho với này để không khi thì mà như từ cũng đã sẽ bị
    tại về theo thế nào gì sao ra vào lại rất nên cần hay hoặc nếu vì do bởi
    """.split()
)

# "X is a/an Y", "X causes Y", "X thuộc về Y", "X gây ra Y", ...
# The subject is anchored at the START of a sentence: matching anywhere turned clause fragments such as
# "If all functions occurring in expression e" or "Note that there" into concepts.
_SUBJ = r"^(?P<s>[^\W\d_][^,;:()\[\]{}]{0,60}?)"
_REL_PATTERNS: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(
        _SUBJ + r"\s+(?:is|are|was|were)\s+(?:a|an|the|one)\s+(?:(?:kind|type|form|sort)\s+of\s+)?(?P<o>.+)$",
        re.IGNORECASE | re.UNICODE,
    ), "is_a"),
    (re.compile(
        _SUBJ + r"\s+(?:causes?|caused|leads?\s+to|led\s+to|results?\s+in)\s+(?P<o>.+)$",
        re.IGNORECASE | re.UNICODE,
    ), "causes"),
    (re.compile(
        _SUBJ + r"\s+(?:includes?|contains?|consists?\s+of|comprises?)\s+(?P<o>.+)$",
        re.IGNORECASE | re.UNICODE,
    ), "includes"),
    (re.compile(
        _SUBJ + r"\s+(?:là một loại|là một|là)\s+(?P<o>.+)$",
        re.IGNORECASE | re.UNICODE,
    ), "is_a"),
    (re.compile(
        _SUBJ + r"\s+(?:gây ra|dẫn đến|làm cho)\s+(?P<o>.+)$",
        re.IGNORECASE | re.UNICODE,
    ), "causes"),
    (re.compile(
        _SUBJ + r"\s+(?:thuộc về|nằm trong|liên quan đến|liên quan tới)\s+(?P<o>.+)$",
        re.IGNORECASE | re.UNICODE,
    ), "related_to"),
]

# Sentence splitting; "-\n" joins words hyphenated across PDF lines ("complex-\nity").
_SENT_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n\s*\n|\n(?=[A-ZÀ-Ỹ•\-*\d])", re.UNICODE)
# The object ends at the first clause boundary (relative pronoun, conjunction, preposition, verb, punctuation).
_OBJECT_END = re.compile(
    r"[,;:.!?()\[\]{}\"]|\s(?:which|that|who|whom|whose|where|when|if|because|since|while|whereas|and|or|but|so|"
    r"to|for|with|by|in|on|at|from|as|than|such|into|is|are|was|were|be|been|will|can|could|should|would|may|"
    r"might|must|has|have|had|does|do|did|not|using|used|ở|trong|của|và|hoặc|nhưng|khi|nếu|vì|để|với|cho|là|"
    r"được|bởi|mà|thì)\b",
    re.IGNORECASE | re.UNICODE,
)
_LEADING_DET = re.compile(
    r"^(?:the|a|an|this|that|these|those|its|their|our|your|his|her|một|các|những|cái)\s+", re.IGNORECASE
)
# A concept never starts with a discourse word / pronoun ...
_BAD_LEAD = frozenset(
    """
    if there here this these those that it its they them we you he she i thus so but however also note now then
    because since where which who whom whose what when while although though such another other one each every
    some any many most all both either neither only even let consider suppose assume given hence therefore
    furthermore moreover finally first second third next same always never usually often sometimes generally
    exactly simply just
    nếu khi thì đây đó này kia nó họ chúng bạn tuy nhưng vì do cũng
    """.split()
)
# ... nor ends with a function word (a truncated clause), ...
_BAD_TAIL = _STOP | frozenset(
    "which that who whom whose where when if because since while so but than such very more most also there "
    "one ones may might can could should would must always never usually often exactly".split()
)
# ... nor consists only of generic nouns.
_GENERIC = frozenset(
    """
    result results example examples way ways thing things case cases part parts number numbers following
    problem problems issue issues lot kind sort point points note fact idea one ones time times other others
    section chapter page figure table important
    """.split()
)
MINDMAP_MAX_NODES = 40

_ALLOWED_RELATIONS = frozenset({
    "is_a", "causes", "includes", "related_to", "part_of", "defines", "contrasts_with", "uses",
})


def _norm_name(name: str) -> str:
    return " ".join(_WORD_RE.findall(fold_diacritics(name or "").lower()))


def _clean_entity(raw: str, max_len: int = 80) -> str:
    text = re.sub(r"\s+", " ", (raw or "").strip(" .,:;\"'()[]{}"))
    text = _LEADING_DET.sub("", text).strip()
    if len(text) > max_len:
        text = text[:max_len].rsplit(" ", 1)[0] or text[:max_len]
    return text.strip()


def _clip_object(raw: str, max_words: int = 5) -> str:
    """The noun phrase right after the verb: up to the first clause boundary, at most ``max_words`` words."""
    text = " " + _LEADING_DET.sub("", (raw or "").strip())
    m = _OBJECT_END.search(text)
    if m:
        text = text[:m.start()]
    return " ".join(text.split()[:max_words])


def _is_good_entity(name: str) -> bool:
    """A short noun phrase that reads as a concept — not a clause fragment like "If x" or "Note that there"."""
    if len(name) < 2 or len(name) > 120 or name.endswith("-"):
        return False
    tokens = _WORD_RE.findall(_LEADING_DET.sub("", name.strip()))
    if not tokens or len(tokens) > 6:
        return False
    low = [t.lower() for t in tokens]
    if all(t in _STOP for t in low):
        return False
    if low[0] in _BAD_LEAD or low[0] in _STOP or low[-1] in _BAD_TAIL:
        return False
    if len(tokens[0]) == 1 and tokens[0].islower():          # "s which", "x is a ..."
        return False
    # Short upper-case names ("R", "C", "SQL") are real concepts; other content words need >= 3 letters.
    content = [t for t in tokens if t.lower() not in _STOP and t.lower() not in _GENERIC]
    if not any(len(t) >= 3 or t.isupper() for t in content):
        return False
    return True


@dataclass
class Triple:
    source: str
    relation: str
    target: str
    source_type: str = "concept"
    target_type: str = "concept"
    chunk_index: Optional[int] = None

    def normalised(self) -> Optional["Triple"]:
        s, t = _clean_entity(self.source), _clean_entity(self.target)
        rel = (self.relation or "related_to").strip().lower().replace(" ", "_")
        if rel not in _ALLOWED_RELATIONS:
            rel = "related_to"
        if not _is_good_entity(s) or not _is_good_entity(t):
            return None
        if _norm_name(s) == _norm_name(t):
            return None
        return Triple(s, rel, t, self.source_type, self.target_type, self.chunk_index)


@dataclass
class ExtractedGraph:
    triples: List[Triple] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.triples)


class _LLMTriple(BaseModel):
    source: str
    relation: str = "related_to"
    target: str
    source_type: str = "concept"
    target_type: str = "concept"


class _LLMGraphBatch(BaseModel):
    triples: List[_LLMTriple] = Field(default_factory=list)


# Sync DB (Celery worker + threadpool from API)
_sync_engine = None


def _get_sync_engine():
    if settings.index_database_url:
        from app.document_index.state import index_engine

        return index_engine()
    global _sync_engine
    if _sync_engine is None:
        _sync_engine = create_engine(settings.database_url.replace("+asyncpg", ""), pool_pre_ping=True)
    return _sync_engine


# Extraction
def extract_heuristic(chunks: Sequence[Any]) -> ExtractedGraph:
    """Rule-based triples from chunk text (no LLM). ``chunks`` are ``ChunkData`` or str."""
    triples: List[Triple] = []
    seen: Set[Tuple[str, str, str]] = set()
    for idx, chunk in enumerate(chunks):
        if getattr(chunk, "extra", {}).get("is_summary"):
            continue
        text = getattr(chunk, "content", None) or str(chunk)
        text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
        for sentence in _SENT_SPLIT.split(text):
            sentence = " ".join(sentence.split()).lstrip("•*-–0123456789. )")
            if len(sentence) < 8 or len(sentence) > 400:
                continue
            for pattern, relation in _REL_PATTERNS:
                m = pattern.search(sentence)
                if not m:
                    continue
                subject = m.group("s")
                if len(_WORD_RE.findall(subject)) > 6:   # a long clause, not a concept name
                    continue
                tri = Triple(
                    subject, relation, _clip_object(m.group("o")), chunk_index=idx,
                ).normalised()
                if tri is None:
                    continue
                key = (_norm_name(tri.source), tri.relation, _norm_name(tri.target))
                if key in seen:
                    continue
                seen.add(key)
                triples.append(tri)
    return ExtractedGraph(triples=triples)


def extract_with_llm(chunks: Sequence[Any]) -> ExtractedGraph:
    """Structured LLM extraction over the first ``kg_max_chunks_per_doc`` content chunks."""
    from app.core.llm_engine import llm_engine

    content_chunks = [
        (i, getattr(c, "content", str(c)))
        for i, c in enumerate(chunks)
        if not getattr(c, "extra", {}).get("is_summary")
    ][: max(1, settings.kg_max_chunks_per_doc)]

    batch = max(1, settings.kg_batch_size)
    triples: List[Triple] = []
    seen: Set[Tuple[str, str, str]] = set()

    system = (
        "Extract concept relations for a study knowledge graph. "
        "Return only important textbook concepts and clear relations. "
        f"Allowed relations: {', '.join(sorted(_ALLOWED_RELATIONS))}. "
        "Prefer nouns/noun phrases; skip page numbers and generic words."
    )

    for start in range(0, len(content_chunks), batch):
        group = content_chunks[start:start + batch]
        numbered = "\n\n".join(f"[chunk {i}]\n{text[:1200]}" for i, text in group)
        prompt = (
            f"{system}\n\nPassages:\n{numbered}\n\n"
            "Extract up to 12 triples as JSON matching the schema."
        )
        try:
            data = llm_engine.generate_structured_output(prompt, _LLMGraphBatch, temperature=0.0)
            for raw in data.get("triples") or []:
                # Map triples back to the first chunk of the batch when unsure.
                tri = Triple(
                    raw.get("source", ""),
                    raw.get("relation", "related_to"),
                    raw.get("target", ""),
                    raw.get("source_type") or "concept",
                    raw.get("target_type") or "concept",
                    chunk_index=group[0][0],
                ).normalised()
                if tri is None:
                    continue
                key = (_norm_name(tri.source), tri.relation, _norm_name(tri.target))
                if key in seen:
                    continue
                seen.add(key)
                triples.append(tri)
        except Exception as exc:  # noqa: BLE001
            logger.warning("KG LLM extraction batch failed (fail-open): %s", exc)
    return ExtractedGraph(triples=triples)


def extract_graph(chunks: Sequence[Any]) -> ExtractedGraph:
    heuristic = extract_heuristic(chunks)
    if not settings.kg_use_llm:
        return heuristic
    llm_graph = extract_with_llm(chunks)
    if not llm_graph:
        return heuristic
    # Merge: LLM first, then heuristic fillers.
    seen = {(_norm_name(t.source), t.relation, _norm_name(t.target)) for t in llm_graph.triples}
    merged = list(llm_graph.triples)
    for t in heuristic.triples:
        key = (_norm_name(t.source), t.relation, _norm_name(t.target))
        if key not in seen:
            seen.add(key)
            merged.append(t)
    return ExtractedGraph(triples=merged)


# Persist (Postgres)
def clear_document_graph(session: Session, document_id: str, owner_id: str) -> None:
    # Edges first (FK), then nodes.
    session.execute(
        delete(KGEdge).where(KGEdge.document_id == document_id, KGEdge.owner_id == owner_id)
    )
    session.execute(
        delete(KGNode).where(KGNode.document_id == document_id, KGNode.owner_id == owner_id)
    )


def delete_document_graph(document_id: str, through_revision: int) -> None:
    document_uuid = uuid.UUID(document_id)
    with Session(_get_sync_engine()) as session:
        for model in (KGEdge, KGNode):
            session.execute(delete(model).where(
                model.document_id == document_uuid, model.index_revision <= through_revision,
            ))
        session.commit()
    if settings.kg_backend == "neo4j" and settings.neo4j_uri:
        from neo4j import GraphDatabase

        with GraphDatabase.driver(
            settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password or ""),
        ) as driver, driver.session() as neo:
            neo.run(
                "MATCH (n:Concept {document_id: $d}) WHERE coalesce(n.index_revision, 0) <= $r DETACH DELETE n",
                d=document_id, r=through_revision,
            ).consume()


def persist_graph(
    graph: ExtractedGraph,
    document_id: str,
    owner_id: str,
    session: Optional[Session] = None,
    *,
    index_revision: int = 0,
) -> Dict[str, int]:
    """Replace the graph for one document. Returns ``{nodes, edges}`` counts."""
    if not owner_id or not document_id:
        return {"nodes": 0, "edges": 0}

    owns_session = session is None
    if owns_session:
        session = Session(_get_sync_engine())
    assert session is not None

    try:
        clear_document_graph(session, document_id, owner_id)
        if not graph.triples:
            session.commit()
            return {"nodes": 0, "edges": 0}

        node_ids: Dict[str, uuid.UUID] = {}
        chunk_map: Dict[str, Set[int]] = {}
        type_map: Dict[str, str] = {}

        def _ensure(name: str, ntype: str, chunk_index: Optional[int]) -> str:
            key = _norm_name(name)
            if key not in node_ids:
                node_ids[key] = uuid.uuid4()
                chunk_map[key] = set()
                type_map[key] = ntype or "concept"
            if chunk_index is not None:
                chunk_map[key].add(int(chunk_index))
            # Prefer the first display name we saw (capitalisation from source text).
            return key

        display: Dict[str, str] = {}
        for tri in graph.triples:
            sk = _ensure(tri.source, tri.source_type, tri.chunk_index)
            tk = _ensure(tri.target, tri.target_type, tri.chunk_index)
            display.setdefault(sk, tri.source)
            display.setdefault(tk, tri.target)

        for key, nid in node_ids.items():
            session.add(KGNode(
                id=nid,
                owner_id=uuid.UUID(str(owner_id)),
                document_id=uuid.UUID(str(document_id)),
                index_revision=index_revision,
                name=display[key][:255],
                norm_name=key[:255],
                type=(type_map.get(key) or "concept")[:64],
                chunk_indices=json.dumps(sorted(chunk_map.get(key) or [])),
            ))
        session.flush()

        edge_seen: Set[Tuple[str, str, str]] = set()
        edge_count = 0
        for tri in graph.triples:
            sk, tk = _norm_name(tri.source), _norm_name(tri.target)
            ekey = (sk, tri.relation, tk)
            if ekey in edge_seen or sk not in node_ids or tk not in node_ids:
                continue
            edge_seen.add(ekey)
            session.add(KGEdge(
                id=uuid.uuid4(),
                owner_id=uuid.UUID(str(owner_id)),
                document_id=uuid.UUID(str(document_id)),
                index_revision=index_revision,
                source_id=node_ids[sk],
                target_id=node_ids[tk],
                relation=tri.relation[:128],
                weight=1.0,
                chunk_index=tri.chunk_index,
            ))
            edge_count += 1

        session.commit()
        counts = {"nodes": len(node_ids), "edges": edge_count}
        if settings.kg_backend == "neo4j" and settings.neo4j_uri:
            try:
                _mirror_to_neo4j(document_id, owner_id, graph, index_revision)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Neo4j mirror failed (Postgres kept): %s", exc)
        return counts
    except Exception:
        session.rollback()
        raise
    finally:
        if owns_session:
            session.close()


def build_and_store(
    chunks: Sequence[Any], document_id: str, owner_id: str, *, index_revision: int = 0,
) -> Dict[str, int]:
    """Full pipeline for the Celery worker. No-op when ``kg_enabled`` is false."""
    if not settings.kg_enabled:
        return {"nodes": 0, "edges": 0, "skipped": 1}
    if not owner_id:
        logger.warning("KG build skipped: missing owner_id for document %s", document_id)
        return {"nodes": 0, "edges": 0, "skipped": 1}
    try:
        graph = extract_graph(chunks)
        return persist_graph(graph, document_id, owner_id, index_revision=index_revision)
    except Exception as exc:  # noqa: BLE001
        logger.warning("KG build failed for document %s (%s)", document_id, type(exc).__name__)
        return {"nodes": 0, "edges": 0, "error": 1}


# Optional Neo4j mirror
def _mirror_to_neo4j(document_id: str, owner_id: str, graph: ExtractedGraph, index_revision: int) -> None:
    try:
        from neo4j import GraphDatabase  # type: ignore
    except ImportError as exc:
        raise RuntimeError("neo4j driver not installed") from exc

    driver = GraphDatabase.driver(
        settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password or ""),
    )
    try:
        with driver.session() as neo:
            neo.run(
                "MATCH (n:Concept {document_id: $d}) WHERE coalesce(n.index_revision, 0) <= $r DETACH DELETE n",
                d=str(document_id), r=index_revision,
            )
            for tri in graph.triples:
                neo.run(
                    """
                    MERGE (s:Concept {document_id: $d, owner_id: $o, norm: $sn, index_revision: $r})
                      ON CREATE SET s.name = $sname
                    MERGE (t:Concept {document_id: $d, owner_id: $o, norm: $tn, index_revision: $r})
                      ON CREATE SET t.name = $tname
                    MERGE (s)-[r:REL {type: $rel}]->(t)
                    """,
                    d=str(document_id), o=str(owner_id), r=index_revision,
                    sn=_norm_name(tri.source), sname=tri.source,
                    tn=_norm_name(tri.target), tname=tri.target,
                    rel=tri.relation,
                )
    finally:
        driver.close()


# Query-time facts + mindmap
def _match_seed_nodes(
    session: Session,
    owner_id: str | None,
    query: str,
    document_id: Optional[str] = None,
    limit: int = 8,
    document_scope: Optional[ColumnElement[bool]] = None,
    published: list[tuple[uuid.UUID, int]] | None = None,
) -> List[KGNode]:
    tokens = [t for t in _WORD_RE.findall(fold_diacritics(query.lower())) if t not in _STOP and len(t) > 1]
    if not tokens:
        return []
    q = select(KGNode)
    if owner_id is not None:
        q = q.where(KGNode.owner_id == owner_id)
    if published is not None:
        q = q.where(tuple_(KGNode.document_id, KGNode.index_revision).in_(published))
    if document_id:
        q = q.where(KGNode.document_id == document_id)
    if document_scope is not None:
        q = q.where(KGNode.document_id.in_(select(Document.id).where(document_scope)))
    nodes = list(session.scalars(q).all())
    scored: List[Tuple[int, KGNode]] = []
    for node in nodes:
        name = node.norm_name or ""
        score = sum(1 for t in tokens if t in name)
        if score:
            scored.append((score, node))
    scored.sort(key=lambda x: (-x[0], x[1].name))
    return [n for _, n in scored[:limit]]


def facts_for_query(
    query: str,
    owner_id: str | None,
    document_id: Optional[str] = None,
    hops: Optional[int] = None,
    max_facts: Optional[int] = None,
    *,
    document_scope: Optional[ColumnElement[bool]] = None,
    published: list[tuple[uuid.UUID, int]] | None = None,
) -> List[str]:
    """Return human-readable facts ``A --relation--> B`` near query concepts."""
    if not settings.kg_enabled or not (owner_id or published) or not (query or "").strip():
        return []
    hops = settings.kg_hops if hops is None else hops
    max_facts = settings.kg_max_facts if max_facts is None else max_facts
    try:
        with Session(_get_sync_engine()) as session:
            seeds = _match_seed_nodes(
                session, owner_id, query, document_id, document_scope=document_scope, published=published,
            )
            if not seeds:
                return []
            frontier: Set[uuid.UUID] = {n.id for n in seeds}
            known = {n.id: n for n in seeds}
            facts: List[str] = []
            seen_edge: Set[uuid.UUID] = set()

            for _ in range(max(0, hops)):
                if not frontier or len(facts) >= max_facts:
                    break
                edge_q = select(KGEdge).where(
                    (KGEdge.source_id.in_(frontier)) | (KGEdge.target_id.in_(frontier)),
                )
                if owner_id is not None:
                    edge_q = edge_q.where(KGEdge.owner_id == owner_id)
                if published is not None:
                    edge_q = edge_q.where(tuple_(KGEdge.document_id, KGEdge.index_revision).in_(published))
                if document_id:
                    edge_q = edge_q.where(KGEdge.document_id == document_id)
                if document_scope is not None:
                    edge_q = edge_q.where(KGEdge.document_id.in_(select(Document.id).where(document_scope)))
                edges = list(session.scalars(edge_q).all())
                next_frontier: Set[uuid.UUID] = set()
                needed: Set[uuid.UUID] = set()
                for e in edges:
                    if e.id in seen_edge:
                        continue
                    needed.add(e.source_id)
                    needed.add(e.target_id)
                missing = [i for i in needed if i not in known]
                if missing:
                    for n in session.scalars(select(KGNode).where(KGNode.id.in_(missing))).all():
                        known[n.id] = n
                for e in edges:
                    if e.id in seen_edge:
                        continue
                    seen_edge.add(e.id)
                    src, tgt = known.get(e.source_id), known.get(e.target_id)
                    if not src or not tgt:
                        continue
                    facts.append(f"{src.name} --{e.relation}--> {tgt.name}")
                    if e.source_id not in frontier:
                        next_frontier.add(e.source_id)
                    if e.target_id not in frontier:
                        next_frontier.add(e.target_id)
                    if len(facts) >= max_facts:
                        break
                frontier = next_frontier - {n.id for n in seeds}
            return facts[:max_facts]
    except Exception as exc:  # noqa: BLE001
        logger.warning("KG facts_for_query failed: %s", exc)
        return []


def _rank_for_mindmap(
    nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]], max_nodes: int,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Keep a readable mindmap: drop clause-fragment nodes (graphs stored before the extractor was tightened),
    keep the ``max_nodes`` most connected / most mentioned concepts, and drop nodes left without any edge."""
    good = {n["id"] for n in nodes if _is_good_entity(n["name"])}
    edges = [e for e in edges if e["source"] in good and e["target"] in good and e["source"] != e["target"]]
    degree: Dict[str, int] = {}
    for e in edges:
        degree[e["source"]] = degree.get(e["source"], 0) + 1
        degree[e["target"]] = degree.get(e["target"], 0) + 1
    ranked = sorted(
        (n for n in nodes if n["id"] in degree),
        key=lambda n: (-degree[n["id"]], -len(n.get("chunk_indices") or []), n["name"].lower()),
    )
    keep = {n["id"] for n in ranked[:max_nodes]}
    edges = [e for e in edges if e["source"] in keep and e["target"] in keep]
    linked = {e["source"] for e in edges} | {e["target"] for e in edges}
    return [n for n in ranked if n["id"] in linked], edges


def mindmap_for_document(
    document_id: str, owner_id: str, max_nodes: int = MINDMAP_MAX_NODES, *, index_revision: int | None = None,
) -> Dict[str, Any]:
    """Serialise the document graph for a mindmap UI: ``{nodes, edges, stats}``.

    ``stats`` counts what is shown; ``total_nodes`` / ``total_edges`` count what is stored."""
    empty = {"nodes": [], "edges": [], "stats": {"nodes": 0, "edges": 0, "total_nodes": 0, "total_edges": 0}}
    if not owner_id or not document_id:
        return empty
    try:
        with Session(_get_sync_engine()) as session:
            node_query = select(KGNode).where(KGNode.document_id == document_id, KGNode.owner_id == owner_id)
            edge_query = select(KGEdge).where(KGEdge.document_id == document_id, KGEdge.owner_id == owner_id)
            if index_revision is not None:
                node_query = node_query.where(KGNode.index_revision == index_revision)
                edge_query = edge_query.where(KGEdge.index_revision == index_revision)
            nodes = list(session.scalars(node_query).all())
            edges = list(session.scalars(edge_query).all())
            node_payload = [
                {
                    "id": str(n.id),
                    # Graphs stored by the old extractor carry clause tails ("transformation that explicitly").
                    "name": _clip_object(n.name, max_words=6) or n.name,
                    "type": n.type or "concept",
                    "chunk_indices": json.loads(n.chunk_indices or "[]"),
                }
                for n in nodes
            ]
            edge_payload = [
                {
                    "id": str(e.id),
                    "source": str(e.source_id),
                    "target": str(e.target_id),
                    "relation": e.relation,
                    "weight": e.weight,
                    "chunk_index": e.chunk_index,
                }
                for e in edges
            ]
            shown_nodes, shown_edges = _rank_for_mindmap(node_payload, edge_payload, max_nodes)
            return {
                "nodes": shown_nodes,
                "edges": shown_edges,
                "stats": {
                    "nodes": len(shown_nodes), "edges": len(shown_edges),
                    "total_nodes": len(node_payload), "total_edges": len(edge_payload),
                },
            }
    except Exception as exc:  # noqa: BLE001
        logger.warning("mindmap_for_document failed: %s", exc)
        return empty


def format_facts_block(facts: Iterable[str]) -> str:
    lines = [f for f in facts if f]
    if not lines:
        return ""
    return "Knowledge-graph relations:\n" + "\n".join(f"- {line}" for line in lines)
