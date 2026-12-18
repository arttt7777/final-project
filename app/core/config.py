"""Настройки приложения. Единственное место, где читается окружение."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- База данных ---
    database_url: str = "postgresql+asyncpg://booking:booking@localhost:5432/booking"
    db_echo: bool = False

    # --- Аутентификация ---
    jwt_secret: str = Field(min_length=16)
    jwt_algorithm: str = "HS256"
    jwt_ttl_minutes: int = 60

    # --- Производственный календарь ---
    calendar_base_url: str = "https://isdayoff.ru"
    calendar_connect_timeout: float = 1.0
    calendar_read_timeout: float = 2.0
    calendar_max_attempts: int = 3
    calendar_backoff_base: float = 0.2
    calendar_backoff_jitter: float = 0.2

    # --- Бизнес-параметры ---
    business_timezone: str = "Europe/Moscow"
    pending_ttl_minutes: int = 15
    expire_interval_seconds: float = 30.0
    max_active_bookings: int = 5

    # --- Пагинация ---
    page_limit_max: int = 100


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
