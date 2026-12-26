"""Contrast evaluation: metrics, dataset, and cleanup of the temporary collection (no Qdrant or model needed)."""
from pathlib import Path

import numpy as np
import pytest

from app.config import settings
from app.rag import contrast_eval as ce
from app.rag import vector_store as vs

DATASET = Path(__file__).parents[1] / "eval" / "contrast_set.jsonl"
PAIR = {"kind": "color", "query_a": "đèn đỏ?", "passage_a": "dừng", "query_b": "đèn xanh?", "passage_b": "đi"}


def test_score_ranking():
    assert ce.score_ranking(["r", "o"], "r", "o") == {"top1": True, "beats_opposite": True, "recall_at_4": True}
    assert ce.score_ranking(["o", "r"], "r", "o") == {"top1": False, "beats_opposite": False, "recall_at_4": True}
    assert ce.score_ranking(["1", "2", "3", "4", "r"], "r", "o") == {
        "top1": False, "beats_opposite": True, "recall_at_4": False}
    assert not any(ce.score_ranking(["1"], "r", "o").values())   # not found never counts as a win


def test_summarize_groups_by_config_and_kind():
    row = {"config": "dense", "top1": True, "beats_opposite": True, "recall_at_4": True}
    summary = ce.summarize([{**row, "kind": "color"}, {**row, "kind": "negation", "top1": False}])
    assert summary["dense"]["all"]["top1"] == 0.5
    assert summary["dense"]["color"] == {"n": 1, "top1": 1.0, "beats_opposite": 1.0, "recall_at_4": 1.0}


def test_cache_report_counts_only_unguarded_similar_pairs():
    unguarded = {**PAIR, "query_a": "khi vui?", "query_b": "khi buồn?"}
    report = ce.cache_report([PAIR, unguarded, unguarded], [0.95, 0.95, 0.5], 0.92)
    assert (report["above_threshold"], report["still_shared"]) == (2, 1)


def test_dataset_is_valid():
    assert len(ce.load_pairs(DATASET)) >= 30


def test_dataset_rejects_missing_field(tmp_path):
    path = tmp_path / "bad.jsonl"
    path.write_text('{"kind": "color"}', encoding="utf-8")
    with pytest.raises(ValueError, match="query_a"):
        ce.load_pairs(path)


class _FakeStore:
    hits = [{"content": "dừng", "rerank_score": 1.0}, {"content": "đi", "rerank_score": 0.0}]
    deleted: list = []

    def __init__(self, collection_name):
        self.collection_name = collection_name
        self.client = self

    def upsert_chunks(self, chunks, document_id):
        self.document_id = document_id
        assert [c.content for c in chunks] == ["dừng", "đi"]

    def search_similar_chunks(self, *, published, **_):
        assert published == {self.document_id: 0}
        return self.hits

    def delete_collection(self, name):
        self.deleted.append(name)


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setattr(_FakeStore, "deleted", [])
    monkeypatch.setattr(vs, "VectorStoreManager", _FakeStore)
    monkeypatch.setattr(vs, "embed_query", lambda text: np.array([1.0, 0.0]))
    monkeypatch.setattr(vs, "model_fingerprint", lambda: "fake")
    monkeypatch.setattr(settings, "rag_rerank_enabled", True)
    return _FakeStore


def test_run_scores_every_config_and_cleans_up(store):
    report = ce.run([PAIR])
    assert set(report["summary"]) == set(ce.CONFIGS)
    assert report["summary"]["dense"]["all"]["top1"] == 0.5
    assert report["cache"]["still_shared"] == 0
    assert len(store.deleted) == 1 and store.deleted[0].startswith("contrast_eval_")
    assert settings.rag_rerank_enabled is True


@pytest.mark.parametrize("hits, message", [([], "search failed"), ([{"content": "dừng"}, {"content": "đi"}], "re-ranker")])
def test_run_fails_loudly_and_still_cleans_up(store, monkeypatch, hits, message):
    monkeypatch.setattr(store, "hits", hits)
    with pytest.raises(RuntimeError, match=message):
        ce.run([PAIR])
    assert len(store.deleted) == 1
    assert settings.rag_rerank_enabled is True
