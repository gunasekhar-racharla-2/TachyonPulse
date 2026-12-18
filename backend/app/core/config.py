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
    auth_mode: Literal["required", "local_dev_bypass"] = "required"
    auth_secret_key: str | None = Field(default=None, min_length=16)
    auth_token_ttl_seconds: int = Field(default=3600, ge=60, le=86400)
    auth_bootstrap_admin_username: str | None = None
    auth_bootstrap_admin_password: str | None = None
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ]
    )

    db_path: str = str(BACKEND_ROOT / "data" / "tachyonpulse.db")
    db_busy_timeout_ms: int = Field(default=5000, ge=100, le=60000)

    default_sample_interval_ms: int = Field(default=500, ge=50, le=10000)
    async_probe_interval_ms: int = Field(default=200, ge=20, le=5000)
    min_sample_interval_ms: int = Field(default=50, ge=10, le=5000)
    max_sample_interval_ms: int = Field(default=10000, ge=100, le=60000)
    event_loop_lag_threshold_ms: float = Field(default=50.0, ge=1.0, le=10000.0)
    max_in_memory_samples: int = Field(default=500, ge=10, le=10000)
    max_captured_stack_frames: int = Field(default=32, ge=1, le=256)
    cprofile_max_duration_sec: float = Field(default=10.0, ge=0.1, le=60.0)

    # Process Security & Resource Quotas (Phase 10 Day 3)
    allow_external_pid_monitoring: bool = True
    allowed_pids: list[int] = Field(default_factory=list)
    redact_sensitive_process_data: bool = True
    max_active_sessions_per_user: int = Field(default=3, ge=1, le=50)
    max_active_sessions_global: int = Field(default=10, ge=1, le=200)
    max_snapshots_per_user: int = Field(default=100, ge=5, le=5000)
    max_snapshot_payload_bytes: int = Field(default=524288, ge=1024, le=10485760)
    max_request_body_bytes: int = Field(default=1048576, ge=4096, le=10485760)
    allow_workload_simulator: bool = False

    ws_default_interval_ms: int = Field(default=2000, ge=500, le=10000)
    ws_min_interval_ms: int = Field(default=500, ge=100, le=5000)
    ws_max_interval_ms: int = Field(default=10000, ge=1000, le=60000)
    ws_max_connections: int = Field(default=50, ge=1, le=500)
    ws_ticket_ttl_seconds: int = Field(default=30, ge=5, le=300)
    ws_max_connections_per_user: int = Field(default=10, ge=1, le=100)
    ws_message_rate_limit_count: int = Field(default=30, ge=5, le=1000)
    ws_message_rate_limit_window_sec: int = Field(default=10, ge=1, le=300)

    # SSRF & Rate Limiting (Phase 10 Day 4)
    watchdog_ssrf_protection: bool = True
    watchdog_allowed_hosts: list[str] = Field(default_factory=list)
    watchdog_max_redirects: int = Field(default=0, ge=0, le=5)

    rate_limit_enabled: bool = True
    rate_limit_login_max: int = Field(default=10, ge=1, le=500)
    rate_limit_login_window_sec: int = Field(default=60, ge=1, le=3600)
    rate_limit_bootstrap_max: int = Field(default=5, ge=1, le=100)
    rate_limit_bootstrap_window_sec: int = Field(default=300, ge=1, le=3600)
    rate_limit_api_key_max: int = Field(default=20, ge=1, le=500)
    rate_limit_api_key_window_sec: int = Field(default=60, ge=1, le=3600)
    rate_limit_session_max: int = Field(default=20, ge=1, le=500)
    rate_limit_session_window_sec: int = Field(default=60, ge=1, le=3600)
    rate_limit_profiling_max: int = Field(default=20, ge=1, le=500)
    rate_limit_profiling_window_sec: int = Field(default=60, ge=1, le=3600)
    rate_limit_export_max: int = Field(default=30, ge=1, le=500)
    rate_limit_export_window_sec: int = Field(default=60, ge=1, le=3600)
    rate_limit_watchdog_max: int = Field(default=20, ge=1, le=500)
    rate_limit_watchdog_window_sec: int = Field(default=60, ge=1, le=3600)
    rate_limit_ws_connect_max: int = Field(default=20, ge=1, le=500)
    rate_limit_ws_connect_window_sec: int = Field(default=60, ge=1, le=3600)

    regression_exec_time_pct_warning: float = Field(default=15.0, ge=1.0, le=1000.0)
    regression_exec_time_pct_critical: float = Field(default=40.0, ge=1.0, le=1000.0)
    regression_min_time_delta_ms: float = Field(default=1.0, ge=0.0, le=10000.0)
    regression_call_count_pct_warning: float = Field(default=25.0, ge=1.0, le=1000.0)
    regression_call_count_pct_critical: float = Field(default=75.0, ge=1.0, le=1000.0)
    regression_cpu_pct_warning: float = Field(default=15.0, ge=1.0, le=1000.0)
    regression_cpu_pct_critical: float = Field(default=35.0, ge=1.0, le=1000.0)
    regression_memory_pct_warning: float = Field(default=15.0, ge=1.0, le=1000.0)
    regression_memory_pct_critical: float = Field(default=35.0, ge=1.0, le=1000.0)
    regression_lag_ms_warning: float = Field(default=15.0, ge=0.5, le=10000.0)
    regression_lag_ms_critical: float = Field(default=40.0, ge=1.0, le=10000.0)

    watchdog_enabled: bool = True
    watchdog_default_check_interval_ms: int = Field(default=2000, ge=100, le=60000)
    watchdog_default_timeout_ms: int = Field(default=1000, ge=25, le=30000)
    watchdog_default_cooldown_sec: float = Field(default=30.0, ge=0.5, le=3600.0)
    watchdog_default_failure_threshold: int = Field(default=1, ge=1, le=20)
    watchdog_max_targets: int = Field(default=20, ge=1, le=200)
    watchdog_max_incidents: int = Field(default=500, ge=10, le=5000)
    watchdog_max_diagnostic_snapshots: int = Field(default=200, ge=10, le=2000)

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

    def validate_security_configuration(self) -> None:
        """Enforce fail-closed auth, SSRF, rate-limit, CORS, and secret configuration invariants."""
        loopback_hosts = {"127.0.0.1", "localhost", "::1"}
        if self.auth_mode != "required":
            if self.environment == "production":
                raise RuntimeError(
                    "Unsafe configuration: TACHYON_AUTH_MODE must be 'required' in production."
                )
            if self.host.strip().lower() not in loopback_hosts:
                raise RuntimeError(
                    "Unsafe configuration: TACHYON_AUTH_MODE='local_dev_bypass' is forbidden "
                    f"when binding to non-loopback host '{self.host}'."
                )
        if self.environment == "production":
            secret = (self.auth_secret_key or "").strip()
            weak_secrets = {"changeme", "change-me", "secret", "default", "dev-secret", "development"}
            if not secret or len(secret) < 16 or secret.lower() in weak_secrets or len(set(secret)) < 6:
                raise RuntimeError(
                    "Unsafe configuration: TACHYON_AUTH_SECRET_KEY must be a strong secret in production."
                )
            if self.debug:
                raise RuntimeError(
                    "Unsafe configuration: TACHYON_DEBUG must be false in production."
                )
            if self.allow_workload_simulator:
                raise RuntimeError(
                    "Unsafe configuration: TACHYON_ALLOW_WORKLOAD_SIMULATOR cannot be enabled in production."
                )
            if not self.rate_limit_enabled:
                raise RuntimeError(
                    "Unsafe configuration: TACHYON_RATE_LIMIT_ENABLED must be true in production."
                )
            if not self.watchdog_ssrf_protection:
                raise RuntimeError(
                    "Unsafe configuration: TACHYON_WATCHDOG_SSRF_PROTECTION must be true in production."
                )
            clean_origins = [o.strip() for o in self.cors_origins if o.strip()]
            if not clean_origins or any("*" in o for o in clean_origins):
                raise RuntimeError(
                    "Unsafe configuration: TACHYON_CORS_ORIGINS must define explicit trusted origins without wildcards in production."
                )
        if self.max_active_sessions_per_user > self.max_active_sessions_global:
            raise RuntimeError(
                "Invalid configuration: TACHYON_MAX_ACTIVE_SESSIONS_PER_USER cannot exceed "
                "TACHYON_MAX_ACTIVE_SESSIONS_GLOBAL."
            )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
