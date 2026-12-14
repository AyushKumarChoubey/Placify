from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


_SECRET_PLACEHOLDERS = frozenset(
    {
        "changeme",
        "change-me",
        "change_me",
        "your-secret-key",
        "your_secret_key",
        "replace-me",
        "replace_me",
        "placeholder",
        "example-secret",
        "default-secret",
        "secret-key",
        "password",
    }
)
_SECRET_PLACEHOLDER_MARKERS = (
    "change-me",
    "changeme",
    "your-secret",
    "your_secret",
    "replace-me",
    "replace_me",
    "placeholder",
    "example-secret",
    "default-secret",
    "password",
)


class Settings(BaseSettings):
    database_url: str = "sqlite:///./placify.db"
    secret_key: SecretStr
    algorithm: Literal["HS256"] = "HS256"
    access_token_expire_minutes: int = 60

    # Streamlit's default port; add your deployed frontend URL later
    cors_origins: list[str] = [
        "http://localhost:8501",
        "http://127.0.0.1:8501",
    ]

    @field_validator("secret_key", mode="before")
    @classmethod
    def validate_secret_key(cls, value: object) -> object:
        if isinstance(value, SecretStr):
            secret = value.get_secret_value()
        elif isinstance(value, str):
            secret = value
        else:
            raise ValueError("SECRET_KEY must be a strong, non-placeholder value.")

        normalized = secret.strip().casefold()
        if (
            len(secret.encode("utf-8")) < 32
            or normalized in _SECRET_PLACEHOLDERS
            or any(marker in normalized for marker in _SECRET_PLACEHOLDER_MARKERS)
            or len(set(secret)) < 8
        ):
            raise ValueError("SECRET_KEY must be a strong, non-placeholder value.")
        return secret

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        hide_input_in_errors=True,
    )


settings = Settings()
