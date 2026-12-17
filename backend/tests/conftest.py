"""Shared pytest fixtures for TachyonPulse backend tests."""

from __future__ import annotations

from pathlib import Path
from typing import AsyncIterator

import httpx
import pytest

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    """Create isolated Settings backed by a temporary SQLite database file."""
    return Settings(
        environment="test",
        log_level="WARNING",
        db_path=str(tmp_path / "test_tachyonpulse.db"),
        default_sample_interval_ms=100,
        event_loop_lag_threshold_ms=25.0,
        allow_workload_simulator=True,
    )


@pytest.fixture
async def async_client(test_settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    """Provide an HTTPX AsyncClient wired to a lifespan-managed FastAPI app."""
    app = create_app(test_settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            yield client
