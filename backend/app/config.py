from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://uct_app:uct_app@localhost:5432/uct_reservas"
    app_env: str = "development"
    auth_secret_key: str
    access_token_minutes: int = 30
    hikvision_mode: Literal["mock", "smartcampus_mock", "smartcampus_readonly", "hikcentral", "hikcentral_readonly"] = "mock"
    smartcampus_mode: Literal["mock", "readonly"] = "mock"
    smartcampus_base_url: str = "https://integrasmartcampus.uct.cl/api/lectura"
    smartcampus_api_key: str | None = None
    smartcampus_full_plate_identity_enabled: bool = False
    smartcampus_timeout_seconds: int = 120
    hikcentral_base_url: str | None = None
    hikcentral_user_id: str | None = None
    hikcentral_timeout_seconds: int = 10

    model_config = SettingsConfigDict(env_file="../.env", extra="ignore")

    @field_validator("auth_secret_key")
    @classmethod
    def validate_secret(cls, value: str) -> str:
        if len(value) < 32 or value.startswith("replace-"):
            raise ValueError("AUTH_SECRET_KEY must be a random secret of at least 32 characters")
        return value

    @field_validator("access_token_minutes")
    @classmethod
    def validate_token_lifetime(cls, value: int) -> int:
        if not 1 <= value <= 1440:
            raise ValueError("ACCESS_TOKEN_MINUTES must be between 1 and 1440")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
