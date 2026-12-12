from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    environment: str = "development"
    api_prefix: str = "/api/v1"
    cors_origins: list[str] = ["http://localhost:5173"]
    database_url: str = "postgresql+psycopg://idmers:idmers@localhost:5432/idmers"
    redis_url: str = "redis://localhost:6379/0"
    model_path: Path = Path("models/landslide/2.0.0/model_bundle.joblib")
    feature_data_path: Path = Path("../../model/cp_landslide/data")
    nasa_power_timeout_seconds: float = 120.0
    sql_echo: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="IDMERS_",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
