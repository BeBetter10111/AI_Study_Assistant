-- Schema of the practice service. Runs at every start (asa_common/schema.py), so every statement is idempotent.
-- IDs of rows owned by other services (users, classes, documents) are plain UUIDs without a foreign key.

CREATE TABLE IF NOT EXISTS problems (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    slug VARCHAR(80) NOT NULL,
    title VARCHAR(200) NOT NULL,
    statement_md TEXT NOT NULL,
    input_format TEXT NOT NULL DEFAULT '',
    output_format TEXT NOT NULL DEFAULT '',
    constraints_md TEXT NOT NULL DEFAULT '',
    difficulty VARCHAR(16) NOT NULL DEFAULT 'easy',
    topics VARCHAR(255) NOT NULL DEFAULT '',
    time_limit_ms INTEGER NOT NULL DEFAULT 1000,
    memory_mb INTEGER NOT NULL DEFAULT 256,
    checker VARCHAR(32) NOT NULL DEFAULT 'tokens',
    reference_solution TEXT NOT NULL,
    generator_code TEXT,
    status VARCHAR(16) NOT NULL DEFAULT 'draft',
    source VARCHAR(16) NOT NULL DEFAULT 'manual',
    review_json TEXT,
    created_by UUID,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    published_at TIMESTAMPTZ,
    CONSTRAINT problems_pkey PRIMARY KEY (id),
    CONSTRAINT problems_slug_key UNIQUE (slug)
);
CREATE INDEX IF NOT EXISTS idx_problems_status ON problems (status);

CREATE TABLE IF NOT EXISTS problem_tests (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    problem_id UUID NOT NULL,
    idx INTEGER NOT NULL,
    input TEXT NOT NULL,
    expected_output TEXT NOT NULL,
    is_sample BOOLEAN NOT NULL DEFAULT FALSE,
    tag VARCHAR(32) NOT NULL DEFAULT 'basic',
    CONSTRAINT problem_tests_pkey PRIMARY KEY (id),
    CONSTRAINT uq_problem_tests_idx UNIQUE (problem_id, idx),
    CONSTRAINT problem_tests_problem_id_fkey FOREIGN KEY (problem_id) REFERENCES problems(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_problem_tests_problem ON problem_tests (problem_id);

CREATE TABLE IF NOT EXISTS submissions (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL,
    problem_id UUID NOT NULL,
    language VARCHAR(16) NOT NULL DEFAULT 'python',
    code TEXT NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'queued',
    verdict VARCHAR(8),
    passed INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    time_ms INTEGER,
    memory_kb INTEGER,
    results_json TEXT,
    diagnosis_json TEXT,
    reward_json TEXT,
    flagged BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT now(),
    finished_at TIMESTAMPTZ,
    CONSTRAINT submissions_pkey PRIMARY KEY (id),
    CONSTRAINT submissions_problem_id_fkey FOREIGN KEY (problem_id) REFERENCES problems(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_submissions_status ON submissions (status);
CREATE INDEX IF NOT EXISTS idx_submissions_user_problem ON submissions (user_id, problem_id, created_at);

CREATE TABLE IF NOT EXISTS hint_requests (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    submission_id UUID NOT NULL,
    user_id UUID NOT NULL,
    problem_id UUID NOT NULL,
    level INTEGER NOT NULL,
    content TEXT NOT NULL,
    source VARCHAR(16) NOT NULL DEFAULT 'template',
    created_at TIMESTAMPTZ DEFAULT now(),
    index_sources JSON,
    CONSTRAINT hint_requests_pkey PRIMARY KEY (id),
    CONSTRAINT uq_hint_submission_level UNIQUE (submission_id, level),
    CONSTRAINT hint_requests_problem_id_fkey FOREIGN KEY (problem_id) REFERENCES problems(id) ON DELETE CASCADE,
    CONSTRAINT hint_requests_submission_id_fkey FOREIGN KEY (submission_id) REFERENCES submissions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_hint_requests_user_problem ON hint_requests (user_id, problem_id);

CREATE TABLE IF NOT EXISTS user_problem_solves (
    user_id UUID NOT NULL,
    problem_id UUID NOT NULL,
    submission_id UUID,
    solved_at TIMESTAMPTZ DEFAULT now(),
    local_date DATE NOT NULL,
    hints_used INTEGER NOT NULL DEFAULT 0,
    CONSTRAINT user_problem_solves_pkey PRIMARY KEY (user_id, problem_id),
    CONSTRAINT user_problem_solves_problem_id_fkey FOREIGN KEY (problem_id) REFERENCES problems(id) ON DELETE CASCADE,
    CONSTRAINT user_problem_solves_submission_id_fkey FOREIGN KEY (submission_id) REFERENCES submissions(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS user_streaks (
    user_id UUID NOT NULL,
    current INTEGER NOT NULL DEFAULT 0,
    longest INTEGER NOT NULL DEFAULT 0,
    last_active_date DATE,
    updated_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT user_streaks_pkey PRIMARY KEY (user_id)
);

CREATE TABLE IF NOT EXISTS user_practice_levels (
    user_id UUID NOT NULL,
    difficulty_index INTEGER NOT NULL DEFAULT 0,
    reward_history_json TEXT NOT NULL DEFAULT '[]',
    stuck_problems_json TEXT NOT NULL DEFAULT '[]',
    updated_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT user_practice_levels_pkey PRIMARY KEY (user_id)
);

CREATE TABLE IF NOT EXISTS user_badges (
    user_id UUID NOT NULL,
    code VARCHAR(48) NOT NULL,
    awarded_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT user_badges_pkey PRIMARY KEY (user_id, code)
);

CREATE TABLE IF NOT EXISTS problem_generation_jobs (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    requested_by UUID,
    topic VARCHAR(200) NOT NULL,
    difficulty VARCHAR(16) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'queued',
    log_json TEXT,
    problem_id UUID,
    error TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    finished_at TIMESTAMPTZ,
    CONSTRAINT problem_generation_jobs_pkey PRIMARY KEY (id),
    CONSTRAINT problem_generation_jobs_problem_id_fkey FOREIGN KEY (problem_id) REFERENCES problems(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS processed_events (
    id UUID PRIMARY KEY,
    processed_at TIMESTAMPTZ NOT NULL
);
