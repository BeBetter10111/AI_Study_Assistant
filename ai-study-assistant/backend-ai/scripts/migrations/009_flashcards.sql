-- Review cards with their Leitner state (app/kids/flashcards.py): from worksheet mistakes and built-in decks.
-- Idempotent (applied by app/core/schema.py; see README).
CREATE TABLE IF NOT EXISTS flashcards (
    id               UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          UUID         NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind             VARCHAR(16)  NOT NULL DEFAULT 'sum',
    front            VARCHAR(120) NOT NULL,
    answer           BIGINT,
    skill            VARCHAR(32),
    source           VARCHAR(32)  NOT NULL,
    box              SMALLINT     NOT NULL DEFAULT 1,
    due_on           DATE         NOT NULL,
    reviews          INT          NOT NULL DEFAULT 0,
    lapses           INT          NOT NULL DEFAULT 0,
    last_reviewed_at TIMESTAMPTZ,
    created_at       TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT uq_flashcards_user_front UNIQUE (user_id, front)
);
CREATE INDEX IF NOT EXISTS idx_flashcards_user_due ON flashcards(user_id, due_on);
