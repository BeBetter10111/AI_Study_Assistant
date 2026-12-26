# Document index service

Reads uploaded files, splits them into passages, embeds them and answers searches. It owns Qdrant, the knowledge graph and
the index jobs. The study service owns the list of documents, the original files and who may read what.

## Indexing

1. Study stores the file in MinIO and writes a command to `document_index_outbox`.
2. Study sends it to the queue `document-index-v1`, again and again until it is confirmed.
3. `document-index-worker` reads the file (read-only access), writes passages and graph, and reports on the queue
   `document-status-v1`.
4. `study-worker` updates the document: `pending`, `chunking`, `embedded` or `failed`.

Messages are signed with `INDEX_SERVICE_TOKEN`; the formats are in `libs/asa_common/index_contracts.py`. Each upload or
rebuild is a new revision of the document. Study passes the readable documents with their revisions to every search, so old
or deleted passages never appear. Personal uploads go before textbooks. A temporary failure is tried up to four times.

Deleting a document removes it from the list at once (204). The file, passages and graph are cleaned up in the background,
and retried until it is done. The passages are
cleaned up a second time after five minutes, in case an index job was still writing. A document that was uploaded moments ago answers 409.

## Private API

Bearer token `INDEX_SERVICE_TOKEN`, no published port.

| Path | Purpose |
|---|---|
| `POST /v1/search` | passages from the given documents and revisions |
| `POST /v1/facts`, `/v1/mindmap` | knowledge graph of the given documents |
| `POST /v1/embedding`, `/v1/embeddings` | vectors, for the semantic cache and the check of answers |
| `GET /v1/ready` | database and Qdrant answer |
| `GET /health` | the process is alive |

The models are loaded at start-up. Until that is done (up to a minute, longer when they must be downloaded), chat answers
without the documents.

Settings go into `config/document_index.env`: `RAG_RERANK_ENABLED`, `INDEX_READ_CONCURRENCY` and the other fields of
`services/document_index/app/config.py`.

## Operations

```bash
docker compose exec study python -m app.document_index.operations report                # what is waiting
docker compose exec study python -m app.document_index.operations replay JOB_ID         # send a job again
docker compose exec study python -m app.document_index.operations rebuild DOCUMENT_ID   # index the file again
docker compose logs --timestamps study document-index-worker study-worker
```

A changed embedding model needs a rebuild of every document. `services/document_index/scripts/` has the INT8 conversion of
the models (`quantize_models`) and the removal of passages whose document is gone (`prune_orphan_vectors`).
