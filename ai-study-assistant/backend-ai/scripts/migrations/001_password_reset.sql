-- Password reset with hashed one-time codes. Idempotent (applied by app/core/schema.py; see README).

ALTER TABLE users ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ;

-- A legacy password_reset_tokens table (a `token` VARCHAR(36) column that cannot hold a hash) is unused by the
-- application: drop it ONLY when it lacks the current columns, so it is recreated below. It holds nothing but
-- codes that expire within minutes. A table with the current layout is left untouched.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = current_schema() AND table_name = 'password_reset_tokens'
    ) AND (
        SELECT count(*) FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'password_reset_tokens'
          AND column_name IN ('id', 'user_id', 'token_hash', 'expires_at', 'verified_at', 'used',
                              'failed_attempts', 'created_at')
    ) < 8 THEN
        DROP TABLE password_reset_tokens;
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         UUID        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash      VARCHAR(64) NOT NULL,
    expires_at      TIMESTAMPTZ NOT NULL,
    verified_at     TIMESTAMPTZ,
    used            BOOLEAN     NOT NULL DEFAULT false,
    failed_attempts INT         NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_prt_token_hash ON password_reset_tokens(token_hash);
CREATE INDEX IF NOT EXISTS idx_prt_user_id    ON password_reset_tokens(user_id);
