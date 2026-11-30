-- Practice room x AI core: the RL agent (app/rl) also adapts the code-practice level.
-- Idempotent: safe on an existing database (also applied at start-up by app/core/schema.py).
-- Note: databases created with an earlier 004 may still contain an unused `coin_transactions` table and a
-- `user_problem_solves.coins` column (the coin economy was removed). They are harmless; drop them manually if wanted.

CREATE TABLE IF NOT EXISTS user_practice_levels (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    difficulty_index INT NOT NULL DEFAULT 0,
    reward_history_json TEXT NOT NULL DEFAULT '[]',
    stuck_problems_json TEXT NOT NULL DEFAULT '[]',
    updated_at TIMESTAMPTZ DEFAULT now()
);
