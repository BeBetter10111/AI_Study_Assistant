-- Child mode (grade-aware chat) and the shared textbook library. Idempotent; the backend also applies these at
-- startup (app/core/schema.py), so this file is needed only when AUTO_MIGRATE_SCHEMA=false.

-- The learner's school grade (1–12) and textbook series. NULL grade = adult learner (no change in behaviour).
ALTER TABLE users ADD COLUMN IF NOT EXISTS grade_level SMALLINT CHECK (grade_level BETWEEN 1 AND 12);
ALTER TABLE users ADD COLUMN IF NOT EXISTS textbook_series VARCHAR(32);

-- Library documents: uploaded by an admin, searchable by every learner of the matching grade / series.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS is_library BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS grade_level SMALLINT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS subject VARCHAR(32);
ALTER TABLE documents ADD COLUMN IF NOT EXISTS textbook_series VARCHAR(32);
CREATE INDEX IF NOT EXISTS idx_documents_library ON documents(grade_level, textbook_series) WHERE is_library;

-- Quiz difficulty for school learners moves on a window of answers (app/rl/agent.py: next_index_kid).
ALTER TABLE user_rl_states ADD COLUMN IF NOT EXISTS answers_at_level INT NOT NULL DEFAULT 0;
