"""Central configuration, read from environment variables / .env.

Uses pydantic-settings so every value is typed and validated at startup.
No secrets live in source code.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Multilingual AI Helpdesk"
    environment: str = "development"
    database_url: str = "sqlite:///./data/helpdesk.db"
    secret_key: str = "dev-only-change-me"

    llm_provider: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_base_url: str = ""

    triage_confidence_threshold: float = 0.55

    sla_urgent_hours: float = 1
    sla_high_hours: float = 4
    sla_medium_hours: float = 24
    sla_low_hours: float = 72


@lru_cache
def get_settings() -> Settings:
    return Settings()
