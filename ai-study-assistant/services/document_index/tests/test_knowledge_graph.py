"""Unit tests for GraphRAG extraction / formatting (no live DB or LLM)."""
import uuid

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Base, KGEdge, KGNode
from app.rag import knowledge_graph as kg
from app.rag.chunking import ChunkData


def test_extract_heuristic_english_is_a():
    chunks = [ChunkData(content="Photosynthesis is a process that converts light energy.")]
    graph = kg.extract_heuristic(chunks)
    assert graph.triples
    assert any(t.relation == "is_a" for t in graph.triples)
    assert any("Photosynthesis" in t.source for t in graph.triples)


def test_extract_heuristic_vietnamese_causes():
    chunks = [ChunkData(content="Hút thuốc gây ra ung thư phổi ở nhiều bệnh nhân.")]
    graph = kg.extract_heuristic(chunks)
    assert any(t.relation == "causes" for t in graph.triples)


def test_extract_skips_summary_chunks():
    chunks = [
        ChunkData(content="Summary only", extra={"is_summary": True}),
        ChunkData(content="Insulin is a hormone that regulates blood sugar."),
    ]
    graph = kg.extract_heuristic(chunks)
    assert all(t.chunk_index == 1 for t in graph.triples)


def test_facts_and_mindmap_only_use_the_published_revisions(monkeypatch):
    owner_id = uuid.uuid4()
    readable, other = uuid.uuid4(), uuid.uuid4()
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(settings, "kg_enabled", True)
    monkeypatch.setattr(kg, "index_engine", lambda: engine)

    try:
        with Session(engine) as db:
            for name, document_id, revision in (("allowed", readable, 2), ("old", readable, 1), ("outside", other, 1)):
                source_id, target_id = uuid.uuid4(), uuid.uuid4()
                db.add_all([
                    KGNode(id=source_id, owner_id=owner_id, document_id=document_id, name="Fraction",
                           norm_name="fraction", index_revision=revision),
                    KGNode(id=target_id, owner_id=owner_id, document_id=document_id, name=name, norm_name=name,
                           index_revision=revision),
                    KGEdge(owner_id=owner_id, document_id=document_id, source_id=source_id, target_id=target_id,
                           index_revision=revision),
                ])
            db.commit()

        facts = kg.facts_for_query("fraction", [(readable, 2)], hops=1)
        assert facts == ["Fraction --related_to--> allowed"]
        graph = kg.mindmap_for_document(str(readable), str(owner_id), 2)
        assert {n["name"] for n in graph["nodes"]} == {"Fraction", "allowed"}
    finally:
        engine.dispose()


def test_triple_normalise_rejects_junk():
    assert kg.Triple("a", "is_a", "a").normalised() is None
    assert kg.Triple("the", "is_a", "and").normalised() is None
    ok = kg.Triple("Neural Network", "is_a", "Machine Learning Model").normalised()
    assert ok is not None
    assert ok.relation == "is_a"
