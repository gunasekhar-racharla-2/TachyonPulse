"""REST endpoints for hung process watch targets, incidents, and diagnostic snapshots."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import get_container
from app.core.container import AppContainer
from app.models.schemas import (
    HealthCheckResult,
    IncidentDetailResponse,
    IncidentResponse,
    IncidentStatus,
    IncidentStatusUpdateRequest,
    WatchTargetCreateRequest,
    WatchTargetResponse,
)

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.get(
    "/targets",
    response_model=list[WatchTargetResponse],
    summary="List registered hung-process watch targets",
)
async def list_watch_targets(
    container: AppContainer = Depends(get_container),
) -> list[WatchTargetResponse]:
    return container.watchdog.list_targets()


@router.post(
    "/targets",
    response_model=WatchTargetResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new process/health-check watch target",
)
async def create_watch_target(
    request: WatchTargetCreateRequest,
    container: AppContainer = Depends(get_container),
) -> WatchTargetResponse:
    return await asyncio.to_thread(container.watchdog.register_target, request)


@router.delete(
    "/targets/{target_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a watch target",
)
async def delete_watch_target(
    target_id: str,
    container: AppContainer = Depends(get_container),
) -> None:
    await asyncio.to_thread(container.watchdog.remove_target, target_id)


@router.post(
    "/targets/{target_id}/check",
    response_model=HealthCheckResult,
    summary="Execute an immediate bounded health check on a watch target",
)
async def run_target_health_check(
    target_id: str,
    container: AppContainer = Depends(get_container),
) -> HealthCheckResult:
    return await container.watchdog.check_target_now(target_id)


@router.get(
    "",
    response_model=list[IncidentResponse],
    summary="List detected and recovered hung-process incidents",
)
async def list_incidents(
    status_filter: IncidentStatus | None = Query(default=None, alias="status"),
    pid: int | None = Query(default=None, ge=1),
    search: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
    container: AppContainer = Depends(get_container),
) -> list[IncidentResponse]:
    return await asyncio.to_thread(
        container.repository.list_incidents,
        status=status_filter,
        pid=pid,
        search=search,
        limit=limit,
    )


@router.get(
    "/{incident_id}",
    response_model=IncidentDetailResponse,
    summary="Retrieve incident details and attached diagnostic snapshot",
)
async def get_incident_detail(
    incident_id: str,
    container: AppContainer = Depends(get_container),
) -> IncidentDetailResponse:
    incident = await asyncio.to_thread(container.repository.get_incident, incident_id)
    snapshot = None
    if incident.snapshot_id is not None:
        snapshot = await asyncio.to_thread(
            container.repository.get_snapshot,
            incident.snapshot_id,
        )
    return IncidentDetailResponse(incident=incident, snapshot=snapshot)


@router.post(
    "/{incident_id}/status",
    response_model=IncidentResponse,
    summary="Update incident lifecycle state (detected, investigating, recovered)",
)
async def update_incident_status(
    incident_id: str,
    request: IncidentStatusUpdateRequest,
    container: AppContainer = Depends(get_container),
) -> IncidentResponse:
    return await asyncio.to_thread(
        container.repository.update_incident_status,
        incident_id,
        status=request.status,
        note=request.note,
    )
