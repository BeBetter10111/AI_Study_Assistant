"""Private read API of the document index. The study service decides which documents and revisions may be searched."""
import logging
import secrets
import threading
from contextlib import asynccontextmanager

from asa_common.index_contracts import (
    Embedding,
    EmbeddingRead,
    Embeddings,
    EmbeddingsRead,
    FactsRead,
    GraphRead,
    Search,
)
from asa_common.request_limits import UploadSizeLimitMiddleware
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select

from app.config import settings
from app.models import Job
from app.rag import knowledge_graph
from app.rag import vector_store as search_engine
from app.rag.vector_store import embed_query, embed_texts, model_fingerprint, vector_store
from app.state import index_engine, migrate

logger = logging.getLogger(__name__)


def warm_up() -> None:
    """Load the models at start-up. Loading takes longer than callers wait, so the first questions after a restart
    would otherwise be answered without the documents."""
    try:
        embed_texts(["warm-up"])
        reranker = search_engine._get_reranker()
        if reranker is not None:
            reranker.predict([("warm-up", "warm-up")])
    except Exception:  # noqa: BLE001 - loaded again by the first request
        logger.warning("Could not load the search models at start-up", exc_info=True)


@asynccontextmanager
async def lifespan(_app):
    if not settings.index_service_token:
        raise RuntimeError("Set INDEX_SERVICE_TOKEN before starting the private index API")
    await run_in_threadpool(migrate)
    threading.Thread(target=warm_up, daemon=True).start()      # daemon: does not delay a shutdown
    yield


def authorize(authorization: str = Header(default="")) -> None:
    expected = f"Bearer {settings.index_service_token}".encode()
    if not settings.index_service_token or not secrets.compare_digest(authorization.encode(), expected):
        raise HTTPException(401, "Invalid index service credentials")


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
for path in ("/v1/search", "/v1/facts", "/v1/mindmap", "/v1/embedding", "/v1/embeddings"):
    app.add_middleware(UploadSizeLimitMiddleware, path=path, max_body_bytes=2 * 1024 * 1024)
slots = threading.BoundedSemaphore(max(1, settings.index_read_concurrency))


def capacity():
    if not slots.acquire(blocking=False):
        raise HTTPException(503, "Index service is busy")
    try:
        yield
    finally:
        slots.release()


@app.get("/health")
def live():
    return {"status": "ok"}


@app.get("/v1/ready", dependencies=[Depends(authorize), Depends(capacity)])
def ready():
    try:
        with index_engine().connect() as conn:
            conn.execute(select(Job.id).limit(1))
        vector_store.check_available()
    except Exception as exc:
        raise HTTPException(503, "Index service dependencies are unavailable") from exc
    return {"status": "ready"}


@app.post("/v1/search", dependencies=[Depends(authorize), Depends(capacity)])
def search(request: Search):
    published = {str(doc.document_id): doc.revision for doc in request.documents}
    hits = vector_store.search_similar_chunks(
        query=request.query, limit=request.limit, expansion_terms=request.expansion_terms, published=published,
        alpha=request.alpha,
    )
    if request.expand_articles:
        hits = vector_store.expand_legal_articles(hits, published=published)
        hits = vector_store.expand_textbook_continuations(hits, published=published)
    return {"version": 1, "hits": [
        hit for hit in hits if hit.get("document_id") in published
        and hit.get("index_revision") == published[hit["document_id"]]
    ]}


@app.post("/v1/facts", dependencies=[Depends(authorize), Depends(capacity)])
def facts(request: FactsRead):
    found = knowledge_graph.facts_for_query(
        request.query, published=[(doc.document_id, doc.revision) for doc in request.documents],
    )
    return {"version": 1, "facts": found}


@app.post("/v1/mindmap", dependencies=[Depends(authorize), Depends(capacity)])
def mindmap(request: GraphRead):
    return {
        "version": 1, "document": request.document,
        "graph": knowledge_graph.mindmap_for_document(
            str(request.document.document_id), str(request.owner_id), request.document.revision,
        ),
    }


@app.post("/v1/embedding", dependencies=[Depends(authorize), Depends(capacity)], response_model=Embedding)
def embedding(request: EmbeddingRead):
    return Embedding(vector=embed_query(request.query).tolist(), fingerprint=model_fingerprint())


@app.post("/v1/embeddings", dependencies=[Depends(authorize), Depends(capacity)], response_model=Embeddings)
def embeddings(request: EmbeddingsRead):
    """Normalised vectors of several texts at once (the study service checks answers against their sources)."""
    return Embeddings(vectors=embed_texts(request.texts).tolist())
