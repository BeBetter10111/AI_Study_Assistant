-- Event bookkeeping (asa_common/events.py). Runs at every start.
CREATE TABLE IF NOT EXISTS event_outbox (
    id UUID PRIMARY KEY,
    type VARCHAR(64) NOT NULL,
    payload JSON NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    published_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_event_outbox_waiting ON event_outbox (created_at) WHERE published_at IS NULL;

CREATE TABLE IF NOT EXISTS failed_events (
    id UUID PRIMARY KEY,
    type VARCHAR(64) NOT NULL,
    payload JSON NOT NULL,
    error VARCHAR(100) NOT NULL,
    attempts INTEGER NOT NULL,
    failed_at TIMESTAMPTZ NOT NULL
);
