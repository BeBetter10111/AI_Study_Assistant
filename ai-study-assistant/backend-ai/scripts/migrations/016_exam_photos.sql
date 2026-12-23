-- Class practice tests done on paper (app/school/photo.py): the pupil's photos, what the vision model read in them
-- and the teacher's decision. Only a confirmed paper becomes a class_exam_attempts row. The photos themselves are in
-- MinIO (object_keys_json) and are deleted some time after grading. Idempotent (applied by app/core/schema.py).
CREATE TABLE IF NOT EXISTS class_exam_papers (
    id                UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    exam_id           UUID         NOT NULL REFERENCES class_exams(id) ON DELETE CASCADE,
    student_id        UUID         NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status            VARCHAR(16)  NOT NULL DEFAULT 'reading',
    object_keys_json  TEXT         NOT NULL DEFAULT '[]',
    read_json         TEXT         NOT NULL DEFAULT '{}',
    job_error         TEXT,
    attempt_id        UUID         REFERENCES class_exam_attempts(id) ON DELETE SET NULL,
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    reviewed_at       TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_class_exam_papers_exam ON class_exam_papers(exam_id, student_id);
-- One paper waiting per pupil and test.
CREATE UNIQUE INDEX IF NOT EXISTS uq_class_exam_papers_waiting ON class_exam_papers(exam_id, student_id)
    WHERE status IN ('reading', 'review');
