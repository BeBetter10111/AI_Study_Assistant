-- Kids achievements (app/kids/rewards.py): one row per achievement a learner has earned, so its bonus stars are
-- given only once. Idempotent (applied by app/core/schema.py; see README).
CREATE TABLE IF NOT EXISTS kid_rewards (
    user_id    UUID         NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code       VARCHAR(32)  NOT NULL,
    earned_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, code)
);
