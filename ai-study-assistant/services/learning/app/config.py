from asa_common.config import CommonSettings, configure


class Settings(CommonSettings):
    database_url: str = "postgresql+asyncpg://asa_learning:asa_learning@postgres:5432/asa_learning"
    max_concurrent_generations: int = 1

    # This service's own bucket: photos of class tests done on paper.
    minio_endpoint: str = "minio:9000"
    minio_root_user: str = "minioadmin"
    minio_root_password: str = "minioadmin"
    minio_bucket: str = "asa-exam-papers"

    # Practice banks (app/kids/elo.py): draw the learner's ability (Thompson sampling) instead of using the estimate.
    # Off: on simulated children the plain estimate chose better questions (scripts/thompson_sim.py).
    kid_thompson_enabled: bool = False
    kid_utc_offset_hours: int = 7         # a child's "day" for the daily limit and reports (Vietnam: UTC+7)
    kid_heartbeat_s: int = 60             # the kids screen reports "still open" this often; each beat = this much time

    # Class practice tests (app/school)
    school_ai_blueprint_max_tries: int = 3    # AI blueprints per test; after that the teacher writes it
    # Tests done on paper (app/school/photo.py); the model is VLM_MODEL.
    school_photo_timeout_s: float = 900.0     # per photo, in the background: a CPU needs minutes
    school_photo_retention_days: int = 30     # photos are deleted this long after the teacher's decision


settings = configure(Settings())
