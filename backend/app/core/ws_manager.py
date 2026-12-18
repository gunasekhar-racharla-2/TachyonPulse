"""WebSocket live telemetry stream manager with single-use ticket auth and tenant scoping."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.auth.service import AuthService
from app.core.audit import emit_security_audit
from app.core.config import Settings
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    InvalidPidError,
    ProcessAccessDeniedError,
    ProcessNotFoundError,
    RateLimitExceededError,
    TachyonError,
)
from app.core.rate_limit import RateLimiter
from app.models.schemas import (
    ProfilerStatusSummary,
    UserResponse,
    WsControlMessage,
    WsErrorMessage,
    WsTelemetryMessage,
)
from app.profiler.async_profiler import AsyncProfiler
from app.profiler.external_pid import ExternalPidProfiler
from app.profiler.flamegraph import build_flamegraph_from_thread_dumps
from app.profiler.resource_monitor import ResourceMonitor
from app.profiler.thread_profiler import ThreadProfiler
from app.storage.database import LEGACY_UNOWNED_OWNER_ID, SQLiteDatabase
from app.storage.repository import ProfilerRepository

logger = logging.getLogger(__name__)

_LOCAL_WS_BYPASS_USER = UserResponse(
    id=LEGACY_UNOWNED_OWNER_ID,
    username="local-dev-bypass",
    role="admin",
    is_active=True,
    created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
)


class LiveStreamManager:
    """Manages multiple concurrent authenticated WebSocket telemetry streams safely."""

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
        auth_service: AuthService | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self._settings = settings
        self._started_monotonic = started_monotonic
        self._database = database
        self._repository = repository
        self._resource_monitor = resource_monitor
        self._external_pid_profiler = external_pid_profiler
        self._async_profiler = async_profiler
        self._thread_profiler = thread_profiler
        self._auth_service = auth_service or AuthService(settings=settings, repository=repository)
        self._rate_limiter = rate_limiter or RateLimiter(database)

        self._current_pid = os.getpid()
        self._lock = asyncio.Lock()
        self._connections: set[WebSocket] = set()
        self._user_connections: dict[str, set[WebSocket]] = {}
        self._shutdown_event = asyncio.Event()
        self._cache_lock = asyncio.Lock()
        self._telemetry_cache: dict[
            tuple[int, str, str], tuple[float, tuple[int, int, int, str, str], str]
        ] = {}

    @property
    def active_connections_count(self) -> int:
        return len(self._connections)

    def active_user_connections_count(self, user_id: str) -> int:
        return len(self._user_connections.get(user_id, set()))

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

    async def _build_telemetry(
        self,
        target_pid: int,
        interval_ms: int,
        caller: UserResponse | None = None,
    ) -> WsTelemetryMessage:
        effective_caller = caller or _LOCAL_WS_BYPASS_USER
        now = datetime.now(timezone.utc)
        proc_meta = await asyncio.to_thread(
            self._external_pid_profiler.get_process_metadata,
            target_pid,
        )
        redacted_meta = self._external_pid_profiler.redact_metadata(
            proc_meta,
            caller=effective_caller,
            redact_sensitive=self._settings.redact_sensitive_process_data,
        )
        resources = await asyncio.to_thread(
            self._resource_monitor.collect,
            target_pid,
        )
        db_ok = await asyncio.to_thread(self._database.ping)

        # Strict tenant isolation: only include incidents owned by the authenticated principal.
        recent_incidents = await asyncio.to_thread(
            self._repository.list_incidents,
            limit=20,
            owner_id=effective_caller.id,
        )
        active_incidents = [
            inc for inc in recent_incidents if inc.status in ("detected", "investigating")
        ] + [inc for inc in recent_incidents if inc.status == "recovered"][:5]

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
                redacted_meta.stack_sampling_reason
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
            process_metadata=redacted_meta,
            resources=resources,
            async_metrics=async_metrics,
            thread_metrics=thread_metrics,
            flamegraph=flamegraph,
            unavailable_reasons=unavailable,
            active_incidents=active_incidents,
        )

    async def _get_serialized_telemetry(
        self,
        target_pid: int,
        interval_ms: int,
        caller: UserResponse | None = None,
    ) -> str:
        """Coalesce telemetry collection per `(pid, owner, role)` without cross-tenant leakage."""
        effective_caller = caller or _LOCAL_WS_BYPASS_USER
        ttl_sec = min(0.4, max(0.15, interval_ms / 4000.0))
        active_clients = self.active_connections_count
        slot = (target_pid, effective_caller.id, effective_caller.role)
        cache_key = (
            target_pid,
            interval_ms,
            active_clients,
            effective_caller.id,
            effective_caller.role,
        )
        now_mono = time.monotonic()
        cached = self._telemetry_cache.get(slot)
        if cached is not None:
            ts_mono, cached_key, cached_json = cached
            if (now_mono - ts_mono) <= ttl_sec and cached_key == cache_key:
                return cached_json

        async with self._cache_lock:
            now_mono = time.monotonic()
            active_clients = self.active_connections_count
            cache_key = (
                target_pid,
                interval_ms,
                active_clients,
                effective_caller.id,
                effective_caller.role,
            )
            cached = self._telemetry_cache.get(slot)
            if cached is not None:
                ts_mono, cached_key, cached_json = cached
                if (now_mono - ts_mono) <= ttl_sec and cached_key == cache_key:
                    return cached_json

            telemetry = await self._build_telemetry(target_pid, interval_ms, effective_caller)
            serialized = telemetry.model_dump_json()
            self._telemetry_cache[slot] = (time.monotonic(), cache_key, serialized)
            if len(self._telemetry_cache) > 64:
                oldest_slot = min(
                    self._telemetry_cache.keys(),
                    key=lambda k: self._telemetry_cache[k][0],
                )
                self._telemetry_cache.pop(oldest_slot, None)
            return serialized

    def _authenticate_handshake(
        self,
        *,
        ticket: str | None,
        legacy_token: str | None,
        legacy_api_key: str | None,
    ) -> UserResponse | None:
        if legacy_token is not None or legacy_api_key is not None:
            emit_security_audit(
                "ws_auth_failure",
                "Rejected WebSocket connection attempting to pass bearer token or API key in URL.",
                level=logging.WARNING,
                resource_type="websocket",
                outcome="denied",
                reason="credential_in_query_url_forbidden",
            )
            return None

        if ticket:
            try:
                return self._auth_service.consume_ws_ticket(ticket)
            except AuthenticationError:
                return None

        if (
            self._settings.auth_mode == "local_dev_bypass"
            and self._settings.environment != "production"
        ):
            return _LOCAL_WS_BYPASS_USER

        emit_security_audit(
            "ws_auth_failure",
            "Rejected unauthenticated WebSocket connection missing single-use ticket.",
            level=logging.WARNING,
            resource_type="websocket",
            outcome="denied",
            reason="missing_ws_ticket",
        )
        return None

    async def handle_client(
        self,
        websocket: WebSocket,
        *,
        ticket: str | None = None,
        legacy_token: str | None = None,
        legacy_api_key: str | None = None,
        pid: int | None = None,
        interval_ms: int | None = None,
    ) -> None:
        """Authenticate, accept, stream tenant-scoped telemetry, and authorize controls."""
        origin = websocket.headers.get("origin")
        if not self._is_origin_allowed(origin):
            emit_security_audit(
                "ws_auth_failure",
                "Rejected WebSocket connection from untrusted Origin.",
                level=logging.WARNING,
                resource_type="websocket",
                outcome="denied",
                reason="untrusted_origin",
                origin=origin,
            )
            await websocket.close(code=1008)
            return

        if self._shutdown_event.is_set():
            await websocket.close(code=1001)
            return

        client_host = websocket.client.host if websocket.client and websocket.client.host else "unknown"
        try:
            await asyncio.to_thread(
                self._rate_limiter.consume,
                bucket="ws_connect",
                subject=f"ip:{client_host}",
                max_requests=self._settings.rate_limit_ws_connect_max,
                window_sec=self._settings.rate_limit_ws_connect_window_sec,
                enabled=self._settings.rate_limit_enabled,
            )
        except RateLimitExceededError:
            await websocket.close(code=1008)
            return

        caller = await asyncio.to_thread(
            self._authenticate_handshake,
            ticket=ticket,
            legacy_token=legacy_token,
            legacy_api_key=legacy_api_key,
        )
        if caller is None:
            await websocket.close(code=1008)
            return

        async with self._lock:
            user_sockets = self._user_connections.get(caller.id, set())
            if len(self._connections) >= self._settings.ws_max_connections or (
                len(user_sockets) >= self._settings.ws_max_connections_per_user
            ):
                emit_security_audit(
                    "ws_authorization_denied",
                    "Rejected WebSocket connection exceeding connection quota.",
                    level=logging.WARNING,
                    actor_id=caller.id,
                    resource_type="websocket",
                    outcome="denied",
                    reason="too_many_connections",
                )
                await websocket.accept()
                await self._send_error(
                    websocket,
                    code="too_many_connections",
                    message="Maximum concurrent WebSocket clients reached.",
                    details={
                        "max_connections": self._settings.ws_max_connections,
                        "max_connections_per_user": self._settings.ws_max_connections_per_user,
                    },
                )
                await websocket.close(code=1013)
                return
            await websocket.accept()
            self._connections.add(websocket)
            self._user_connections.setdefault(caller.id, set()).add(websocket)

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
            # Validate initial target PID authorization & liveness cleanly.
            try:
                await asyncio.to_thread(
                    self._external_pid_profiler.ensure_pid_authorized,
                    state["target_pid"],
                    caller=caller,
                    allow_external=self._settings.allow_external_pid_monitoring,
                    allowed_pids=self._settings.allowed_pids,
                )
                await asyncio.to_thread(
                    self._external_pid_profiler.validate_pid,
                    state["target_pid"],
                )
            except TachyonError as exc:
                if isinstance(exc, AuthorizationError):
                    emit_security_audit(
                        "ws_authorization_denied",
                        "Rejected unauthorized WebSocket initial PID subscription.",
                        level=logging.WARNING,
                        actor_id=caller.id,
                        resource_type="websocket",
                        resource_id=str(state["target_pid"]),
                        outcome="denied",
                    )
                await self._send_error(
                    websocket,
                    code=exc.error_code,
                    message=exc.message,
                    details=exc.details,
                )
                await websocket.close(code=1008)
                return

            sender_task = asyncio.create_task(
                self._sender_loop(websocket, state, wake_event, caller),
                name="tachyon-ws-sender",
            )
            receiver_task = asyncio.create_task(
                self._receiver_loop(websocket, state, wake_event, caller),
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
                bucket = self._user_connections.get(caller.id)
                if bucket is not None:
                    bucket.discard(websocket)
                    if not bucket:
                        self._user_connections.pop(caller.id, None)

    async def _sender_loop(
        self,
        websocket: WebSocket,
        state: dict[str, Any],
        wake_event: asyncio.Event,
        caller: UserResponse,
    ) -> None:
        while not self._shutdown_event.is_set():
            wake_event.clear()
            if not state["paused_for_dead_pid"]:
                target_pid = int(state["target_pid"])
                interval_ms = int(state["interval_ms"])
                try:
                    serialized_json = await self._get_serialized_telemetry(
                        target_pid, interval_ms, caller
                    )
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
        caller: UserResponse,
    ) -> None:
        msg_timestamps: deque[float] = deque()
        max_msgs = self._settings.ws_message_rate_limit_count
        window_sec = float(self._settings.ws_message_rate_limit_window_sec)

        while not self._shutdown_event.is_set():
            try:
                raw_text = await websocket.receive_text()
            except (WebSocketDisconnect, RuntimeError):
                break

            now_mono = time.monotonic()
            while msg_timestamps and (now_mono - msg_timestamps[0]) >= window_sec:
                msg_timestamps.popleft()
            if len(msg_timestamps) >= max_msgs:
                emit_security_audit(
                    "ws_rate_limit_exceeded",
                    "WebSocket control message rate limit exceeded.",
                    level=logging.WARNING,
                    actor_id=caller.id,
                    resource_type="websocket",
                    outcome="denied",
                    limit=max_msgs,
                    window_seconds=window_sec,
                )
                await self._send_error(
                    websocket,
                    code="rate_limit_exceeded",
                    message="WebSocket control message rate limit exceeded.",
                    details={"limit": max_msgs, "window_seconds": window_sec},
                )
                continue
            msg_timestamps.append(now_mono)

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
                        self._external_pid_profiler.ensure_pid_authorized,
                        new_pid,
                        caller=caller,
                        allow_external=self._settings.allow_external_pid_monitoring,
                        allowed_pids=self._settings.allowed_pids,
                    )
                    await asyncio.to_thread(
                        self._external_pid_profiler.validate_pid,
                        new_pid,
                    )
                except TachyonError as exc:
                    if isinstance(exc, AuthorizationError):
                        emit_security_audit(
                            "ws_authorization_denied",
                            "Denied unauthorized WebSocket target PID switch.",
                            level=logging.WARNING,
                            actor_id=caller.id,
                            resource_type="websocket",
                            resource_id=str(new_pid),
                            outcome="denied",
                        )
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
