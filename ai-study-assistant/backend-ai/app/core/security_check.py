"""Check the security configuration at startup.

``JWT_SECRET`` defaults to ``change-me``. If the environment variable is forgotten, anyone can sign a valid token
for ANY user (including reading other people's documents) — so the backend refuses to start instead of running
silently with a secret that everyone knows.
"""
from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)

MIN_SECRET_LENGTH = 32
_PLACEHOLDERS = ("change-me", "changeme", "change_me", "secret", "password", "your-secret", "default")

HOWTO = 'Generate a strong secret:  python -c "import secrets; print(secrets.token_urlsafe(48))"  then set it as JWT_SECRET in .env'


def insecure_secret_reason(secret: Optional[str]) -> Optional[str]:
    """Return the reason if the secret is unsafe, otherwise None."""
    value = (secret or "").strip()
    if not value:
        return "JWT_SECRET is empty"
    lowered = value.lower()
    if any(p in lowered for p in _PLACEHOLDERS):
        return "JWT_SECRET is still the sample/default value"
    if len(value) < MIN_SECRET_LENGTH:
        return f"JWT_SECRET is too short ({len(value)} characters, at least {MIN_SECRET_LENGTH} required)"
    return None


def enforce_jwt_secret(secret: Optional[str], app_env: str) -> None:
    """production (default) => raise RuntimeError; any other environment => only a loud warning."""
    reason = insecure_secret_reason(secret)
    if reason is None:
        return
    message = f"Insecure configuration: {reason}. {HOWTO}"
    if (app_env or "production").strip().lower() in ("development", "dev", "local", "test"):
        logger.error("%s  (APP_ENV=%s so it still starts — do NOT use this configuration in a real deployment)",
                     message, app_env)
        return
    raise RuntimeError(message + "  (For trying it out on your own machine only: set APP_ENV=development.)")
