-- Why a document failed to process, in words for the uploader (app/worker/tasks.py). Idempotent (app/core/schema.py).
ALTER TABLE documents ADD COLUMN IF NOT EXISTS error_message VARCHAR(500);
