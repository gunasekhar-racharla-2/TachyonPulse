"""External process discovery, metadata inspection, and stack sampling endpoints."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query, Request

from app.api.dependencies import (
    enforce_rate_limit,
    get_container,
    get_current_user,
    require_mutation_role,
)
from app.core.container import AppContainer
from app.models.schemas import (
    ProcessMetadata,
    ProcessSummary,
    StackSampleBatch,
    StackSampleRequest,
    UserResponse,
)

router = APIRouter(prefix="/processes", tags=["processes"])


@router.get("", response_model=list[ProcessSummary], summary="Discover running Python processes")
async def list_processes(
    limit: int = Query(default=100, ge=1, le=500),
    include_inaccessible: bool = Query(default=True),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> list[ProcessSummary]:
    return await asyncio.to_thread(
        container.external_pid_profiler.list_python_processes,
        limit=limit,
        include_inaccessible=include_inaccessible,
        caller=caller,
        allow_external=container.settings.allow_external_pid_monitoring,
        allowed_pids=container.settings.allowed_pids,
        redact_sensitive=container.settings.redact_sensitive_process_data,
    )


@router.get("/{pid}", response_model=ProcessMetadata, summary="Get detailed metadata for a PID")
async def get_process_metadata(
    pid: int,
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> ProcessMetadata:
    await asyncio.to_thread(
        container.external_pid_profiler.ensure_pid_authorized,
        pid,
        caller=caller,
        allow_external=container.settings.allow_external_pid_monitoring,
        allowed_pids=container.settings.allowed_pids,
    )
    meta = await asyncio.to_thread(container.external_pid_profiler.get_process_metadata, pid)
    return container.external_pid_profiler.redact_metadata(
        meta,
        caller=caller,
        redact_sensitive=container.settings.redact_sensitive_process_data,
    )


@router.post(
    "/{pid}/stack-samples",
    response_model=StackSampleBatch,
    summary="Collect stack samples for a validated PID using supported mechanisms",
)
async def collect_process_stack_samples(
    raw_request: Request,
    pid: int,
    request: StackSampleRequest | None = None,
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> StackSampleBatch:
    require_mutation_role(caller, allowed_roles=("operator", "admin"), operation="stack sampling")
    enforce_rate_limit(
        container,
        raw_request,
        bucket="profiling_exec",
        max_requests=container.settings.rate_limit_profiling_max,
        window_sec=container.settings.rate_limit_profiling_window_sec,
        actor=caller,
    )
    await asyncio.to_thread(
        container.external_pid_profiler.ensure_pid_authorized,
        pid,
        caller=caller,
        allow_external=container.settings.allow_external_pid_monitoring,
        allowed_pids=container.settings.allowed_pids,
    )
    params = request or StackSampleRequest()
    return await container.external_pid_profiler.collect_stack_samples(
        pid,
        sample_count=params.sample_count,
        interval_ms=params.interval_ms,
        max_frames=params.max_frames,
    )
