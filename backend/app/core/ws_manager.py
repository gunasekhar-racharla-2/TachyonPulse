"""WebSocket live telemetry stream manager for TachyonPulse."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.core.config import Settings
from app.core.exceptions import (
    InvalidPidError,
    ProcessAccessDeniedError,
    ProcessNotFoundError,
    TachyonError,
)
from app.models.schemas import (
    ProfilerStatusSummary,
    WsControlMessage,
    WsErrorMessage,
    WsTelemetryMessage,
)
from app.profiler.async_profiler import AsyncProfiler
from app.profiler.external_pid import ExternalPidProfiler
from app.profiler.flamegraph import build_flamegraph_from_thread_dumps
from app.profiler.resource_monitor import ResourceMonitor
from app.profiler.thread_profiler import ThreadProfiler
from app.storage.database import SQLiteDatabase
from app.storage.repository import ProfilerRepository

logger = logging.getLogger(__name__)


class LiveStreamManager:
    """Manages multiple concurrent WebSocket telemetry streams safely."""

    def __init__(
        self,
        *,
        settings: Settings,
        started_monotonic: float,
        database: SQLiteDatabase,
        repository: ProfilerRepository,
        resource_monitor: ResourceMonitor,
        external_pid_profiler: ExternalPidProfiler,
        async_profiler: AsyncProfiler,
        thread_profiler: ThreadProfiler,
    ) -> None:
        self._settings = settings
        self._started_monotonic = started_monotonic
        self._database = database
        self._repository = repository
        self._resource_monitor = resource_monitor
        self._external_pid_profiler = external_pid_profiler
        self._async_profiler = async_profiler
        self._thread_profiler = thread_profiler

        self._current_pid = os.getpid()
        self._lock = asyncio.Lock()
        self._connections: set[WebSocket] = set()
        self._shutdown_event = asyncio.Event()
        self._cache_lock = asyncio.Lock()
        self._telemetry_cache: dict[int, tuple[float, tuple[int, int, int], str]] = {}

    @property
    def active_connections_count(self) -> int:
        return len(self._connections)

    async def shutdown(self) -> None:
        """Signal all active WebSocket streams to stop and close sockets cleanly."""
        self._shutdown_event.set()
        async with self._lock:
            sockets = list(self._connections)
        for ws in sockets:
            with contextlib.suppress(Exception):
                notice = WsErrorMessage(
                    type="shutdown",
                    timestamp=datetime.now(timezone.utc),
                    code="server_shutdown",
                    message="TachyonPulse backend is shutting down.",
                )
                await ws.send_json(notice.model_dump(mode="json"))
                await ws.close(code=1001)

    def _validate_interval(self, interval_ms: int) -> int:
        return max(
            self._settings.ws_min_interval_ms,
            min(interval_ms, self._settings.ws_max_interval_ms),
        )

    def _is_origin_allowed(self, origin: str | None) -> bool:
        """Allow non-browser clients (missing Origin) or configured CORS origins."""
        if not origin:
            return True
        normalized = origin.strip().rstrip("/").lower()
        allowed = {o.strip().rstrip("/").lower() for o in self._settings.cors_origins}
        return "*" in allowed or normalized in allowed

    async def _send_error(
        self,
        websocket: WebSocket,
        *,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        payload = WsErrorMessage(
            type="error",
            timestamp=datetime.now(timezone.utc),
            code=code,
            message=message,
            details=details or {},
        )
        await websocket.send_json(payload.model_dump(mode="json"))

    async def _build_telemetry(self, target_pid: int, interval_ms: int) -> WsTelemetryMessage:
        now = datetime.now(timezone.utc)
        proc_meta = await asyncio.to_thread(
            self._external_pid_profiler.get_process_metadata,
            target_pid,
        )
        resources = await asyncio.to_thread(
            self._resource_monitor.collect,
            target_pid,
        )
        db_ok = await asyncio.to_thread(self._database.ping)
        recent_incidents = await asyncio.to_thread(self._repository.list_incidents, limit=20)
        active_incidents = [
            inc
            for inc in recent_incidents
            if inc.status in ("detected", "investigating")
        ] + [
            inc
            for inc in recent_incidents
            if inc.status == "recovered"
        ][:5]

        is_self = target_pid == self._current_pid
        async_metrics = None
        thread_metrics = None
        flamegraph = None
        unavailable: dict[str, str] = {}

        if is_self:
            async_metrics = self._async_profiler.collect_snapshot(
                include_completed=True,
                task_limit=50,
            )
            thread_metrics = await asyncio.to_thread(
                self._thread_profiler.collect_snapshot,
                include_dumps=True,
                max_frames=self._settings.max_captured_stack_frames,
            )
            flamegraph = build_flamegraph_from_thread_dumps(thread_metrics.thread_dumps)
        else:
            unavailable["async_metrics"] = (
                "Event-loop task and lag inspection is only available for the local FastAPI process."
            )
            unavailable["thread_metrics"] = (
                "Python thread stack dumps via sys._current_frames() are only available in-process."
            )
            unavailable["flamegraph"] = (
                proc_meta.stack_sampling_reason
                or "External stack sampling is unavailable for this target PID."
            )

        status_summary = ProfilerStatusSummary(
            async_profiler_running=self._async_profiler.is_running,
            database_connected=db_ok,
            database_wal_enabled=self._database.wal_enabled,
            uptime_seconds=round(max(0.0, time.monotonic() - self._started_monotonic), 3),
            active_ws_clients=self.active_connections_count,
            stream_interval_ms=interval_ms,
        )

        return WsTelemetryMessage(
            timestamp=now,
            target_pid=target_pid,
            is_current_process=is_self,
            profiler_status=status_summary,
            process_metadata=proc_meta,
            resources=resources,
            async_metrics=async_metrics,
            thread_metrics=thread_metrics,
            flamegraph=flamegraph,
            unavailable_reasons=unavailable,
            active_incidents=active_incidents,
        )

    async def _get_serialized_telemetry(self, target_pid: int, interval_ms: int) -> str:
        """Coalesce telemetry collection and JSON serialization across concurrent clients."""
        ttl_sec = min(0.4, max(0.15, interval_ms / 4000.0))
        active_clients = self.active_connections_count
        cache_key = (target_pid, interval_ms, active_clients)
        now_mono = time.monotonic()
        cached = self._telemetry_cache.get(target_pid)
        if cached is not None:
            ts_mono, cached_key, cached_json = cached
            if (now_mono - ts_mono) <= ttl_sec and cached_key == cache_key:
                return cached_json

        async with self._cache_lock:
            now_mono = time.monotonic()
            active_clients = self.active_connections_count
            cache_key = (target_pid, interval_ms, active_clients)
            cached = self._telemetry_cache.get(target_pid)
            if cached is not None:
                ts_mono, cached_key, cached_json = cached
                if (now_mono - ts_mono) <= ttl_sec and cached_key == cache_key:
                    return cached_json

            telemetry = await self._build_telemetry(target_pid, interval_ms)
            serialized = telemetry.model_dump_json()
            self._telemetry_cache[target_pid] = (time.monotonic(), cache_key, serialized)
            if len(self._telemetry_cache) > 32:
                oldest_pid = min(
                    self._telemetry_cache.keys(),
                    key=lambda k: self._telemetry_cache[k][0],
                )
                self._telemetry_cache.pop(oldest_pid, None)
            return serialized

    async def handle_client(
        self,
        websocket: WebSocket,
        *,
        pid: int | None = None,
        interval_ms: int | None = None,
    ) -> None:
        """Accept, validate, stream telemetry, and handle controls/disconnects for one client."""
        origin = websocket.headers.get("origin")
        if not self._is_origin_allowed(origin):
            logger.warning("Rejected WebSocket connection from untrusted origin: %s", origin)
            await websocket.close(code=1008)
            return

        if self._shutdown_event.is_set():
            await websocket.close(code=1001)
            return

        async with self._lock:
            if len(self._connections) >= self._settings.ws_max_connections:
                await websocket.accept()
                await self._send_error(
                    websocket,
                    code="too_many_connections",
                    message="Maximum concurrent WebSocket clients reached.",
                    details={"max_connections": self._settings.ws_max_connections},
                )
                await websocket.close(code=1013)
                return
            await websocket.accept()
            self._connections.add(websocket)

        effective_interval = self._validate_interval(
            interval_ms if interval_ms is not None else self._settings.ws_default_interval_ms
        )
        state: dict[str, Any] = {
            "target_pid": pid if pid is not None else self._current_pid,
            "interval_ms": effective_interval,
            "paused_for_dead_pid": False,
        }
        wake_event = asyncio.Event()

        try:
            # Validate initial target PID cleanly.
            try:
                await asyncio.to_thread(
                    self._external_pid_profiler.validate_pid,
                    state["target_pid"],
                )
            except TachyonError as exc:
                await self._send_error(
                    websocket,
                    code=exc.error_code,
                    message=exc.message,
                    details=exc.details,
                )
                await websocket.close(code=1008)
                return

            sender_task = asyncio.create_task(
                self._sender_loop(websocket, state, wake_event),
                name="tachyon-ws-sender",
            )
            receiver_task = asyncio.create_task(
                self._receiver_loop(websocket, state, wake_event),
                name="tachyon-ws-receiver",
            )

            done, pending = await asyncio.wait(
                {sender_task, receiver_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            for task in done:
                with contextlib.suppress(
                    asyncio.CancelledError,
                    WebSocketDisconnect,
                    RuntimeError,
                ):
                    await task
        except (WebSocketDisconnect, asyncio.CancelledError):
            pass
        finally:
            async with self._lock:
                self._connections.discard(websocket)

    async def _sender_loop(
        self,
        websocket: WebSocket,
        state: dict[str, Any],
        wake_event: asyncio.Event,
    ) -> None:
        while not self._shutdown_event.is_set():
            wake_event.clear()
            if not state["paused_for_dead_pid"]:
                target_pid = int(state["target_pid"])
                interval_ms = int(state["interval_ms"])
                try:
                    serialized_json = await self._get_serialized_telemetry(target_pid, interval_ms)
                    await websocket.send_text(serialized_json)
                except (ProcessNotFoundError, ProcessAccessDeniedError, InvalidPidError) as exc:
                    state["paused_for_dead_pid"] = True
                    await self._send_error(
                        websocket,
                        code=exc.error_code,
                        message=exc.message,
                        details={**exc.details, "stream_paused": True},
                    )
                except (WebSocketDisconnect, RuntimeError):
                    break

            timeout_sec = int(state["interval_ms"]) / 1000.0
            shutdown_waiter = asyncio.create_task(self._shutdown_event.wait())
            wake_waiter = asyncio.create_task(wake_event.wait())
            try:
                await asyncio.wait(
                    {shutdown_waiter, wake_waiter},
                    timeout=timeout_sec,
                    return_when=asyncio.FIRST_COMPLETED,
                )
            finally:
                for waiter in (shutdown_waiter, wake_waiter):
                    waiter.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await waiter

    async def _receiver_loop(
        self,
        websocket: WebSocket,
        state: dict[str, Any],
        wake_event: asyncio.Event,
    ) -> None:
        while not self._shutdown_event.is_set():
            try:
                raw_text = await websocket.receive_text()
            except (WebSocketDisconnect, RuntimeError):
                break

            if len(raw_text) > 8192:
                await self._send_error(
                    websocket,
                    code="message_too_large",
                    message="WebSocket control message exceeds 8192 character limit.",
                    details={"max_length": 8192, "received_length": len(raw_text)},
                )
                continue

            try:
                raw_obj = json.loads(raw_text)
                msg = WsControlMessage.model_validate(raw_obj)
            except (json.JSONDecodeError, ValidationError) as exc:
                await self._send_error(
                    websocket,
                    code="invalid_ws_message",
                    message="Malformed WebSocket control message.",
                    details={"error": str(exc)},
                )
                continue

            if msg.action == "ping":
                await websocket.send_json(
                    {
                        "type": "pong",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    }
                )
            elif msg.action == "set_interval" and msg.interval_ms is not None:
                state["interval_ms"] = self._validate_interval(msg.interval_ms)
                wake_event.set()
            elif msg.action == "set_pid":
                new_pid = msg.pid if msg.pid is not None else self._current_pid
                try:
                    await asyncio.to_thread(
                        self._external_pid_profiler.validate_pid,
                        new_pid,
                    )
                except TachyonError as exc:
                    await self._send_error(
                        websocket,
                        code=exc.error_code,
                        message=exc.message,
                        details=exc.details,
                    )
                    continue
                state["target_pid"] = new_pid
                state["paused_for_dead_pid"] = False
                wake_event.set()
