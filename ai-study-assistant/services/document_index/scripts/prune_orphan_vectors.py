"""Delete Qdrant points whose document no longer exists in the study service's catalog.

Orphans are left behind when documents were removed without a delete command. Searches never return them (only
published documents are searched), they just take up space. The catalog belongs to the study service, so it prints the
ids and they are piped in:

    docker compose exec -T study python -m app.document_index.operations ids \\
      | docker compose exec -T document-index python -m scripts.prune_orphan_vectors            # dry run
    (add --apply at the end to delete)
"""
from __future__ import annotations

import argparse
import sys
import uuid
from collections import Counter

from qdrant_client.http import models

from app.rag.vector_store import vector_store


def existing_document_ids() -> set[str]:
    return {str(uuid.UUID(line.strip())) for line in sys.stdin if line.strip()}


def point_counts() -> Counter:
    counts: Counter = Counter()
    offset = None
    while True:
        points, offset = vector_store.client.scroll(
            collection_name=vector_store.collection_name, limit=1000, offset=offset,
            with_payload=["document_id"], with_vectors=False,
        )
        counts.update(str((p.payload or {}).get("document_id")) for p in points)
        if offset is None:
            return counts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="Delete the orphan points (default: dry run)")
    args = ap.parse_args()

    known = existing_document_ids()
    if not known:
        raise SystemExit("No document ids on standard input: nothing is deleted.")
    orphans = {doc: n for doc, n in point_counts().items() if doc not in known}
    if not orphans:
        print("No orphan points.")
        return 0
    for doc, n in sorted(orphans.items(), key=lambda kv: -kv[1]):
        print(f"{doc}  {n} points")
    print(f"{len(orphans)} orphan document(s), {sum(orphans.values())} points in {vector_store.collection_name}")
    if not args.apply:
        print("Dry run: re-run with --apply to delete them.")
        return 0
    vector_store.client.delete(
        collection_name=vector_store.collection_name,
        points_selector=models.FilterSelector(filter=models.Filter(must=[
            models.FieldCondition(key="document_id", match=models.MatchAny(any=list(orphans))),
        ])),
        wait=True,
    )
    print("Deleted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
