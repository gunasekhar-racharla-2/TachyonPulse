"""Application configuration management for TachyonPulse."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or `.env`."""

    model_config = SettingsConfigDict(
        env_prefix="TACHYON_",
        env_file=str(BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "TachyonPulse"
    app_version: str = "0.2.0"
    environment: Literal["development", "test", "production"] = "development"
    debug: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    )

    db_path: str = str(BACKEND_ROOT / "data" / "tachyonpulse.db")
    db_busy_timeout_ms: int = Field(default=5000, ge=100, le=60000)

    default_sample_interval_ms: int = Field(default=500, ge=50, le=10000)
    min_sample_interval_ms: int = Field(default=50, ge=10, le=5000)
    max_sample_interval_ms: int = Field(default=10000, ge=100, le=60000)
    event_loop_lag_threshold_ms: float = Field(default=50.0, ge=1.0, le=10000.0)
    max_in_memory_samples: int = Field(default=500, ge=10, le=10000)
    max_captured_stack_frames: int = Field(default=32, ge=1, le=256)
    cprofile_max_duration_sec: float = Field(default=10.0, ge=0.1, le=60.0)

    @field_validator("db_path")
    @classmethod
    def resolve_db_path(cls, value: str) -> str:
        """Resolve relative DB paths consistently against project root."""
        if value == ":memory:":
            return value
        path = Path(value)
        if not path.is_absolute():
            path = (PROJECT_ROOT / path).resolve()
        return str(path)

    @property
    def resolved_db_path(self) -> Path | str:
        """Return a Path for file-backed SQLite or `:memory:` for in-memory."""
        if self.db_path == ":memory:":
            return ":memory:"
        return Path(self.db_path)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
