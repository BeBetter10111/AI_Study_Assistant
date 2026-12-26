-- Schema of the study service. Runs at every start (asa_common/schema.py), so every statement is idempotent.
-- IDs of rows owned by other services (users, classes, documents) are plain UUIDs without a foreign key.

CREATE TABLE IF NOT EXISTS documents (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    owner_id UUID,
    filename VARCHAR(512) NOT NULL,
    mime_type VARCHAR(128),
    status VARCHAR(32) DEFAULT 'pending',
    storage_path VARCHAR(512),
    created_at TIMESTAMPTZ DEFAULT now(),
    size_bytes BIGINT,
    is_library BOOLEAN NOT NULL DEFAULT FALSE,
    grade_level SMALLINT,
    subject VARCHAR(32),
    textbook_series VARCHAR(32),
    error_message VARCHAR(500),
    index_revision INTEGER NOT NULL DEFAULT 0,
    CONSTRAINT documents_pkey PRIMARY KEY (id)
);
CREATE INDEX IF NOT EXISTS idx_documents_library ON documents (grade_level, textbook_series) WHERE is_library;

CREATE TABLE IF NOT EXISTS document_index_outbox (
    job_id UUID NOT NULL,
    document_id UUID NOT NULL,
    command JSON NOT NULL,
    state VARCHAR(16) NOT NULL,
    "position" INTEGER NOT NULL DEFAULT 0,
    due_at TIMESTAMPTZ NOT NULL,
    remove_original BOOLEAN NOT NULL DEFAULT FALSE,
    CONSTRAINT document_index_outbox_pkey PRIMARY KEY (job_id)
);
CREATE INDEX IF NOT EXISTS ix_document_index_outbox_document_id ON document_index_outbox (document_id);
CREATE INDEX IF NOT EXISTS ix_document_index_outbox_due_at ON document_index_outbox (due_at);

CREATE TABLE IF NOT EXISTS conversations (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL,
    title VARCHAR(200) NOT NULL DEFAULT '',
    document_id UUID,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT conversations_pkey PRIMARY KEY (id),
    CONSTRAINT conversations_document_id_fkey FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_conversations_owner ON conversations (owner_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS chat_messages (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL,
    role VARCHAR(16) NOT NULL,
    content TEXT NOT NULL,
    citations_json TEXT,
    intent VARCHAR(32),
    cached BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT chat_messages_pkey PRIMARY KEY (id),
    CONSTRAINT chat_messages_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_conv ON chat_messages (conversation_id, created_at);

CREATE TABLE IF NOT EXISTS quiz_attempts (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    user_id UUID,
    document_id UUID,
    quiz_id UUID,
    is_correct BOOLEAN,
    response_time_s DOUBLE PRECISION,
    hints_used INTEGER DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT quiz_attempts_pkey PRIMARY KEY (id),
    CONSTRAINT quiz_attempts_document_id_fkey FOREIGN KEY (document_id) REFERENCES documents(id)
);

CREATE TABLE IF NOT EXISTS user_rl_states (
    user_id UUID NOT NULL,
    difficulty_index INTEGER NOT NULL DEFAULT 0,
    reward_history_json TEXT NOT NULL DEFAULT '[]',
    updated_at TIMESTAMPTZ DEFAULT now(),
    answers_at_level INTEGER NOT NULL DEFAULT 0,
    ability_json TEXT,
    CONSTRAINT user_rl_states_pkey PRIMARY KEY (user_id)
);

CREATE TABLE IF NOT EXISTS exams (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL,
    document_id UUID,
    title VARCHAR(200) NOT NULL DEFAULT '',
    syllabus TEXT NOT NULL DEFAULT '',
    num_questions INTEGER NOT NULL DEFAULT 0,
    duration_min INTEGER,
    created_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT exams_pkey PRIMARY KEY (id),
    CONSTRAINT exams_document_id_fkey FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_exams_owner ON exams (owner_id, created_at DESC);

CREATE TABLE IF NOT EXISTS exam_questions (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    exam_id UUID NOT NULL,
    idx INTEGER NOT NULL,
    topic VARCHAR(255) NOT NULL DEFAULT '',
    question TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '[]',
    correct_index INTEGER NOT NULL,
    explanation TEXT NOT NULL DEFAULT '',
    CONSTRAINT exam_questions_pkey PRIMARY KEY (id),
    CONSTRAINT exam_questions_exam_id_fkey FOREIGN KEY (exam_id) REFERENCES exams(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_exam_questions_exam ON exam_questions (exam_id, idx);

CREATE TABLE IF NOT EXISTS exam_attempts (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    exam_id UUID NOT NULL,
    owner_id UUID NOT NULL,
    answers_json TEXT NOT NULL DEFAULT '[]',
    correct INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    score DOUBLE PRECISION NOT NULL DEFAULT 0,
    per_topic_json TEXT NOT NULL DEFAULT '{}',
    duration_s DOUBLE PRECISION,
    created_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT exam_attempts_pkey PRIMARY KEY (id),
    CONSTRAINT exam_attempts_exam_id_fkey FOREIGN KEY (exam_id) REFERENCES exams(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_exam_attempts_exam ON exam_attempts (exam_id);
CREATE INDEX IF NOT EXISTS idx_exam_attempts_owner ON exam_attempts (owner_id, created_at DESC);

CREATE TABLE IF NOT EXISTS question_bank_items (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL,
    document_id UUID,
    topic VARCHAR(255) NOT NULL DEFAULT '',
    qtype VARCHAR(16) NOT NULL DEFAULT 'mcq',
    difficulty VARCHAR(8) NOT NULL DEFAULT 'medium',
    question TEXT NOT NULL,
    options_json TEXT,
    correct_index INTEGER,
    answer_key TEXT NOT NULL DEFAULT '',
    rubric_json TEXT,
    explanation TEXT NOT NULL DEFAULT '',
    source_ref VARCHAR(255),
    status VARCHAR(16) NOT NULL DEFAULT 'draft',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT question_bank_items_pkey PRIMARY KEY (id),
    CONSTRAINT question_bank_items_document_id_fkey FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_bank_owner ON question_bank_items (owner_id, topic);

CREATE TABLE IF NOT EXISTS exam_papers (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL,
    title VARCHAR(200) NOT NULL DEFAULT '',
    snapshot_json TEXT NOT NULL DEFAULT '{}',
    total_points DOUBLE PRECISION NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT exam_papers_pkey PRIMARY KEY (id)
);
CREATE INDEX IF NOT EXISTS idx_papers_owner ON exam_papers (owner_id, created_at DESC);

CREATE TABLE IF NOT EXISTS event_outbox (
    id UUID PRIMARY KEY,
    type VARCHAR(64) NOT NULL,
    payload JSON NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    published_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_event_outbox_waiting ON event_outbox (created_at) WHERE published_at IS NULL;

CREATE TABLE IF NOT EXISTS processed_events (
    id UUID PRIMARY KEY,
    processed_at TIMESTAMPTZ NOT NULL
);
