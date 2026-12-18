"""Profiling sessions, timestamped metrics, and snapshot endpoints."""

from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.dependencies import (
    enforce_rate_limit,
    get_container,
    get_current_user,
    require_mutation_role,
    resolve_owner_scope,
)
from app.core.container import AppContainer
from app.models.schemas import (
    MetricRecord,
    SessionCreateRequest,
    SessionDetailResponse,
    SessionResponse,
    SnapshotCreateRequest,
    SnapshotResponse,
    UserResponse,
    sanitize_resource_id,
)
from app.profiler.differential import summarize_session_from_storage
from app.profiler.report_html import (
    render_diagnostic_snapshot_html_report,
    render_session_html_report,
)

router = APIRouter(tags=["sessions"])


@router.post(
    "/sessions",
    response_model=SessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Start a new profiling session",
)
async def create_session(
    raw_request: Request,
    request: SessionCreateRequest,
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> SessionResponse:
    require_mutation_role(caller, allowed_roles=("operator", "admin"), operation="session creation")
    enforce_rate_limit(
        container,
        raw_request,
        bucket="session_create",
        max_requests=container.settings.rate_limit_session_max,
        window_sec=container.settings.rate_limit_session_window_sec,
        actor=caller,
    )
    create_owner, _ = resolve_owner_scope(caller, resource_label="sessions")
    return await container.session_manager.start_session(
        request, owner_id=create_owner, caller=caller
    )


@router.get("/sessions", response_model=list[SessionResponse], summary="List profiling sessions")
async def list_sessions(
    limit: int = Query(default=50, ge=1, le=200),
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> list[SessionResponse]:
    _, filter_owner = resolve_owner_scope(caller, include_all=include_all, resource_label="sessions")
    return await asyncio.to_thread(
        container.repository.list_sessions,
        limit=limit,
        owner_id=filter_owner,
    )


@router.get(
    "/sessions/{session_id}",
    response_model=SessionDetailResponse,
    summary="Retrieve profiling session details, recent metrics, and snapshots",
)
async def get_session_detail(
    session_id: str,
    metrics_limit: int = Query(default=100, ge=1, le=500),
    snapshots_limit: int = Query(default=25, ge=1, le=100),
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> SessionDetailResponse:
    _, filter_owner = resolve_owner_scope(caller, include_all=include_all, resource_label="sessions")
    return await asyncio.to_thread(
        _build_session_detail,
        container,
        session_id,
        metrics_limit=metrics_limit,
        snapshots_limit=snapshots_limit,
        owner_id=filter_owner,
    )


def _build_session_detail(
    container: AppContainer,
    session_id: str,
    *,
    metrics_limit: int = 100,
    snapshots_limit: int = 25,
    owner_id: str | None = None,
) -> SessionDetailResponse:
    session = container.repository.get_session(session_id, owner_id=owner_id)
    summary_metrics = container.repository.list_metrics(session_id, limit=1000, owner_id=owner_id)
    summary_snapshots = container.repository.list_snapshots(
        session_id=session_id, limit=200, owner_id=owner_id
    )
    summary = summarize_session_from_storage(session, summary_metrics, summary_snapshots)
    return SessionDetailResponse(
        session=session,
        summary=summary,
        recent_metrics=summary_metrics[:metrics_limit],
        snapshots=summary_snapshots[:snapshots_limit],
    )


@router.get(
    "/sessions/{session_id}/export",
    summary="Export profiling session summary, metrics, and snapshots as JSON or standalone HTML",
)
async def export_session_report(
    raw_request: Request,
    session_id: str,
    format: Literal["json", "html"] = Query(default="json"),
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> Response:
    enforce_rate_limit(
        container,
        raw_request,
        bucket="export_report",
        max_requests=container.settings.rate_limit_export_max,
        window_sec=container.settings.rate_limit_export_window_sec,
        actor=caller,
    )
    safe_id = sanitize_resource_id(session_id)
    _, filter_owner = resolve_owner_scope(caller, include_all=include_all, resource_label="sessions")
    detail = await asyncio.to_thread(
        _build_session_detail,
        container,
        safe_id,
        metrics_limit=500,
        snapshots_limit=100,
        owner_id=filter_owner,
    )
    if format == "html":
        html_body = render_session_html_report(detail)
        return Response(
            content=html_body,
            media_type="text/html; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="tachyonpulse-session-{safe_id}.html"',
            },
        )
    return Response(
        content=detail.model_dump_json(indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="tachyonpulse-session-{safe_id}.json"',
        },
    )


@router.post(
    "/sessions/{session_id}/stop",
    response_model=SessionResponse,
    summary="Stop an active profiling session",
)
async def stop_session(
    session_id: str,
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> SessionResponse:
    require_mutation_role(caller, allowed_roles=("operator", "admin"), operation="session stop")
    _, filter_owner = resolve_owner_scope(caller, include_all=include_all, resource_label="sessions")
    return await container.session_manager.stop_session(session_id, owner_id=filter_owner)


@router.get(
    "/sessions/{session_id}/metrics",
    response_model=list[MetricRecord],
    summary="Query persisted telemetry metrics for a session",
)
async def list_session_metrics(
    session_id: str,
    metric_type: Literal["resource", "async", "thread"] | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> list[MetricRecord]:
    _, filter_owner = resolve_owner_scope(caller, include_all=include_all, resource_label="sessions")
    return await asyncio.to_thread(
        container.repository.list_metrics,
        session_id,
        metric_type=metric_type,
        limit=limit,
        owner_id=filter_owner,
    )


@router.post(
    "/snapshots",
    response_model=SnapshotResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Capture and persist a manual profiling snapshot",
)
async def create_snapshot(
    raw_request: Request,
    request: SnapshotCreateRequest | None = None,
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> SnapshotResponse:
    require_mutation_role(caller, allowed_roles=("operator", "admin"), operation="snapshot creation")
    enforce_rate_limit(
        container,
        raw_request,
        bucket="profiling_exec",
        max_requests=container.settings.rate_limit_profiling_max,
        window_sec=container.settings.rate_limit_profiling_window_sec,
        actor=caller,
    )
    params = request or SnapshotCreateRequest()
    create_owner, filter_owner = resolve_owner_scope(caller, resource_label="snapshots")
    return await container.session_manager.capture_snapshot(
        params,
        owner_id=create_owner,
        enforce_session_owner=filter_owner,
        caller=caller,
    )


@router.get("/snapshots", response_model=list[SnapshotResponse], summary="List persisted snapshots")
async def list_snapshots(
    session_id: str | None = Query(default=None),
    snapshot_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> list[SnapshotResponse]:
    _, filter_owner = resolve_owner_scope(caller, include_all=include_all, resource_label="snapshots")
    return await asyncio.to_thread(
        container.repository.list_snapshots,
        session_id=session_id,
        snapshot_type=snapshot_type,
        limit=limit,
        owner_id=filter_owner,
    )


@router.get(
    "/snapshots/{snapshot_id}",
    response_model=SnapshotResponse,
    summary="Retrieve a specific snapshot by ID",
)
async def get_snapshot(
    snapshot_id: str,
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> SnapshotResponse:
    _, filter_owner = resolve_owner_scope(caller, include_all=include_all, resource_label="snapshots")
    return await asyncio.to_thread(
        container.repository.get_snapshot,
        snapshot_id,
        owner_id=filter_owner,
    )


@router.get(
    "/snapshots/{snapshot_id}/export",
    summary="Export diagnostic snapshot as downloadable JSON or standalone HTML",
)
async def export_snapshot(
    raw_request: Request,
    snapshot_id: str,
    format: Literal["json", "html"] = Query(default="json"),
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> Response:
    enforce_rate_limit(
        container,
        raw_request,
        bucket="export_report",
        max_requests=container.settings.rate_limit_export_max,
        window_sec=container.settings.rate_limit_export_window_sec,
        actor=caller,
    )
    safe_id = sanitize_resource_id(snapshot_id)
    _, filter_owner = resolve_owner_scope(caller, include_all=include_all, resource_label="snapshots")
    snapshot = await asyncio.to_thread(
        container.repository.get_snapshot,
        safe_id,
        owner_id=filter_owner,
    )
    if format == "html":
        html_body = render_diagnostic_snapshot_html_report(snapshot)
        return Response(
            content=html_body,
            media_type="text/html; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="tachyonpulse-snapshot-{safe_id[:12]}.html"'
            },
        )
    return Response(
        content=snapshot.model_dump_json(indent=2),
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="tachyonpulse-snapshot-{safe_id[:12]}.json"'
        },
    )
