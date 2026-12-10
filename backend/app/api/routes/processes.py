"""External process discovery, metadata inspection, and stack sampling endpoints."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_container
from app.core.container import AppContainer
from app.models.schemas import (
    ProcessMetadata,
    ProcessSummary,
    StackSampleBatch,
    StackSampleRequest,
)

router = APIRouter(prefix="/processes", tags=["processes"])


@router.get("", response_model=list[ProcessSummary], summary="Discover running Python processes")
async def list_processes(
    limit: int = Query(default=100, ge=1, le=500),
    include_inaccessible: bool = Query(default=True),
    container: AppContainer = Depends(get_container),
) -> list[ProcessSummary]:
    return await asyncio.to_thread(
        container.external_pid_profiler.list_python_processes,
        limit=limit,
        include_inaccessible=include_inaccessible,
    )


@router.get("/{pid}", response_model=ProcessMetadata, summary="Get detailed metadata for a PID")
async def get_process_metadata(
    pid: int,
    container: AppContainer = Depends(get_container),
) -> ProcessMetadata:
    return await asyncio.to_thread(
        container.external_pid_profiler.get_process_metadata,
        pid,
    )


@router.post(
    "/{pid}/stack-samples",
    response_model=StackSampleBatch,
    summary="Collect stack samples for a validated PID using supported mechanisms",
)
async def collect_process_stack_samples(
    pid: int,
    request: StackSampleRequest | None = None,
    container: AppContainer = Depends(get_container),
) -> StackSampleBatch:
    params = request or StackSampleRequest()
    return await container.external_pid_profiler.collect_stack_samples(
        pid,
        sample_count=params.sample_count,
        interval_ms=params.interval_ms,
        max_frames=params.max_frames,
    )
