CREATE TABLE IF NOT EXISTS users (
    id              UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    username        VARCHAR(150) UNIQUE NOT NULL,
    full_name       VARCHAR(255),
    email           VARCHAR(255) UNIQUE NOT NULL,
    phone           VARCHAR(30),
    hashed_password VARCHAR(255) NOT NULL,
    role            VARCHAR(50)  NOT NULL DEFAULT 'Staff',
    created_at      TIMESTAMPTZ  DEFAULT now()
);

CREATE TABLE IF NOT EXISTS documents (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id     UUID REFERENCES users(id),
    filename     VARCHAR(512) NOT NULL,
    mime_type    VARCHAR(128),
    status       VARCHAR(32) DEFAULT 'pending',
    storage_path VARCHAR(512),
    created_at   TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS quiz_attempts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         UUID REFERENCES users(id),
    document_id     UUID REFERENCES documents(id),
    quiz_id         UUID,
    is_correct      BOOLEAN,
    response_time_s FLOAT,
    hints_used      INT DEFAULT 0,
    created_at      TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS user_rl_states (
    user_id             UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    difficulty_index    INT  NOT NULL DEFAULT 0,
    reward_history_json TEXT NOT NULL DEFAULT '[]',
    updated_at          TIMESTAMPTZ DEFAULT now()
);

-- Very early databases were created before some of these columns existed. All are nullable or have a DEFAULT,
-- so adding them cannot fail on existing rows.
ALTER TABLE users ADD COLUMN IF NOT EXISTS full_name  VARCHAR(255);
ALTER TABLE users ADD COLUMN IF NOT EXISTS phone      VARCHAR(30);
ALTER TABLE users ADD COLUMN IF NOT EXISTS role       VARCHAR(50) NOT NULL DEFAULT 'Staff';
ALTER TABLE users ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT now();

ALTER TABLE documents ADD COLUMN IF NOT EXISTS owner_id     UUID REFERENCES users(id);
ALTER TABLE documents ADD COLUMN IF NOT EXISTS mime_type    VARCHAR(128);
ALTER TABLE documents ADD COLUMN IF NOT EXISTS status       VARCHAR(32) DEFAULT 'pending';
ALTER TABLE documents ADD COLUMN IF NOT EXISTS storage_path VARCHAR(512);
ALTER TABLE documents ADD COLUMN IF NOT EXISTS created_at   TIMESTAMPTZ DEFAULT now();

ALTER TABLE quiz_attempts ADD COLUMN IF NOT EXISTS user_id         UUID REFERENCES users(id);
ALTER TABLE quiz_attempts ADD COLUMN IF NOT EXISTS document_id     UUID REFERENCES documents(id);
ALTER TABLE quiz_attempts ADD COLUMN IF NOT EXISTS quiz_id         UUID;
ALTER TABLE quiz_attempts ADD COLUMN IF NOT EXISTS is_correct      BOOLEAN;
ALTER TABLE quiz_attempts ADD COLUMN IF NOT EXISTS response_time_s FLOAT;
ALTER TABLE quiz_attempts ADD COLUMN IF NOT EXISTS hints_used      INT DEFAULT 0;
ALTER TABLE quiz_attempts ADD COLUMN IF NOT EXISTS created_at      TIMESTAMPTZ DEFAULT now();
