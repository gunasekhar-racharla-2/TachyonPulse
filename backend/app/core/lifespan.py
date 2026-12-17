"""FastAPI application lifespan management."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI

from app.core.config import Settings
from app.core.container import build_container

logger = logging.getLogger(__name__)


@asynccontextmanager
async def app_lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize database and background profilers on startup, clean up on shutdown."""
    settings: Settings = app.state.settings
    container = build_container(settings)
    container.database.initialize()
    container.auth_service.ensure_bootstrap_admin()
    stale_stopped = container.repository.stop_stale_active_sessions()
    if stale_stopped:
        logger.warning(
            "Stopped %d stale active profiling session(s) left from a previous shutdown.",
            stale_stopped,
        )
    container.async_profiler.start()
    container.watchdog.restore_targets()
    container.watchdog.start()
    app.state.container = container

    logger.info(
        "TachyonPulse backend started.",
        extra={
            "environment": settings.environment,
            "db_path": settings.db_path,
            "wal_enabled": container.database.wal_enabled,
        },
    )

    try:
        yield
    finally:
        logger.info("Shutting down TachyonPulse backend.")
        await container.ws_manager.shutdown()
        await container.watchdog.stop()
        await container.session_manager.stop_all()
        await container.async_profiler.stop()
        container.database.close()
