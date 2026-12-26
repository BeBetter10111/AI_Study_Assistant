CREATE TABLE IF NOT EXISTS index_jobs (
    id          UUID PRIMARY KEY,
    document_id UUID NOT NULL,
    revision    INTEGER NOT NULL,
    command     JSON NOT NULL,
    event       JSON,
    status      VARCHAR(16) NOT NULL,
    attempts    INTEGER NOT NULL,
    retry_at    TIMESTAMPTZ,
    CONSTRAINT uq_index_document_revision UNIQUE (document_id, revision)
);

CREATE TABLE IF NOT EXISTS kg_nodes (
    id             UUID PRIMARY KEY,
    owner_id       UUID NOT NULL,
    document_id    UUID NOT NULL,
    index_revision INTEGER NOT NULL DEFAULT 0,
    name           VARCHAR(255) NOT NULL,
    norm_name      VARCHAR(255) NOT NULL,
    type           VARCHAR(64),
    chunk_indices  TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_kg_nodes_document ON kg_nodes (document_id, index_revision);

CREATE TABLE IF NOT EXISTS kg_edges (
    id             UUID PRIMARY KEY,
    owner_id       UUID NOT NULL,
    document_id    UUID NOT NULL,
    index_revision INTEGER NOT NULL DEFAULT 0,
    source_id      UUID NOT NULL REFERENCES kg_nodes (id) ON DELETE CASCADE,
    target_id      UUID NOT NULL REFERENCES kg_nodes (id) ON DELETE CASCADE,
    relation       VARCHAR(128) NOT NULL DEFAULT 'related_to',
    weight         DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    chunk_index    INTEGER
);
CREATE INDEX IF NOT EXISTS idx_kg_edges_document ON kg_edges (document_id, index_revision);
CREATE INDEX IF NOT EXISTS idx_kg_edges_source ON kg_edges (source_id);
CREATE INDEX IF NOT EXISTS idx_kg_edges_target ON kg_edges (target_id);
