-- Schema of the identity service. Runs at every start (asa_common/schema.py), so every statement is idempotent.
-- IDs of rows owned by other services (users, classes, documents) are plain UUIDs without a foreign key.

CREATE TABLE IF NOT EXISTS users (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    username VARCHAR(150) NOT NULL,
    full_name VARCHAR(255),
    email VARCHAR(255) NOT NULL,
    phone VARCHAR(30),
    hashed_password VARCHAR(255) NOT NULL,
    role VARCHAR(50) NOT NULL DEFAULT 'Staff',
    created_at TIMESTAMPTZ DEFAULT now(),
    password_changed_at TIMESTAMPTZ,
    grade_level SMALLINT,
    textbook_series VARCHAR(32),
    parent_id UUID,
    pin_hash VARCHAR(255),
    pin_failed INTEGER NOT NULL DEFAULT 0,
    pin_locked_until TIMESTAMPTZ,
    avatar VARCHAR(16),
    daily_limit_min SMALLINT,
    school_class_id UUID,
    CONSTRAINT users_grade_level_check CHECK (grade_level >= 1 AND grade_level <= 12),
    CONSTRAINT users_pkey PRIMARY KEY (id),
    CONSTRAINT users_email_key UNIQUE (email),
    CONSTRAINT users_username_key UNIQUE (username),
    CONSTRAINT users_parent_id_fkey FOREIGN KEY (parent_id) REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_users_parent ON users (parent_id) WHERE (parent_id IS NOT NULL);
CREATE INDEX IF NOT EXISTS idx_users_phone ON users (phone);
CREATE INDEX IF NOT EXISTS idx_users_school_class ON users (school_class_id) WHERE (school_class_id IS NOT NULL);

CREATE TABLE IF NOT EXISTS school_classes (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    name VARCHAR(60) NOT NULL,
    grade SMALLINT NOT NULL,
    school_year VARCHAR(16) NOT NULL DEFAULT '',
    join_code VARCHAR(8) NOT NULL,
    teacher_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT school_classes_pkey PRIMARY KEY (id),
    CONSTRAINT school_classes_join_code_key UNIQUE (join_code),
    CONSTRAINT school_classes_teacher_id_key UNIQUE (teacher_id),
    CONSTRAINT school_classes_teacher_id_fkey FOREIGN KEY (teacher_id) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id UUID NOT NULL DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL,
    token_hash VARCHAR(64) NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    verified_at TIMESTAMPTZ,
    used BOOLEAN NOT NULL DEFAULT FALSE,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT password_reset_tokens_pkey PRIMARY KEY (id),
    CONSTRAINT password_reset_tokens_user_id_fkey FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_prt_token_hash ON password_reset_tokens (token_hash);
CREATE INDEX IF NOT EXISTS idx_prt_user_id ON password_reset_tokens (user_id);

ALTER TABLE users DROP CONSTRAINT IF EXISTS users_school_class_id_fkey;
ALTER TABLE users ADD CONSTRAINT users_school_class_id_fkey FOREIGN KEY (school_class_id) REFERENCES school_classes(id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS event_outbox (
    id UUID PRIMARY KEY,
    type VARCHAR(64) NOT NULL,
    payload JSON NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    published_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_event_outbox_waiting ON event_outbox (created_at) WHERE published_at IS NULL;
