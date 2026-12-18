"""Health and runtime capability endpoints."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from app.api.dependencies import get_container, get_current_user
from app.core.capabilities import detect_capabilities
from app.core.container import AppContainer
from app.models.schemas import CapabilitiesResponse, HealthResponse, UserResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Service health check")
async def get_health(container: AppContainer = Depends(get_container)) -> HealthResponse:
    db_ok = await asyncio.to_thread(container.database.ping)
    async_ok = container.async_profiler.is_running
    overall_status = "ok" if (db_ok and async_ok) else "degraded"
    return HealthResponse(
        status=overall_status,
        service=container.settings.app_name,
        version=container.settings.app_version,
        environment=container.settings.environment,
        uptime_seconds=round(max(0.0, time.monotonic() - container.started_monotonic), 3),
        database_connected=db_ok,
        database_wal_enabled=container.database.wal_enabled,
        async_profiler_running=async_ok,
        timestamp=datetime.now(timezone.utc),
    )


@router.get(
    "/capabilities",
    response_model=CapabilitiesResponse,
    summary="Inspect Python, OS, and stack sampling capabilities",
)
async def get_capabilities(
    _caller: UserResponse = Depends(get_current_user),
) -> CapabilitiesResponse:
    return CapabilitiesResponse(**detect_capabilities().to_dict())
