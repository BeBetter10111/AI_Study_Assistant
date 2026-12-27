-- Event bookkeeping (asa_common/events.py). Runs at every start.
CREATE TABLE IF NOT EXISTS processed_events (
    id UUID PRIMARY KEY,
    processed_at TIMESTAMPTZ NOT NULL
);

