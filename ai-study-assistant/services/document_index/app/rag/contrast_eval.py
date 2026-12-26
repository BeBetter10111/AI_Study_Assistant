"""Does retrieval tell opposites apart ("đèn đỏ" / "đèn xanh", "nên" / "không nên")?

Usage (Qdrant running):

    docker compose run --rm -v ./services/document_index/eval:/app/eval:ro document-index \\
        python -m app.rag.contrast_eval eval/contrast_set.jsonl --tag baseline

All passages are loaded into a temporary Qdrant collection (deleted at the end; the real one is never touched), then
the production search runs with each leg alone, fused, and fused + re-ranked:
    top1             the right passage is ranked first
    beats_opposite   the right passage is ranked above the passage about the opposite
    recall_at_4      the right passage is among the first 4
It also reports how many opposite questions are similar enough to share a semantic-cache entry, before and after the
cache's word guards.

Dataset: JSON-lines with kind, query_a, passage_a, query_b, passage_b (passage_b answers the opposite question).
"""
from __future__ import annotations

import argparse
import json
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
from asa_common.contrast import same_request

from app.config import settings

CACHE_THRESHOLD = 0.92      # the study service's default SEMANTIC_CACHE_THRESHOLD

FIELDS = ("kind", "query_a", "passage_a", "query_b", "passage_b")
METRICS = ("top1", "beats_opposite", "recall_at_4")
# name -> (dense weight, re-rank); None = the configured weight.
CONFIGS = {
    "dense": (1.0, False),
    "bm25": (0.0, False),
    "hybrid": (None, False),
    "hybrid+rerank": (None, True),
}


# ------------------------------------------------------------- pure helpers
def load_pairs(path: str | Path) -> List[Dict[str, str]]:
    pairs = []
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        row = json.loads(line)
        missing = [f for f in FIELDS if not row.get(f)]
        if missing:
            raise ValueError(f"line {n}: missing {', '.join(missing)}")
        pairs.append(row)
    if not pairs:
        raise ValueError("empty dataset")
    passages = [p[f] for p in pairs for f in ("passage_a", "passage_b")]
    if len(set(passages)) != len(passages):
        raise ValueError("passages must be unique")
    return pairs


def _cosine(a, b) -> float:
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)))


def score_ranking(ranked: Sequence[str], right: str, opposite: str) -> Dict[str, bool]:
    position = {text: i for i, text in reversed(list(enumerate(ranked)))}
    found = position.get(right)
    if found is None:
        return dict.fromkeys(METRICS, False)
    return {
        "top1": found == 0,
        "beats_opposite": found < position.get(opposite, len(ranked)),
        "recall_at_4": found < 4,
    }


def summarize(rows: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Dict[str, float]]]:
    """config -> kind (and "all") -> share of queries passing each metric."""
    groups: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    for row in rows:
        for kind in ("all", row["kind"]):
            groups.setdefault(row["config"], {}).setdefault(kind, []).append(row)
    return {
        config: {
            kind: {"n": len(items), **{m: sum(r[m] for r in items) / len(items) for m in METRICS}}
            for kind, items in kinds.items()
        }
        for config, kinds in groups.items()
    }


def cache_report(pairs: Sequence[Dict[str, str]], similarities: Sequence[float], threshold: float) -> Dict[str, Any]:
    rows = [{"kind": p["kind"], "query_a": p["query_a"], "query_b": p["query_b"], "similarity": float(sim),
             "above_threshold": bool(sim >= threshold), "guarded": not same_request(p["query_a"], p["query_b"])}
            for p, sim in zip(pairs, similarities)]
    risky = [r for r in rows if r["above_threshold"]]
    return {"threshold": threshold, "n_pairs": len(rows), "above_threshold": len(risky),
            "still_shared": sum(not r["guarded"] for r in risky), "rows": rows}


