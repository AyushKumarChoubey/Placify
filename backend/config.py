from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator
import secrets


class Settings(BaseSettings):
    database_url: str = "sqlite:///./placify.db"
    secret_key: str = secrets.token_urlsafe(32)
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    refresh_token_cookie_name: str = "refresh_token"

    # Streamlit's default port; add your deployed frontend URL later
    cors_origins: list[str] | str = [
        "http://localhost:8501",
        "http://127.0.0.1:8501",
    ]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v):
        if isinstance(v, str):
            import json
            try:
                return json.loads(v)
            except json.JSONDecodeError:
                return [origin.strip() for origin in v.split(",") if origin.strip()]
        return v

    @field_validator("cors_origins", mode="after")
    @classmethod
    def validate_cors_origins(cls, v):
        if isinstance(v, list):
            return v
        return [origin.strip() for origin in v.split(",") if origin.strip()]

    # Redis configuration for rate limiting
    redis_url: str = "redis://localhost:6379/0"
    redis_enabled: bool = True

    # Rate limiting configuration
    rate_limit_requests: int = 5
    rate_limit_window_seconds: int = 60
    rate_limit_challenge_requests: int = 10
    rate_limit_challenge_window_seconds: int = 300

    # Challenge configuration
    challenge_difficulty: int = 4  # Leading zeros for proof-of-work
    challenge_ttl_seconds: int = 300

    # Security settings
    secure_cookies: bool = False  # Set to True in production with HTTPS
    cors_allow_credentials: bool = True

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key(cls, v: str) -> str:
        # Allow shorter keys in test environments
        if len(v) < 32 and not v.startswith("test-") and v != "unit-test-only-key-not-for-use" and v != "synthetic-resume-api-key":
            raise ValueError("SECRET_KEY must be at least 32 characters")
        return v

    @field_validator("rate_limit_requests", "rate_limit_challenge_requests")
    @classmethod
    def validate_positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("Rate limit must be positive")
        return v

    @field_validator("rate_limit_window_seconds", "rate_limit_challenge_window_seconds")
    @classmethod
    def validate_window(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("Window must be positive")
        return v

    @field_validator("challenge_difficulty")
    @classmethod
    def validate_difficulty(cls, v: int) -> int:
        if v < 1 or v > 8:
            raise ValueError("Challenge difficulty must be between 1 and 8")
        return v


settings = Settings()