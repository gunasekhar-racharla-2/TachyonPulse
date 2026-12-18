"""WebSocket endpoint for authenticated real-time profiling telemetry."""

from __future__ import annotations

from fastapi import APIRouter, Query, WebSocket

from app.core.container import AppContainer

router = APIRouter(tags=["websocket"])


@router.websocket("/ws/metrics")
async def stream_live_metrics(
    websocket: WebSocket,
    ticket: str | None = Query(default=None),
    token: str | None = Query(default=None),
    api_key: str | None = Query(default=None),
    pid: int | None = Query(default=None),
    interval_ms: int | None = Query(default=None),
) -> None:
    """Stream real-time system, process, async, thread, and flamegraph telemetry."""
    container: AppContainer = websocket.app.state.container
    await container.ws_manager.handle_client(
        websocket,
        ticket=ticket,
        legacy_token=token,
        legacy_api_key=api_key,
        pid=pid,
        interval_ms=interval_ms,
    )
