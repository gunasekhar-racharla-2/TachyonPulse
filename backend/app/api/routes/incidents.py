"""REST endpoints for hung process watch targets, incidents, and diagnostic snapshots."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.dependencies import (
    enforce_rate_limit,
    get_container,
    get_current_user,
    require_mutation_role,
    resolve_owner_scope,
)
from app.core.container import AppContainer
from app.models.schemas import (
    HealthCheckResult,
    IncidentDetailResponse,
    IncidentResponse,
    IncidentStatus,
    IncidentStatusUpdateRequest,
    UserResponse,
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
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> list[WatchTargetResponse]:
    _, filter_owner = resolve_owner_scope(
        caller, include_all=include_all, resource_label="watch_targets"
    )
    return container.watchdog.list_targets(owner_id=filter_owner)


@router.post(
    "/targets",
    response_model=WatchTargetResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new process/health-check watch target",
)
async def create_watch_target(
    raw_request: Request,
    request: WatchTargetCreateRequest,
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> WatchTargetResponse:
    require_mutation_role(caller, allowed_roles=("operator", "admin"), operation="watch target registration")
    enforce_rate_limit(
        container,
        raw_request,
        bucket="watchdog_manage",
        max_requests=container.settings.rate_limit_watchdog_max,
        window_sec=container.settings.rate_limit_watchdog_window_sec,
        actor=caller,
    )
    if request.pid is not None:
        await asyncio.to_thread(
            container.external_pid_profiler.ensure_pid_authorized,
            request.pid,
            caller=caller,
            allow_external=container.settings.allow_external_pid_monitoring,
            allowed_pids=container.settings.allowed_pids,
        )
    create_owner, _ = resolve_owner_scope(caller, resource_label="watch_targets")
    return await asyncio.to_thread(
        container.watchdog.register_target, request, owner_id=create_owner
    )


@router.delete(
    "/targets/{target_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a watch target",
)
async def delete_watch_target(
    raw_request: Request,
    target_id: str,
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> None:
    require_mutation_role(caller, allowed_roles=("operator", "admin"), operation="watch target deletion")
    enforce_rate_limit(
        container,
        raw_request,
        bucket="watchdog_manage",
        max_requests=container.settings.rate_limit_watchdog_max,
        window_sec=container.settings.rate_limit_watchdog_window_sec,
        actor=caller,
    )
    _, filter_owner = resolve_owner_scope(
        caller, include_all=include_all, resource_label="watch_targets"
    )
    await asyncio.to_thread(container.watchdog.remove_target, target_id, owner_id=filter_owner)


@router.post(
    "/targets/{target_id}/check",
    response_model=HealthCheckResult,
    summary="Execute an immediate bounded health check on a watch target",
)
async def run_target_health_check(
    raw_request: Request,
    target_id: str,
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> HealthCheckResult:
    require_mutation_role(caller, allowed_roles=("operator", "admin"), operation="watch target check")
    enforce_rate_limit(
        container,
        raw_request,
        bucket="watchdog_manage",
        max_requests=container.settings.rate_limit_watchdog_max,
        window_sec=container.settings.rate_limit_watchdog_window_sec,
        actor=caller,
    )
    _, filter_owner = resolve_owner_scope(
        caller, include_all=include_all, resource_label="watch_targets"
    )
    return await container.watchdog.check_target_now(target_id, owner_id=filter_owner)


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
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> list[IncidentResponse]:
    _, filter_owner = resolve_owner_scope(caller, include_all=include_all, resource_label="incidents")
    return await asyncio.to_thread(
        container.repository.list_incidents,
        status=status_filter,
        pid=pid,
        search=search,
        limit=limit,
        owner_id=filter_owner,
    )


@router.get(
    "/{incident_id}",
    response_model=IncidentDetailResponse,
    summary="Retrieve incident details and attached diagnostic snapshot",
)
async def get_incident_detail(
    incident_id: str,
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> IncidentDetailResponse:
    _, filter_owner = resolve_owner_scope(caller, include_all=include_all, resource_label="incidents")
    incident = await asyncio.to_thread(
        container.repository.get_incident,
        incident_id,
        owner_id=filter_owner,
    )
    snapshot = None
    if incident.snapshot_id is not None:
        snapshot = await asyncio.to_thread(
            container.repository.get_snapshot,
            incident.snapshot_id,
            owner_id=filter_owner,
        )
    return IncidentDetailResponse(incident=incident, snapshot=snapshot)


@router.post(
    "/{incident_id}/status",
    response_model=IncidentResponse,
    summary="Update incident lifecycle state (detected, investigating, recovered)",
)
async def update_incident_status(
    raw_request: Request,
    incident_id: str,
    request: IncidentStatusUpdateRequest,
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> IncidentResponse:
    require_mutation_role(caller, allowed_roles=("operator", "admin"), operation="incident update")
    enforce_rate_limit(
        container,
        raw_request,
        bucket="watchdog_manage",
        max_requests=container.settings.rate_limit_watchdog_max,
        window_sec=container.settings.rate_limit_watchdog_window_sec,
        actor=caller,
    )
    _, filter_owner = resolve_owner_scope(caller, include_all=include_all, resource_label="incidents")
    return await asyncio.to_thread(
        container.repository.update_incident_status,
        incident_id,
        status=request.status,
        note=request.note,
        owner_id=filter_owner,
    )
