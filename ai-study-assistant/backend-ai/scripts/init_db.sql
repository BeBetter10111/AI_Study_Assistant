CREATE TABLE IF NOT EXISTS users (
    id            UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    username      VARCHAR(150) UNIQUE NOT NULL,
    full_name     VARCHAR(255),
    email         VARCHAR(255) UNIQUE NOT NULL,
    phone         VARCHAR(30)  UNIQUE,
    hashed_password VARCHAR(255) NOT NULL,
    role          VARCHAR(50)  NOT NULL DEFAULT 'Staff',
    created_at    TIMESTAMPTZ  DEFAULT now(),
    password_changed_at TIMESTAMPTZ,
    grade_level   SMALLINT     CHECK (grade_level BETWEEN 1 AND 12),  -- NULL = adult; set = child mode
    textbook_series VARCHAR(32)                                       -- bộ sách; NULL = any series
);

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

CREATE TABLE IF NOT EXISTS documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id UUID REFERENCES users(id),
    filename VARCHAR(512) NOT NULL,
    mime_type VARCHAR(128),
    status VARCHAR(32) DEFAULT 'pending',
    storage_path VARCHAR(512),            
    size_bytes BIGINT,
    created_at TIMESTAMPTZ DEFAULT now(),
    -- Shared textbook library (app/kids/library.py)
    is_library BOOLEAN NOT NULL DEFAULT false,
    grade_level SMALLINT,
    subject VARCHAR(32),
    textbook_series VARCHAR(32)
);
CREATE INDEX IF NOT EXISTS idx_documents_library ON documents(grade_level, textbook_series) WHERE is_library;

CREATE TABLE IF NOT EXISTS quiz_attempts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID REFERENCES users(id),
    document_id UUID REFERENCES documents(id),
    quiz_id UUID,
    is_correct BOOLEAN,
    response_time_s FLOAT,
    hints_used INT DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS user_rl_states (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    difficulty_index INT NOT NULL DEFAULT 0,
    reward_history_json TEXT NOT NULL DEFAULT '[]',
    answers_at_level INT NOT NULL DEFAULT 0,   -- school learners: answers since the level last changed
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS conversations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(200) NOT NULL DEFAULT '',
    document_id UUID REFERENCES documents(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role VARCHAR(16) NOT NULL,
    content TEXT NOT NULL,
    citations_json TEXT,
    intent VARCHAR(32),
    cached BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_conversations_owner ON conversations(owner_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_chat_messages_conv ON chat_messages(conversation_id, created_at);

-- Practice room: problem bank, submissions, hints, streak / badges, AI problem-generation jobs.
-- Idempotent: safe to run on an existing database (the backend also applies it at start-up via app/core/schema.py).

CREATE TABLE IF NOT EXISTS problems (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug VARCHAR(80) UNIQUE NOT NULL,
    title VARCHAR(200) NOT NULL,
    statement_md TEXT NOT NULL,
    input_format TEXT NOT NULL DEFAULT '',
    output_format TEXT NOT NULL DEFAULT '',
    constraints_md TEXT NOT NULL DEFAULT '',
    difficulty VARCHAR(16) NOT NULL DEFAULT 'easy',
    topics VARCHAR(255) NOT NULL DEFAULT '',
    time_limit_ms INT NOT NULL DEFAULT 1000,
    memory_mb INT NOT NULL DEFAULT 256,
    checker VARCHAR(32) NOT NULL DEFAULT 'tokens',
    reference_solution TEXT NOT NULL,
    generator_code TEXT,
    status VARCHAR(16) NOT NULL DEFAULT 'draft',
    source VARCHAR(16) NOT NULL DEFAULT 'manual',
    review_json TEXT,
    created_by UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    published_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS problem_tests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    problem_id UUID NOT NULL REFERENCES problems(id) ON DELETE CASCADE,
    idx INT NOT NULL,
    input TEXT NOT NULL,
    expected_output TEXT NOT NULL,
    is_sample BOOLEAN NOT NULL DEFAULT false,
    tag VARCHAR(32) NOT NULL DEFAULT 'basic',
    CONSTRAINT uq_problem_tests_idx UNIQUE (problem_id, idx)
);

CREATE TABLE IF NOT EXISTS submissions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    problem_id UUID NOT NULL REFERENCES problems(id) ON DELETE CASCADE,
    language VARCHAR(16) NOT NULL DEFAULT 'python',
    code TEXT NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'queued',
    verdict VARCHAR(8),
    passed INT NOT NULL DEFAULT 0,
    total INT NOT NULL DEFAULT 0,
    time_ms INT,
    memory_kb INT,
    results_json TEXT,
    diagnosis_json TEXT,
    reward_json TEXT,
    flagged BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ DEFAULT now(),
    finished_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS hint_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    submission_id UUID NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    problem_id UUID NOT NULL REFERENCES problems(id) ON DELETE CASCADE,
    level INT NOT NULL,
    content TEXT NOT NULL,
    source VARCHAR(16) NOT NULL DEFAULT 'template',
    created_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT uq_hint_submission_level UNIQUE (submission_id, level)
);

CREATE TABLE IF NOT EXISTS user_problem_solves (
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    problem_id UUID NOT NULL REFERENCES problems(id) ON DELETE CASCADE,
    submission_id UUID REFERENCES submissions(id) ON DELETE SET NULL,
    solved_at TIMESTAMPTZ DEFAULT now(),
    local_date DATE NOT NULL,
    hints_used INT NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, problem_id)
);

CREATE TABLE IF NOT EXISTS user_streaks (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    current INT NOT NULL DEFAULT 0,
    longest INT NOT NULL DEFAULT 0,
    last_active_date DATE,
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS user_badges (
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code VARCHAR(48) NOT NULL,
    awarded_at TIMESTAMPTZ DEFAULT now(),
    PRIMARY KEY (user_id, code)
);

CREATE TABLE IF NOT EXISTS problem_generation_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    requested_by UUID REFERENCES users(id) ON DELETE SET NULL,
    topic VARCHAR(200) NOT NULL,
    difficulty VARCHAR(16) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'queued',
    log_json TEXT,
    problem_id UUID REFERENCES problems(id) ON DELETE SET NULL,
    error TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    finished_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_problems_status ON problems(status);
CREATE INDEX IF NOT EXISTS idx_problem_tests_problem ON problem_tests(problem_id);
CREATE INDEX IF NOT EXISTS idx_submissions_user_problem ON submissions(user_id, problem_id, created_at);
CREATE INDEX IF NOT EXISTS idx_submissions_status ON submissions(status);
CREATE INDEX IF NOT EXISTS idx_hint_requests_user_problem ON hint_requests(user_id, problem_id);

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
