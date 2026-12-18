"""Shared pytest fixtures and authenticated client helpers for TachyonPulse tests."""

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
        watchdog_allowed_hosts=["127.0.0.1"],
    )


async def authenticate_async_client(
    client: httpx.AsyncClient,
    *,
    username: str = "test_admin",
    password: str = "AdminPassword!2026",
) -> dict[str, str]:
    """Bootstrap (if needed), log in cleanly, attach Bearer header, and return user payload."""
    boot = await client.post(
        "/api/v1/auth/bootstrap",
        json={"username": username, "password": password},
    )
    assert boot.status_code in (201, 409), boot.text
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    assert login.status_code == 200, login.text
    body = login.json()
    client.headers["Authorization"] = f"Bearer {body['access_token']}"
    return body["user"]


@pytest.fixture
async def async_client(test_settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    """Provide an authenticated HTTPX AsyncClient wired to a lifespan-managed FastAPI app."""
    app = create_app(test_settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            await authenticate_async_client(client)
            yield client
