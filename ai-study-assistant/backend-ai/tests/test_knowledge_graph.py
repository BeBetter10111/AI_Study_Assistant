"""Unit tests for GraphRAG extraction / formatting (no live DB or LLM)."""
import uuid

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import settings
from app.kids.library import readable_document_clause
from app.models.models import Base, Document, KGEdge, KGNode, User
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


def test_format_facts_block():
    assert kg.format_facts_block([]) == ""
    block = kg.format_facts_block(["A --is_a--> B"])
    assert "Knowledge-graph relations" in block
    assert "A --is_a--> B" in block


def test_facts_respect_current_library_scope(monkeypatch):
    owner_id = uuid.uuid4()
    learner = User(id=owner_id, role="Staff", grade_level=6, textbook_series="ket_noi")
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(settings, "kg_enabled", True)
    monkeypatch.setattr(kg, "_get_sync_engine", lambda: engine)

    try:
        with Session(engine) as db:
            for series, name in (("ket_noi", "allowed"), ("chan_troi", "outside")):
                document_id, source_id, target_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
                db.add_all([
                    Document(id=document_id, owner_id=owner_id, filename=f"{name}.md", is_library=True,
                             grade_level=6, textbook_series=series),
                    KGNode(id=source_id, owner_id=owner_id, document_id=document_id, name="Fraction",
                           norm_name="fraction"),
                    KGNode(id=target_id, owner_id=owner_id, document_id=document_id, name=name, norm_name=name),
                    KGEdge(owner_id=owner_id, document_id=document_id, source_id=source_id, target_id=target_id),
                ])
            db.commit()

        facts = kg.facts_for_query("fraction", owner_id, hops=1, document_scope=readable_document_clause(learner))
        assert facts == ["Fraction --related_to--> allowed"]
    finally:
        engine.dispose()


def test_triple_normalise_rejects_junk():
    assert kg.Triple("a", "is_a", "a").normalised() is None
    assert kg.Triple("the", "is_a", "and").normalised() is None
    ok = kg.Triple("Neural Network", "is_a", "Machine Learning Model").normalised()
    assert ok is not None
    assert ok.relation == "is_a"
