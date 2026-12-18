"""Async, thread, system resource, and cProfile endpoints."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.api.dependencies import (
    enforce_rate_limit,
    get_container,
    get_current_user,
    require_mutation_role,
    resolve_owner_scope,
)
from app.core.container import AppContainer
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.models.schemas import (
    AsyncMetricsSnapshot,
    CProfileRunRequest,
    CProfileRunResponse,
    ResourceMetricsSnapshot,
    ThreadMetricsSnapshot,
    UserResponse,
    WorkloadSimulationRequest,
    WorkloadSimulationResponse,
)

router = APIRouter(prefix="/profiler", tags=["profilers"])


class AsyncConfigUpdate(BaseModel):
    lag_threshold_ms: float | None = Field(default=None, ge=1.0, le=10000.0)
    probe_interval_ms: int | None = Field(default=None, ge=20, le=5000)


@router.get("/async", response_model=AsyncMetricsSnapshot, summary="Get live asyncio profiler metrics")
async def get_async_metrics(
    include_completed: bool = Query(default=True),
    task_limit: int = Query(default=100, ge=1, le=500),
    _caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> AsyncMetricsSnapshot:
    return container.async_profiler.collect_snapshot(
        include_completed=include_completed,
        task_limit=task_limit,
    )


@router.post(
    "/async/config",
    response_model=AsyncMetricsSnapshot,
    summary="Update async profiler lag threshold or probe interval",
)
async def update_async_config(
    raw_request: Request,
    config: AsyncConfigUpdate,
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> AsyncMetricsSnapshot:
    require_mutation_role(caller, allowed_roles=("operator", "admin"), operation="async config update")
    enforce_rate_limit(
        container,
        raw_request,
        bucket="profiling_exec",
        max_requests=container.settings.rate_limit_profiling_max,
        window_sec=container.settings.rate_limit_profiling_window_sec,
        actor=caller,
    )
    if config.lag_threshold_ms is not None:
        container.async_profiler.lag_threshold_ms = config.lag_threshold_ms
    if config.probe_interval_ms is not None:
        container.async_profiler.probe_interval_ms = config.probe_interval_ms
    return container.async_profiler.collect_snapshot()


@router.post(
    "/async/simulate",
    response_model=WorkloadSimulationResponse,
    summary="Run controlled asyncio workload simulation (blocking & non-blocking tasks)",
)
async def simulate_async_workload(
    raw_request: Request,
    request: WorkloadSimulationRequest | None = None,
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> WorkloadSimulationResponse:
    if container.settings.environment == "production" and not container.settings.allow_workload_simulator:
        raise AuthorizationError(
            "Workload simulator is disabled in production.",
            details={"environment": container.settings.environment},
        )
    require_mutation_role(caller, allowed_roles=("admin",), operation="async workload simulation")
    if not container.settings.allow_workload_simulator:
        raise AuthorizationError(
            "Workload simulator is disabled by configuration.",
            details={"environment": container.settings.environment},
        )
    enforce_rate_limit(
        container,
        raw_request,
        bucket="profiling_exec",
        max_requests=container.settings.rate_limit_profiling_max,
        window_sec=container.settings.rate_limit_profiling_window_sec,
        actor=caller,
    )
    params = request or WorkloadSimulationRequest()
    return await container.workload_simulator.run(params)


@router.get("/threads", response_model=ThreadMetricsSnapshot, summary="Get active thread metrics and dumps")
async def get_thread_metrics(
    include_dumps: bool = Query(default=True),
    max_frames: int = Query(default=32, ge=1, le=128),
    _caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> ThreadMetricsSnapshot:
    return await asyncio.to_thread(
        container.thread_profiler.collect_snapshot,
        include_dumps=include_dumps,
        max_frames=max_frames,
    )


@router.get(
    "/resources",
    response_model=ResourceMetricsSnapshot,
    summary="Get CPU, memory, thread, and uptime metrics via psutil",
)
async def get_resource_metrics(
    pid: int | None = Query(default=None),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> ResourceMetricsSnapshot:
    if pid is not None:
        await asyncio.to_thread(
            container.external_pid_profiler.ensure_pid_authorized,
            pid,
            caller=caller,
            allow_external=container.settings.allow_external_pid_monitoring,
            allowed_pids=container.settings.allowed_pids,
        )
    return await asyncio.to_thread(container.resource_monitor.collect, pid)


@router.post(
    "/cprofile",
    response_model=CProfileRunResponse,
    summary="Run a bounded on-demand cProfile CPU capture",
)
async def run_cprofile_capture(
    raw_request: Request,
    request: CProfileRunRequest | None = None,
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> CProfileRunResponse:
    require_mutation_role(caller, allowed_roles=("operator", "admin"), operation="cProfile capture")
    enforce_rate_limit(
        container,
        raw_request,
        bucket="profiling_exec",
        max_requests=container.settings.rate_limit_profiling_max,
        window_sec=container.settings.rate_limit_profiling_window_sec,
        actor=caller,
    )
    params = request or CProfileRunRequest()
    create_owner, filter_owner = resolve_owner_scope(caller, resource_label="sessions")
    if params.session_id is not None:
        # Validate target session ownership before consuming CPU for cProfile.
        await asyncio.to_thread(
            container.repository.get_session,
            params.session_id,
            owner_id=filter_owner,
        )
    result = await container.cprofile_runner.capture(
        duration_sec=params.duration_sec,
        top_n=params.top_n,
    )
    if params.session_id is not None:
        snapshot = await asyncio.to_thread(
            container.repository.create_snapshot,
            session_id=params.session_id,
            label=f"cprofile-{params.duration_sec}s",
            snapshot_type="cprofile",
            pid=container.resource_monitor._current_process.pid,
            metadata={"duration_sec": result.duration_sec, "total_calls": result.total_calls},
            payload=result.model_dump(mode="json"),
            owner_id=create_owner,
            enforce_session_owner=filter_owner,
            max_payload_bytes=container.settings.max_snapshot_payload_bytes,
            max_snapshots_per_user=container.settings.max_snapshots_per_user,
        )
        result.snapshot_id = snapshot.id
    return result