# ------------------------------------------------------------------ running
def _search(store: Any, query: str, config: str, published: Dict[str, int]) -> List[str]:
    alpha, rerank = CONFIGS[config]
    # Same candidate pool as production; its first results are what a smaller limit would return.
    hits = store.search_similar_chunks(query=query, limit=settings.rag_rerank_top_n, alpha=alpha, published=published)
    # The search logs its errors and returns []: only the keyword leg may really find nothing.
    if not hits and config != "bm25":
        raise RuntimeError(f"{config}: no result for {query!r} — the search failed, see the log")
    if rerank and len(hits) > 1 and "rerank_score" not in hits[0]:
        raise RuntimeError("the re-ranker did not run, see the log")
    return [h["content"] for h in hits]


def run(pairs: List[Dict[str, str]], tag: str = "", cache_threshold: float = CACHE_THRESHOLD) -> Dict[str, Any]:
    from app.rag.chunking import ChunkData
    from app.rag.vector_store import VectorStoreManager, embed_query, model_fingerprint

    fingerprint = model_fingerprint()
    store = VectorStoreManager(collection_name=f"contrast_eval_{uuid.uuid4().hex}")
    rerank_before = settings.rag_rerank_enabled
    rows: List[Dict[str, Any]] = []
    try:
        chunks = [ChunkData(content=p[f]) for p in pairs for f in ("passage_a", "passage_b")]
        document = str(uuid.uuid4())
        store.upsert_chunks(chunks, document_id=document)
        for config, (_, rerank) in CONFIGS.items():
            settings.rag_rerank_enabled = rerank
            for pair in pairs:
                for own, other in (("a", "b"), ("b", "a")):
                    query, right = pair[f"query_{own}"], pair[f"passage_{own}"]
                    ranked = _search(store, query, config, {document: 0})
                    rows.append({"config": config, "kind": pair["kind"], "query": query, "right": right,
                                 "first": ranked[0] if ranked else None,
                                 **score_ranking(ranked, right, pair[f"passage_{other}"])})
    finally:
        settings.rag_rerank_enabled = rerank_before
        store.client.delete_collection(store.collection_name)

    similarities = [_cosine(embed_query(p["query_a"]), embed_query(p["query_b"])) for p in pairs]
    return {
        "meta": {"created": datetime.now().isoformat(timespec="seconds"), "tag": tag, "n_pairs": len(pairs),
                 "models": fingerprint, "alpha": settings.rag_hybrid_alpha, "rrf_k": settings.rag_rrf_k,
                 "rerank_weight": settings.rag_rerank_weight},
        "summary": summarize(rows),
        "cache": cache_report(pairs, similarities, cache_threshold),
        "rows": rows,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Evaluate retrieval on questions about opposites.")
    ap.add_argument("dataset", help="Path to the .jsonl file of opposite pairs")
    ap.add_argument("--tag", default="", help="Label for the report file name")
    ap.add_argument("--out-dir", default="/tmp/eval_results")
    ap.add_argument("--cache-threshold", type=float, default=CACHE_THRESHOLD,
                    help="SEMANTIC_CACHE_THRESHOLD of the study service")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")

    report = run(load_pairs(args.dataset), args.tag, args.cache_threshold)
    path = Path(args.out_dir) / f"{datetime.now():%Y%m%d-%H%M%S}_{f'contrast-{args.tag}'.strip('-')}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{'config':<15}{'kind':<10}{'n':>4}" + "".join(f"{m:>16}" for m in METRICS))
    for config, kinds in report["summary"].items():
        for kind, s in kinds.items():
            print(f"{config:<15}{kind:<10}{s['n']:>4}" + "".join(f"{s[m]:>16.0%}" for m in METRICS))
    cache = report["cache"]
    print(f"\nSemantic cache: {cache['above_threshold']}/{cache['n_pairs']} opposite pairs reach similarity "
          f"{cache['threshold']}; {cache['still_shared']} would still share an answer.\nReport -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
