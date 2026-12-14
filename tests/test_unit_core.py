from src.core.config import settings


def test_core_settings_defaults() -> None:
    assert settings.PROJECT_NAME == "Online Cinema API"
    assert settings.API_V1_STR == "/api/v1"
    assert settings.ALGORITHM == "HS256"
    assert settings.ACCESS_TOKEN_EXPIRE_MINUTES > 0
    assert settings.REFRESH_TOKEN_EXPIRE_DAYS > 0


def test_stripe_urls_configured() -> None:
    assert "session_id={CHECKOUT_SESSION_ID}" in settings.STRIPE_SUCCESS_URL
    assert settings.STRIPE_CANCEL_URL.startswith("http")
