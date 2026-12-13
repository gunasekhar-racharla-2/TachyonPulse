"""Profiling sessions, timestamped metrics, and snapshot endpoints."""

from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.dependencies import get_container
from app.core.container import AppContainer
from app.models.schemas import (
    MetricRecord,
    SessionCreateRequest,
    SessionDetailResponse,
    SessionResponse,
    SnapshotCreateRequest,
    SnapshotResponse,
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
    request: SessionCreateRequest,
    container: AppContainer = Depends(get_container),
) -> SessionResponse:
    return await container.session_manager.start_session(request)


@router.get("/sessions", response_model=list[SessionResponse], summary="List profiling sessions")
async def list_sessions(
    limit: int = Query(default=50, ge=1, le=200),
    container: AppContainer = Depends(get_container),
) -> list[SessionResponse]:
    return await asyncio.to_thread(container.repository.list_sessions, limit=limit)


@router.get(
    "/sessions/{session_id}",
    response_model=SessionDetailResponse,
    summary="Retrieve profiling session details, recent metrics, and snapshots",
)
async def get_session_detail(
    session_id: str,
    metrics_limit: int = Query(default=100, ge=1, le=500),
    snapshots_limit: int = Query(default=25, ge=1, le=100),
    container: AppContainer = Depends(get_container),
) -> SessionDetailResponse:
    return await asyncio.to_thread(
        _build_session_detail,
        container,
        session_id,
        metrics_limit=metrics_limit,
        snapshots_limit=snapshots_limit,
    )


def _build_session_detail(
    container: AppContainer,
    session_id: str,
    *,
    metrics_limit: int = 100,
    snapshots_limit: int = 25,
) -> SessionDetailResponse:
    session = container.repository.get_session(session_id)
    summary_metrics = container.repository.list_metrics(session_id, limit=1000)
    summary_snapshots = container.repository.list_snapshots(session_id=session_id, limit=200)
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
    session_id: str,
    format: Literal["json", "html"] = Query(default="json"),
    container: AppContainer = Depends(get_container),
) -> Response:
    detail = await asyncio.to_thread(
        _build_session_detail,
        container,
        session_id,
        metrics_limit=500,
        snapshots_limit=100,
    )
    if format == "html":
        html_body = render_session_html_report(detail)
        return Response(
            content=html_body,
            media_type="text/html; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="tachyonpulse-session-{session_id}.html"',
            },
        )
    return Response(
        content=detail.model_dump_json(indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="tachyonpulse-session-{session_id}.json"',
        },
    )


@router.post(
    "/sessions/{session_id}/stop",
    response_model=SessionResponse,
    summary="Stop an active profiling session",
)
async def stop_session(
    session_id: str,
    container: AppContainer = Depends(get_container),
) -> SessionResponse:
    return await container.session_manager.stop_session(session_id)


@router.get(
    "/sessions/{session_id}/metrics",
    response_model=list[MetricRecord],
    summary="Query persisted telemetry metrics for a session",
)
async def list_session_metrics(
    session_id: str,
    metric_type: Literal["resource", "async", "thread"] | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    container: AppContainer = Depends(get_container),
) -> list[MetricRecord]:
    return await asyncio.to_thread(
        container.repository.list_metrics,
        session_id,
        metric_type=metric_type,
        limit=limit,
    )


@router.post(
    "/snapshots",
    response_model=SnapshotResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Capture and persist a manual profiling snapshot",
)
async def create_snapshot(
    request: SnapshotCreateRequest | None = None,
    container: AppContainer = Depends(get_container),
) -> SnapshotResponse:
    params = request or SnapshotCreateRequest()
    return await container.session_manager.capture_snapshot(params)


@router.get("/snapshots", response_model=list[SnapshotResponse], summary="List persisted snapshots")
async def list_snapshots(
    session_id: str | None = Query(default=None),
    snapshot_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    container: AppContainer = Depends(get_container),
) -> list[SnapshotResponse]:
    return await asyncio.to_thread(
        container.repository.list_snapshots,
        session_id=session_id,
        snapshot_type=snapshot_type,
        limit=limit,
    )


@router.get(
    "/snapshots/{snapshot_id}",
    response_model=SnapshotResponse,
    summary="Retrieve a specific snapshot by ID",
)
async def get_snapshot(
    snapshot_id: str,
    container: AppContainer = Depends(get_container),
) -> SnapshotResponse:
    return await asyncio.to_thread(container.repository.get_snapshot, snapshot_id)


@router.get(
    "/snapshots/{snapshot_id}/export",
    summary="Export diagnostic snapshot as downloadable JSON or standalone HTML",
)
async def export_snapshot(
    snapshot_id: str,
    format: Literal["json", "html"] = Query(default="json"),
    container: AppContainer = Depends(get_container),
) -> Response:
    snapshot = await asyncio.to_thread(container.repository.get_snapshot, snapshot_id)
    if format == "html":
        html_body = render_diagnostic_snapshot_html_report(snapshot)
        return Response(
            content=html_body,
            media_type="text/html; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="tachyonpulse-snapshot-{snapshot_id[:12]}.html"'
            },
        )
    return Response(
        content=snapshot.model_dump_json(indent=2),
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="tachyonpulse-snapshot-{snapshot_id[:12]}.json"'
        },
    )
