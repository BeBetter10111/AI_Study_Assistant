-- Family accounts (app/kids/family.py): a child account belongs to a parent, signs in with avatar + PIN, has a
-- daily time limit, and the parent sees daily usage and safety alerts. Idempotent (applied by app/core/schema.py; see README).

-- Child accounts. NULL parent_id = an ordinary account (no change in behaviour).
ALTER TABLE users ADD COLUMN IF NOT EXISTS parent_id        UUID REFERENCES users(id) ON DELETE CASCADE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS pin_hash         VARCHAR(255);
ALTER TABLE users ADD COLUMN IF NOT EXISTS pin_failed       INT NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS pin_locked_until TIMESTAMPTZ;
ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar           VARCHAR(16);
ALTER TABLE users ADD COLUMN IF NOT EXISTS daily_limit_min  SMALLINT;          -- NULL / 0 = no daily limit
ALTER TABLE users ADD COLUMN IF NOT EXISTS kid_stars        INT NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_users_parent ON users(parent_id) WHERE parent_id IS NOT NULL;

-- One phone number may serve a whole family: drop the old UNIQUE rule (no data is touched), keep a plain index.
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_phone_key;
CREATE INDEX IF NOT EXISTS idx_users_phone ON users(phone);

-- Per child and day (Vietnam school time): time on the kids screen, questions, hints, correct answers, safety events.
CREATE TABLE IF NOT EXISTS kid_activity (
    user_id      UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day          DATE NOT NULL,
    seconds      INT  NOT NULL DEFAULT 0,
    questions    INT  NOT NULL DEFAULT 0,
    hints        INT  NOT NULL DEFAULT 0,
    correct      INT  NOT NULL DEFAULT 0,
    safety       INT  NOT NULL DEFAULT 0,
    last_beat_at TIMESTAMPTZ,
    PRIMARY KEY (user_id, day)
);

-- Safety-screen hits for a parent to see: category and time only, never the child's words.
CREATE TABLE IF NOT EXISTS safety_alerts (
    id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    child_id   UUID        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category   VARCHAR(32) NOT NULL,
    seen       BOOLEAN     NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_safety_alerts_child ON safety_alerts(child_id, created_at DESC);
