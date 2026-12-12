-- Primary-school classes (app/school): an admin creates teachers, classes and the pupils' accounts. One teacher has
-- one class and one class has one teacher; a class holds at most SCHOOL_CLASS_MAX_STUDENTS pupils (checked in code).
-- Teachers write or ask the AI for practice tests (blueprint = matrix + specification first, then the paper), pupils
-- take them online and the teacher sees the class statistics. Idempotent (applied by app/core/schema.py; see README).

CREATE TABLE IF NOT EXISTS school_classes (
    id           UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    name         VARCHAR(60)  NOT NULL,
    grade        SMALLINT     NOT NULL,
    school_year  VARCHAR(16)  NOT NULL DEFAULT '',
    join_code    VARCHAR(8)   NOT NULL UNIQUE,
    teacher_id   UUID         UNIQUE REFERENCES users(id) ON DELETE SET NULL,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- A pupil account created by the admin belongs to one class (NULL = not a class pupil).
ALTER TABLE users ADD COLUMN IF NOT EXISTS school_class_id UUID REFERENCES school_classes(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_users_school_class ON users(school_class_id) WHERE school_class_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS class_exams (
    id                 UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    class_id           UUID         NOT NULL REFERENCES school_classes(id) ON DELETE CASCADE,
    teacher_id         UUID         REFERENCES users(id) ON DELETE SET NULL,
    title              VARCHAR(200) NOT NULL DEFAULT '',
    subject            VARCHAR(16)  NOT NULL,
    term               VARCHAR(16)  NOT NULL,
    origin             VARCHAR(8)   NOT NULL DEFAULT 'ai',
    status             VARCHAR(24)  NOT NULL DEFAULT 'draft',
    settings_json      TEXT         NOT NULL DEFAULT '{}',
    blueprint_json     TEXT,
    blueprint_tries    SMALLINT     NOT NULL DEFAULT 0,
    reject_notes_json  TEXT         NOT NULL DEFAULT '[]',
    paper_json         TEXT,
    check_json         TEXT,
    job_error          TEXT,
    duration_min       SMALLINT,
    due_at             TIMESTAMPTZ,
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT now(),
    published_at       TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_class_exams_class ON class_exams(class_id, created_at DESC);

CREATE TABLE IF NOT EXISTS class_exam_attempts (
    id             UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    exam_id        UUID         NOT NULL REFERENCES class_exams(id) ON DELETE CASCADE,
    student_id     UUID         NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    answers_json   TEXT         NOT NULL DEFAULT '{}',
    score          FLOAT        NOT NULL DEFAULT 0,
    per_item_json  TEXT         NOT NULL DEFAULT '[]',
    started_at     TIMESTAMPTZ,
    submitted_at   TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_class_exam_attempts_exam ON class_exam_attempts(exam_id, student_id);
