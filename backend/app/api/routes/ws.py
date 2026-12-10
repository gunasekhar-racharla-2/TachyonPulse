"""WebSocket endpoint for real-time profiling telemetry."""

from __future__ import annotations

from fastapi import APIRouter, Query, WebSocket

from app.core.container import AppContainer

router = APIRouter(tags=["websocket"])


@router.websocket("/ws/metrics")
async def stream_live_metrics(
    websocket: WebSocket,
    pid: int | None = Query(default=None),
    interval_ms: int | None = Query(default=None),
) -> None:
    """Stream real-time system, process, async, thread, and flamegraph telemetry."""
    container: AppContainer = websocket.app.state.container
    await container.ws_manager.handle_client(
        websocket,
        pid=pid,
        interval_ms=interval_ms,
    )
