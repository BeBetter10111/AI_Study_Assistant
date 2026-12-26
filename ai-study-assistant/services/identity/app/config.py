from asa_common.config import CommonSettings, configure


class Settings(CommonSettings):
    database_url: str = "postgresql+asyncpg://asa_identity:asa_identity@postgres:5432/asa_identity"

    # Only this service signs and reads access tokens.
    jwt_secret: str = "change-me"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24

    # Password reset (forgot-password flow)
    password_reset_expire_minutes: int = 15       # lifetime of the emailed code
    password_reset_session_minutes: int = 10      # lifetime of the reset session after the code is verified
    password_reset_resend_cooldown_s: int = 60    # min gap between two code requests for one account
    password_reset_max_attempts: int = 5          # wrong-code attempts before the code is burned

    # SMTP (leave SMTP_HOST empty in dev: the code is written to this service's log instead)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_starttls: bool = True
    smtp_use_ssl: bool = False

    # Login: after this many FAILED attempts in the window, soft-lock the account: at most one attempt every
    # `login_soft_lock_interval_s` seconds (from any IP). A successful login clears the counter. 0 = disabled.
    login_fail_threshold: int = 8
    login_fail_window_s: int = 900
    login_soft_lock_interval_s: int = 15
    login_throttle_redis_timeout_s: float = 0.5

    # Family accounts and school classes
    family_max_children: int = 6
    family_device_days: int = 365         # how long a family device stays set up (avatar + PIN sign-in)
    kid_pin_max_failures: int = 5         # wrong PINs in a row before the child profile is locked for a while
    kid_pin_lock_minutes: int = 10
    school_class_max_students: int = 45


settings = configure(Settings())
