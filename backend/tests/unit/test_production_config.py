import pytest
from pydantic import ValidationError

from app.core.config import Settings

PRODUCTION_SECRETS = {
    "environment": "production",
    "session_secret": "s" * 32,
    "admin_token": "a" * 32,
    "cors_origins_raw": "https://support.example.com",
}


def test_production_configuration_accepts_exact_vercel_origin() -> None:
    settings = Settings(**PRODUCTION_SECRETS)
    assert settings.cors_origins == ["https://support.example.com"]


@pytest.mark.parametrize(
    "override",
    [
        {"session_secret": "local-development-secret-at-least-32-characters"},
        {"admin_token": "local-admin-token"},
        {"demo_chaos_enabled": True},
        {"cors_origins_raw": "*"},
    ],
)
def test_production_configuration_fails_closed(override: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Settings(**(PRODUCTION_SECRETS | override))
