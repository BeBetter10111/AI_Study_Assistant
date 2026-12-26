"""The service refuses to start with a JWT_SECRET somebody could guess."""
import pytest

from app.config import settings
from app.core.security_check import enforce_jwt_secret, insecure_secret_reason


@pytest.mark.parametrize("secret", [None, "", "   ", "change-me", "CHANGE-ME-please-make-it-long-enough-123456",
                                    "short", "x" * 31, "my-super-password-that-is-long-enough-123"])
def test_weak_secrets_are_rejected(secret):
    assert insecure_secret_reason(secret) is not None


@pytest.mark.parametrize("secret", ["a" * 32, "037" + "f" * 61, "Zx9-" * 12])
def test_strong_secrets_are_accepted(secret):
    assert insecure_secret_reason(secret) is None


def test_enforce_raises_in_production_and_only_warns_in_development(caplog):
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        enforce_jwt_secret("change-me", "production")
    with pytest.raises(RuntimeError):
        enforce_jwt_secret("change-me", "")                      # Empty value => treat as production.
    with caplog.at_level("ERROR"):
        enforce_jwt_secret("change-me", "development")           # Does not raise.
    assert "JWT_SECRET" in caplog.text
    enforce_jwt_secret("a" * 40, "production")                   # Strong secret: no error.


async def test_service_refuses_to_start_with_the_default_secret(monkeypatch):
    import app.main as m

    monkeypatch.setattr(settings, "jwt_secret", "change-me")
    monkeypatch.setattr(settings, "app_env", "production")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        await m.startup()
