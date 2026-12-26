-- Schema of the learning service. Runs at every start (asa_common/schema.py), so every statement is idempotent.
-- IDs of rows owned by other services (users, classes, documents) are plain UUIDs without a foreign key.

CREATE TABLE IF NOT EXISTS kid_profiles (
    user_id UUID PRIMARY KEY,
    stars INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS kid_activity (
    user_id UUID NOT NULL,
    day DATE NOT NULL,
    seconds INTEGER NOT NULL DEFAULT 0,
    questions INTEGER NOT NULL DEFAULT 0,
    hints INTEGER NOT NULL DEFAULT 0,
    correct INTEGER NOT NULL DEFAULT 0,
    safety INTEGER NOT NULL DEFAULT 0,
    last_beat_at TIMESTAMPTZ,
    CONSTRAINT kid_activity_pkey PRIMARY KEY (user_id, day)
);

CREATE TABLE IF NOT EXISTS safety_alerts (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    child_id UUID NOT NULL,
    category VARCHAR(32) NOT NULL,
    seen BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT safety_alerts_pkey PRIMARY KEY (id)
);
CREATE INDEX IF NOT EXISTS idx_safety_alerts_child ON safety_alerts (child_id, created_at DESC);

CREATE TABLE IF NOT EXISTS skill_attempts (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL,
    skill VARCHAR(32) NOT NULL,
    question VARCHAR(40) NOT NULL,
    given BIGINT,
    expected BIGINT NOT NULL,
    is_correct BOOLEAN NOT NULL,
    error_code VARCHAR(32),
    source VARCHAR(16) NOT NULL DEFAULT 'worksheet',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT skill_attempts_pkey PRIMARY KEY (id)
);
CREATE INDEX IF NOT EXISTS idx_skill_attempts_user_skill ON skill_attempts (user_id, skill, created_at);

CREATE TABLE IF NOT EXISTS elo_ratings (
    kind character(1) NOT NULL,
    key VARCHAR(96) NOT NULL,
    rating DOUBLE PRECISION NOT NULL DEFAULT 0,
    n INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT elo_ratings_pkey PRIMARY KEY (kind, key)
);

CREATE TABLE IF NOT EXISTS kid_rewards (
    user_id UUID NOT NULL,
    code VARCHAR(32) NOT NULL,
    earned_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT kid_rewards_pkey PRIMARY KEY (user_id, code)
);

CREATE TABLE IF NOT EXISTS flashcards (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL,
    kind VARCHAR(16) NOT NULL DEFAULT 'sum',
    front VARCHAR(120) NOT NULL,
    answer BIGINT,
    skill VARCHAR(32),
    source VARCHAR(32) NOT NULL,
    box SMALLINT NOT NULL DEFAULT 1,
    due_on DATE NOT NULL,
    reviews INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    last_reviewed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT flashcards_pkey PRIMARY KEY (id),
    CONSTRAINT uq_flashcards_user_front UNIQUE (user_id, front)
);
CREATE INDEX IF NOT EXISTS idx_flashcards_user_due ON flashcards (user_id, due_on);

CREATE TABLE IF NOT EXISTS drill_runs (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL,
    deck VARCHAR(32) NOT NULL,
    correct INTEGER NOT NULL,
    answered INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT drill_runs_pkey PRIMARY KEY (id)
);
CREATE INDEX IF NOT EXISTS idx_drill_runs_user_deck ON drill_runs (user_id, deck);

CREATE TABLE IF NOT EXISTS class_exams (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    class_id UUID NOT NULL,
    teacher_id UUID,
    title VARCHAR(200) NOT NULL DEFAULT '',
    subject VARCHAR(16) NOT NULL,
    term VARCHAR(16) NOT NULL,
    origin VARCHAR(8) NOT NULL DEFAULT 'ai',
    status VARCHAR(24) NOT NULL DEFAULT 'draft',
    settings_json TEXT NOT NULL DEFAULT '{}',
    blueprint_json TEXT,
    blueprint_tries SMALLINT NOT NULL DEFAULT 0,
    reject_notes_json TEXT NOT NULL DEFAULT '[]',
    paper_json TEXT,
    check_json TEXT,
    job_error TEXT,
    duration_min SMALLINT,
    due_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at TIMESTAMPTZ,
    CONSTRAINT class_exams_pkey PRIMARY KEY (id)
);
CREATE INDEX IF NOT EXISTS idx_class_exams_class ON class_exams (class_id, created_at DESC);

CREATE TABLE IF NOT EXISTS class_exam_attempts (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    exam_id UUID NOT NULL,
    student_id UUID NOT NULL,
    answers_json TEXT NOT NULL DEFAULT '{}',
    score DOUBLE PRECISION NOT NULL DEFAULT 0,
    per_item_json TEXT NOT NULL DEFAULT '[]',
    started_at TIMESTAMPTZ,
    submitted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT class_exam_attempts_pkey PRIMARY KEY (id),
    CONSTRAINT class_exam_attempts_exam_id_fkey FOREIGN KEY (exam_id) REFERENCES class_exams(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_class_exam_attempts_exam ON class_exam_attempts (exam_id, student_id);

CREATE TABLE IF NOT EXISTS class_exam_papers (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    exam_id UUID NOT NULL,
    student_id UUID NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'reading',
    object_keys_json TEXT NOT NULL DEFAULT '[]',
    read_json TEXT NOT NULL DEFAULT '{}',
    job_error TEXT,
    attempt_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    reviewed_at TIMESTAMPTZ,
    CONSTRAINT class_exam_papers_pkey PRIMARY KEY (id),
    CONSTRAINT class_exam_papers_attempt_id_fkey FOREIGN KEY (attempt_id) REFERENCES class_exam_attempts(id) ON DELETE SET NULL,
    CONSTRAINT class_exam_papers_exam_id_fkey FOREIGN KEY (exam_id) REFERENCES class_exams(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_class_exam_papers_exam ON class_exam_papers (exam_id, student_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_class_exam_papers_waiting ON class_exam_papers (exam_id, student_id) WHERE status IN ('reading', 'review');

CREATE TABLE IF NOT EXISTS class_exam_advice (
    id          UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    exam_id     UUID         NOT NULL REFERENCES class_exams(id) ON DELETE CASCADE,
    student_id  UUID         NOT NULL,
    attempt_id  UUID         NOT NULL REFERENCES class_exam_attempts(id) ON DELETE CASCADE,
    facts_json  TEXT         NOT NULL DEFAULT '{}',
    text        TEXT         NOT NULL DEFAULT '',
    source      VARCHAR(8)   NOT NULL DEFAULT 'rules',
    status      VARCHAR(8)   NOT NULL DEFAULT 'pending',
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    seen_at     TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_class_exam_advice ON class_exam_advice(exam_id, student_id);
CREATE INDEX IF NOT EXISTS idx_class_exam_advice_pending ON class_exam_advice(created_at) WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS processed_events (
    id UUID PRIMARY KEY,
    processed_at TIMESTAMPTZ NOT NULL
);
