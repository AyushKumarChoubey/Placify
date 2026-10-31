from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./placify.db"
    secret_key: str
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    # Streamlit's default port; add your deployed frontend URL later
    cors_origins: list[str] = [
        "http://localhost:8501",
        "http://127.0.0.1:8501",
    ]

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()