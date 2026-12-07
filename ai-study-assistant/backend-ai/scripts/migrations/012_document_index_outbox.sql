ALTER TABLE documents ADD COLUMN IF NOT EXISTS index_revision INTEGER NOT NULL DEFAULT 0;
ALTER TABLE kg_nodes ADD COLUMN IF NOT EXISTS index_revision INTEGER NOT NULL DEFAULT 0;
ALTER TABLE kg_edges ADD COLUMN IF NOT EXISTS index_revision INTEGER NOT NULL DEFAULT 0;
ALTER TABLE hint_requests ADD COLUMN IF NOT EXISTS index_sources JSON;

CREATE TABLE IF NOT EXISTS document_index_outbox (
    job_id UUID PRIMARY KEY,
    document_id UUID NOT NULL,
    command JSON NOT NULL,
    state VARCHAR(16) NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    due_at TIMESTAMPTZ NOT NULL,
    remove_original BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS ix_document_index_outbox_document_id ON document_index_outbox(document_id);
CREATE INDEX IF NOT EXISTS ix_document_index_outbox_due_at ON document_index_outbox(due_at);
