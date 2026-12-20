-- Adaptive practice (app/rl/bandit.py, app/kids/elo.py).
-- Idempotent (applied by app/core/schema.py; see README).

-- Thompson-sampling belief about the learner's ability, JSON [mean, variance]; NULL = start from the prior.
ALTER TABLE user_rl_states ADD COLUMN IF NOT EXISTS ability_json TEXT;

-- Elo ratings: kind 'u' = a learner's ability in one topic (key "<user id>:<skill>"),
-- kind 'i' = one question's difficulty (key = the question's stable id), learnt from every learner's answers.
CREATE TABLE IF NOT EXISTS elo_ratings (
    kind        CHAR(1)      NOT NULL,
    key         VARCHAR(96)  NOT NULL,
    rating      DOUBLE PRECISION NOT NULL DEFAULT 0,
    n           INT          NOT NULL DEFAULT 0,
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (kind, key)
);
