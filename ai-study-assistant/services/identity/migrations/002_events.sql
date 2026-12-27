-- Event bookkeeping (asa_common/events.py). Runs at every start.
CREATE TABLE IF NOT EXISTS processed_events (
    id UUID PRIMARY KEY,
    processed_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS failed_events (
    id UUID PRIMARY KEY,
    type VARCHAR(64) NOT NULL,
    payload JSON NOT NULL,
    error VARCHAR(100) NOT NULL,
    attempts INTEGER NOT NULL,
    failed_at TIMESTAMPTZ NOT NULL
);
