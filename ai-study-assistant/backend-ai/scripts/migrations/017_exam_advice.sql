-- What each pupil should work on after a class practice test, for the teacher (app/school/advice.py): one row per
-- pupil and test, from the first attempt. ``text`` starts as the rule-based wording (source 'rules', status 'pending')
-- and is replaced by the model's when that passes the checks. Idempotent (applied by app/core/schema.py).
CREATE TABLE IF NOT EXISTS class_exam_advice (
    id          UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    exam_id     UUID         NOT NULL REFERENCES class_exams(id) ON DELETE CASCADE,
    student_id  UUID         NOT NULL REFERENCES users(id) ON DELETE CASCADE,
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
