-- Timed mental-maths rounds (nhẩm nhanh, app/kids/drill.py): one row per finished 1-minute round, for best scores.
-- Idempotent (applied by app/core/schema.py; see README).
CREATE TABLE IF NOT EXISTS drill_runs (
    id          UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID         NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    deck        VARCHAR(32)  NOT NULL,
    correct     INT          NOT NULL,
    answered    INT          NOT NULL,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_drill_runs_user_deck ON drill_runs(user_id, deck);
