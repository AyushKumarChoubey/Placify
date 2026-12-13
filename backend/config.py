from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./placify.db"
    secret_key: SecretStr
    recruiter_signup_code: SecretStr | None = None
    algorithm: Literal["HS256"] = "HS256"
    access_token_expire_minutes: int = 60

    cors_origins: list[str] = [
        "http://localhost:8501",
        "http://127.0.0.1:8501",
    ]

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value().encode("utf-8")) < 32:
            raise ValueError("SECRET_KEY must contain at least 32 UTF-8 bytes.")
        return value

    @field_validator("recruiter_signup_code", mode="before")
    @classmethod
    def normalize_recruiter_signup_code(cls, value):
        if value is None or not str(value).strip():
            return None
        return value

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
