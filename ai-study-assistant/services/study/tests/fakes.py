"""Stand-ins for the document index."""
from app.document_index import client


def searching(monkeypatch, find):
    """Searches return ``find(query=, limit=, document_id=, user=, owner_id=, expansion_terms=, policy=)``."""

    async def search(user, query, limit, document_id=None, *, policy="study", expansion_terms=None, **_):
        hits = find(query=query, limit=limit, document_id=document_id, user=user, owner_id=str(user.id),
                    expansion_terms=expansion_terms, policy=policy)
        return [{"document_id": "d1", "index_revision": 1, **hit} for hit in hits]

    async def published(*_, **__):
        return {"d1": 1}

    async def facts(*_, **__):
        return []

    monkeypatch.setattr(client, "search", search)
    monkeypatch.setattr(client, "published", published)
    monkeypatch.setattr(client, "facts", facts)
