-- Answers to generated arithmetic sums, per skill, with the diagnosed mistake (app/kids/worksheet.py, mistakes.py).
-- Idempotent (applied by app/core/schema.py; see README).
CREATE TABLE IF NOT EXISTS skill_attempts (
    id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    UUID        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    skill      VARCHAR(32) NOT NULL,
    question   VARCHAR(40) NOT NULL,
    given      BIGINT,
    expected   BIGINT      NOT NULL,
    is_correct BOOLEAN     NOT NULL,
    error_code VARCHAR(32),
    source     VARCHAR(16) NOT NULL DEFAULT 'worksheet',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_skill_attempts_user_skill ON skill_attempts(user_id, skill, created_at);
