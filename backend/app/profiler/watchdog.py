"""Hung process watchdog, bounded health checks, and automated diagnostic snapshots."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal
from urllib.parse import urlparse

import httpx
import psutil

from app.core.capabilities import detect_capabilities
from app.core.config import Settings
from app.core.exceptions import (
    PayloadTooLargeError,
    ProcessAccessDeniedError,
    ProcessNotFoundError,
    ProfilerValidationError,
    ResourceNotFoundError,
    StorageError,
)
from app.models.schemas import (
    HealthCheckResult,
    IncidentFailureKind,
    IncidentResponse,
    WatchTargetCreateRequest,
    WatchTargetResponse,
)
from app.profiler.async_profiler import AsyncProfiler
from app.profiler.external_pid import ExternalPidProfiler
from app.profiler.resource_monitor import ResourceMonitor
from app.profiler.ssrf import resolve_redirect_url, validate_ssrf_url
from app.profiler.thread_profiler import ThreadProfiler
from app.storage.database import LEGACY_UNOWNED_OWNER_ID
from app.storage.repository import ProfilerRepository

logger = logging.getLogger(__name__)


@dataclass
class _WatchTargetState:
    id: str
    name: str
    pid: int | None
    health_url: str | None
    check_interval_ms: int
    timeout_ms: int
    cooldown_sec: float
    failure_threshold: int
    check_event_loop: bool
    enabled: bool
    owner_id: str = LEGACY_UNOWNED_OWNER_ID
    consecutive_failures: int = 0
    last_checked_at: datetime | None = None
    last_checked_mono: float = 0.0
    last_status: Literal[
        "healthy", "degraded", "crashed", "unresponsive", "network_error", "pending"
    ] = "pending"
    last_latency_ms: float | None = None
    last_error: str | None = None
    active_incident_id: str | None = None
    last_snapshot_mono: float = 0.0
    probe_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def to_schema(self) -> WatchTargetResponse:
        return WatchTargetResponse(
            id=self.id,
            name=self.name,
            pid=self.pid,
            health_url=self.health_url,
            check_interval_ms=self.check_interval_ms,
            timeout_ms=self.timeout_ms,
            cooldown_sec=self.cooldown_sec,
            failure_threshold=self.failure_threshold,
            check_event_loop=self.check_event_loop,
            enabled=self.enabled,
            consecutive_failures=self.consecutive_failures,
            last_checked_at=self.last_checked_at,
            last_status=self.last_status,
            last_latency_ms=self.last_latency_ms,
            last_error=self.last_error,
            active_incident_id=self.active_incident_id,
            owner_id=self.owner_id,
        )


class HungProcessMonitor:
    """Monitors registered targets for timeouts/crashes and captures bounded snapshots."""

    def __init__(
        self,
        *,
        settings: Settings,
        repository: ProfilerRepository,
        resource_monitor: ResourceMonitor,
        async_profiler: AsyncProfiler,
        thread_profiler: ThreadProfiler,
        external_pid_profiler: ExternalPidProfiler,
    ) -> None:
        self._settings = settings
        self._repo = repository
        self._resource_monitor = resource_monitor
        self._async_profiler = async_profiler
        self._thread_profiler = thread_profiler
        self._external_pid_profiler = external_pid_profiler

        self._current_pid = os.getpid()
        self._targets: dict[str, _WatchTargetState] = {}
        self._loop_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._wake_event = asyncio.Event()

    def restore_targets(self) -> int:
        """Load persisted watch targets from SQLite and reconcile stale incident links."""
        try:
            persisted = self._repo.list_watch_targets(limit=self._settings.watchdog_max_targets)
        except StorageError:
            logger.exception("Failed to load persisted watch targets from SQLite.")
            return 0

        restored = 0
        for item in persisted:
            if item.id in self._targets:
                continue
            if item.pid is None and not item.health_url:
                logger.warning("Skipping invalid persisted watch target '%s': missing pid and url.", item.id)
                continue
            if item.pid is not None and item.pid <= 0:
                logger.warning("Skipping invalid persisted watch target '%s': invalid pid %s.", item.id, item.pid)
                continue
            if item.health_url is not None:
                try:
                    validate_ssrf_url(
                        item.health_url,
                        ssrf_enabled=self._settings.watchdog_ssrf_protection,
                        allowed_hosts=self._settings.watchdog_allowed_hosts,
                        resolve_dns=False,
                    )
                except ProfilerValidationError:
                    logger.warning("Skipping invalid or SSRF-blocked persisted watch target '%s'.", item.id)
                    continue

            active_incident_id = item.active_incident_id
            if active_incident_id is not None:
                try:
                    inc = self._repo.get_incident(active_incident_id)
                    if inc.status == "recovered":
                        active_incident_id = None
                except (ResourceNotFoundError, StorageError):
                    active_incident_id = None

            self._targets[item.id] = _WatchTargetState(
                id=item.id,
                name=item.name,
                pid=item.pid,
                health_url=item.health_url,
                check_interval_ms=item.check_interval_ms,
                timeout_ms=item.timeout_ms,
                cooldown_sec=item.cooldown_sec,
                failure_threshold=item.failure_threshold,
                check_event_loop=item.check_event_loop,
                enabled=item.enabled,
                owner_id=item.owner_id,
                consecutive_failures=item.consecutive_failures,
                last_checked_at=item.last_checked_at,
                last_checked_mono=0.0,
                last_status=item.last_status,
                last_latency_ms=item.last_latency_ms,
                last_error=item.last_error,
                active_incident_id=active_incident_id,
            )
            restored += 1

        if restored:
            logger.info("Restored %d persisted watch target(s) from SQLite.", restored)
        return restored

    def start(self) -> None:
        """Start the background watchdog loop when enabled."""
        if not self._settings.watchdog_enabled:
            return
        if self._loop_task is not None and not self._loop_task.done():
            return
        self._stop_event.clear()
        self._loop_task = asyncio.create_task(
            self._monitor_loop(),
            name="tachyon-watchdog-monitor",
        )

    async def stop(self) -> None:
        """Stop the background watchdog loop gracefully."""
        self._stop_event.set()
        self._wake_event.set()
        if self._loop_task is not None:
            self._loop_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._loop_task
            self._loop_task = None

    def register_target(
        self,
        request: WatchTargetCreateRequest,
        *,
        owner_id: str = LEGACY_UNOWNED_OWNER_ID,
    ) -> WatchTargetResponse:
        """Validate and register a process/endpoint watch target."""
        if request.pid is None and not request.health_url:
            raise ProfilerValidationError(
                "At least one of 'pid' or 'health_url' must be provided for a watch target.",
                details={},
            )
        if request.health_url is not None:
            validate_ssrf_url(
                request.health_url,
                ssrf_enabled=self._settings.watchdog_ssrf_protection,
                allowed_hosts=self._settings.watchdog_allowed_hosts,
                resolve_dns=True,
                allow_unresolved_on_register=True,
            )
        if len(self._targets) >= self._settings.watchdog_max_targets:
            raise ProfilerValidationError(
                f"Maximum watch targets ({self._settings.watchdog_max_targets}) reached.",
                details={"max_targets": self._settings.watchdog_max_targets},
            )

        target_id = uuid.uuid4().hex[:12]
        state = _WatchTargetState(
            id=target_id,
            name=request.name,
            pid=request.pid,
            health_url=request.health_url,
            check_interval_ms=request.check_interval_ms,
            timeout_ms=request.timeout_ms,
            cooldown_sec=request.cooldown_sec,
            failure_threshold=request.failure_threshold,
            check_event_loop=request.check_event_loop,
            enabled=request.enabled,
            owner_id=owner_id,
        )
        self._targets[target_id] = state
        schema = state.to_schema()
        self._repo.save_watch_target(schema)
        self._wake_event.set()
        return schema

    def list_targets(self, *, owner_id: str | None = None) -> list[WatchTargetResponse]:
        return [
            t.to_schema()
            for t in self._targets.values()
            if owner_id is None or t.owner_id == owner_id
        ]

    def remove_target(self, target_id: str, *, owner_id: str | None = None) -> None:
        target = self._targets.get(target_id)
        if target is None or (owner_id is not None and target.owner_id != owner_id):
            raise ResourceNotFoundError(
                f"Watch target '{target_id}' was not found.",
                details={"target_id": target_id},
            )
        self._targets.pop(target_id, None)
        self._repo.delete_watch_target(target_id, owner_id=owner_id)

    def _persist_target_state_safe(self, snapshot: WatchTargetResponse) -> None:
        try:
            self._repo.save_watch_target(snapshot)
        except StorageError:
            logger.debug("Skipping target state persistence while database is unavailable.")

    async def check_target_now(
        self,
        target_id: str,
        *,
        owner_id: str | None = None,
    ) -> HealthCheckResult:
        """Execute a bounded health probe immediately for a registered watch target."""
        target = self._targets.get(target_id)
        if target is None or (owner_id is not None and target.owner_id != owner_id):
            raise ResourceNotFoundError(
                f"Watch target '{target_id}' was not found.",
                details={"target_id": target_id},
            )
        return await self._probe_and_handle(target)

    async def _monitor_loop(self) -> None:
        while not self._stop_event.is_set():
            self._wake_event.clear()
            now_mono = time.monotonic()

            due_targets = [
                t
                for t in list(self._targets.values())
                if t.enabled and (now_mono - t.last_checked_mono) * 1000.0 >= t.check_interval_ms
            ]
            for target in due_targets:
                if self._stop_event.is_set():
                    break
                try:
                    await self._probe_and_handle(target)
                except Exception:
                    logger.exception("Watchdog probe failed unexpectedly for target %s.", target.id)

            sleep_sec = 0.25
            stop_wait = asyncio.create_task(self._stop_event.wait())
            wake_wait = asyncio.create_task(self._wake_event.wait())
            try:
                await asyncio.wait(
                    {stop_wait, wake_wait},
                    timeout=sleep_sec,
                    return_when=asyncio.FIRST_COMPLETED,
                )
            finally:
                for waiter in (stop_wait, wake_wait):
                    waiter.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await waiter

    async def _probe_and_handle(self, target: _WatchTargetState) -> HealthCheckResult:
        async with target.probe_lock:
            t0 = time.perf_counter()
            prev_checked_at = target.last_checked_at
            checked_at = datetime.now(timezone.utc)
            target.last_checked_at = checked_at
            target.last_checked_mono = time.monotonic()

            healthy = True
            process_alive: bool | None = None
            process_access_denied = False
            failure_kind: IncidentFailureKind | None = None
            reason = "Target passed health check."

            # 1. Check OS process liveness if PID is configured.
            if target.pid is not None:
                alive, denied, crash_reason = await asyncio.to_thread(
                    self._check_pid_liveness, target.pid
                )
                process_alive = alive
                process_access_denied = denied
                if not alive:
                    healthy = False
                    failure_kind = "process_crashed"
                    reason = crash_reason

            # 2. Check HTTP health endpoint if configured and process did not already crash.
            if healthy and target.health_url is not None:
                http_ok, http_kind, http_reason = await self._probe_http_health(
                    target.health_url,
                    timeout_ms=target.timeout_ms,
                    pid=target.pid,
                )
                if not http_ok:
                    healthy = False
                    failure_kind = http_kind
                    reason = http_reason

            # 3. Check in-process event-loop lag only when monitoring this backend runtime.
            # External health_url targets without a PID monitor a separate service process.
            if (
                healthy
                and target.check_event_loop
                and (
                    target.pid == self._current_pid
                    or (target.pid is None and target.health_url is None)
                )
            ):
                async_snap = self._async_profiler.collect_snapshot(
                    include_completed=False, task_limit=20
                )
                recent_spike_lag: float | None = None
                for blocker in reversed(async_snap.recent_blockers):
                    # Detect loop stalls observed since the previous probe (or within 5s on first check).
                    if prev_checked_at is not None:
                        if blocker.detected_at >= prev_checked_at and blocker.lag_ms >= target.timeout_ms:
                            recent_spike_lag = blocker.lag_ms
                            break
                    elif (checked_at - blocker.detected_at).total_seconds() <= 5.0 and blocker.lag_ms >= target.timeout_ms:
                        recent_spike_lag = blocker.lag_ms
                        break

                observed_lag = (
                    async_snap.current_lag_ms
                    if async_snap.current_lag_ms >= target.timeout_ms
                    else recent_spike_lag
                )
                if observed_lag is not None:
                    healthy = False
                    failure_kind = "event_loop_hang"
                    reason = (
                        f"Event-loop scheduling lag ({observed_lag:.1f} ms) "
                        f"exceeded timeout threshold ({target.timeout_ms} ms)."
                    )

            latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            target.last_latency_ms = latency_ms

            if healthy:
                target.consecutive_failures = 0
                target.last_status = "healthy"
                target.last_error = None
                recovered_id = target.active_incident_id
                if recovered_id is not None:
                    try:
                        await asyncio.to_thread(
                            self._repo.update_incident_status,
                            recovered_id,
                            status="recovered",
                            note=f"Target '{target.name}' recovered ({latency_ms:.1f} ms probe).",
                        )
                    except ResourceNotFoundError:
                        pass
                    target.active_incident_id = None

                await asyncio.to_thread(self._persist_target_state_safe, target.to_schema())
                return HealthCheckResult(
                    target_id=target.id,
                    checked_at=checked_at,
                    healthy=True,
                    process_alive=process_alive,
                    latency_ms=latency_ms,
                    failure_kind=None,
                    reason=reason,
                    incident_id=recovered_id,
                    snapshot_captured=False,
                    snapshot_id=None,
                )

            # Unhealthy path
            target.consecutive_failures += 1
            target.last_error = reason
            target.last_status = self._map_target_status(failure_kind)

            if target.consecutive_failures < target.failure_threshold:
                await asyncio.to_thread(self._persist_target_state_safe, target.to_schema())
                return HealthCheckResult(
                    target_id=target.id,
                    checked_at=checked_at,
                    healthy=False,
                    process_alive=process_alive,
                    latency_ms=latency_ms,
                    failure_kind=failure_kind,
                    reason=(
                        f"{reason} (failure {target.consecutive_failures}/{target.failure_threshold})"
                    ),
                    incident_id=target.active_incident_id,
                    snapshot_captured=False,
                    snapshot_id=None,
                )

            assert failure_kind is not None
            incident, snap_captured, snap_id = await self._handle_incident_and_snapshot(
                target=target,
                failure_kind=failure_kind,
                reason=reason,
                latency_ms=latency_ms,
                process_alive=process_alive,
                process_access_denied=process_access_denied,
            )

            await asyncio.to_thread(self._persist_target_state_safe, target.to_schema())
            return HealthCheckResult(
                target_id=target.id,
                checked_at=checked_at,
                healthy=False,
                process_alive=process_alive,
                latency_ms=latency_ms,
                failure_kind=failure_kind,
                reason=reason,
                incident_id=incident.id,
                snapshot_captured=snap_captured,
                snapshot_id=snap_id,
            )

    @staticmethod
    def _map_target_status(
        failure_kind: IncidentFailureKind | None,
    ) -> Literal["degraded", "crashed", "unresponsive", "network_error"]:
        if failure_kind == "process_crashed":
            return "crashed"
        if failure_kind in ("unresponsive_timeout", "event_loop_hang"):
            return "unresponsive"
        if failure_kind == "network_failure":
            return "network_error"
        return "degraded"

    @staticmethod
    def _check_pid_liveness(pid: int) -> tuple[bool, bool, str]:
        if not psutil.pid_exists(pid):
            return False, False, f"Process PID {pid} is no longer running (crashed or exited)."
        try:
            proc = psutil.Process(pid)
            status = proc.status()
            if status == psutil.STATUS_ZOMBIE:
                return False, False, f"Process PID {pid} entered zombie state."
            return True, False, ""
        except psutil.NoSuchProcess:
            return False, False, f"Process PID {pid} exited before liveness check completed."
        except psutil.AccessDenied:
            return True, True, ""

    async def _probe_http_health(
        self,
        health_url: str,
        *,
        timeout_ms: int,
        pid: int | None,
    ) -> tuple[bool, IncidentFailureKind | None, str]:
        timeout_sec = max(0.02, timeout_ms / 1000.0)
        pid_note = f" while process PID {pid} remains alive" if pid is not None else ""
        max_redirects = max(0, self._settings.watchdog_max_redirects)
        current_url = health_url

        try:
            for hop in range(max_redirects + 1):
                try:
                    validated = validate_ssrf_url(
                        current_url,
                        ssrf_enabled=self._settings.watchdog_ssrf_protection,
                        allowed_hosts=self._settings.watchdog_allowed_hosts,
                        resolve_dns=True,
                    )
                except ProfilerValidationError as exc:
                    return False, "network_failure", f"{exc.message}{pid_note}"

                if not validated.resolved_ips or not validated.pinned_urls:
                    return (
                        False,
                        "network_failure",
                        f"SSRF pinning failed without fallback for {current_url}{pid_note}.",
                    )

                target_request_url = validated.pinned_urls[0]
                req_headers = {"Host": validated.host_header}
                req_kwargs: dict[str, Any] = {"headers": req_headers}
                if validated.scheme == "https":
                    req_kwargs["extensions"] = {"sni_hostname": validated.hostname}

                # Fresh AsyncClient per hop ensures no pooled TLS/SNI socket reuse across redirects.
                async with httpx.AsyncClient(timeout=timeout_sec, follow_redirects=False) as client:
                    resp = await client.get(target_request_url, **req_kwargs)

                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        return (
                            False,
                            "unhealthy_status",
                            f"Health endpoint {health_url} returned HTTP {resp.status_code}{pid_note}.",
                        )
                    next_url = resolve_redirect_url(current_url, location)
                    try:
                        validate_ssrf_url(
                            next_url,
                            ssrf_enabled=self._settings.watchdog_ssrf_protection,
                            allowed_hosts=self._settings.watchdog_allowed_hosts,
                            resolve_dns=True,
                        )
                    except ProfilerValidationError as exc:
                        return (
                            False,
                            "network_failure",
                            f"Redirect blocked: {exc.message}{pid_note}",
                        )
                    if hop >= max_redirects:
                        return (
                            False,
                            "network_failure",
                            f"Health check redirect limit ({max_redirects}) exceeded for {health_url}{pid_note}.",
                        )
                    current_url = next_url
                    continue

                if 200 <= resp.status_code < 400:
                    return True, None, "HTTP health check succeeded."
                return (
                    False,
                    "unhealthy_status",
                    f"Health endpoint {health_url} returned HTTP {resp.status_code}{pid_note}.",
                )

            return (
                False,
                "network_failure",
                f"Health check redirect limit ({max_redirects}) exceeded for {health_url}{pid_note}.",
            )
        except httpx.ConnectTimeout:
            return (
                False,
                "network_failure",
                f"TCP connection to {health_url} timed out after {timeout_ms} ms{pid_note}.",
            )
        except httpx.TimeoutException:
            return (
                False,
                "unresponsive_timeout",
                f"Health check to {health_url} timed out after {timeout_ms} ms{pid_note}.",
            )
        except httpx.RequestError as exc:
            return (
                False,
                "network_failure",
                f"Network error contacting {health_url} ({type(exc).__name__}){pid_note}.",
            )

    async def _handle_incident_and_snapshot(
        self,
        *,
        target: _WatchTargetState,
        failure_kind: IncidentFailureKind,
        reason: str,
        latency_ms: float,
        process_alive: bool | None,
        process_access_denied: bool,
    ) -> tuple[IncidentResponse, bool, str | None]:
        # Deduplicate against an already-active incident for this target.
        if target.active_incident_id is not None:
            try:
                existing = await asyncio.to_thread(
                    self._repo.get_incident, target.active_incident_id
                )
                if existing.status in ("detected", "investigating"):
                    updated = await asyncio.to_thread(
                        self._repo.record_incident_occurrence,
                        existing.id,
                        detection_reason=reason,
                    )
                    return updated, False, existing.snapshot_id
            except ResourceNotFoundError:
                target.active_incident_id = None

        now_mono = time.monotonic()
        in_cooldown = (
            target.last_snapshot_mono > 0.0
            and (now_mono - target.last_snapshot_mono) < target.cooldown_sec
        )

        snapshot_id: str | None = None
        snapshot_captured = False
        caps_summary: dict[str, Any] = {}

        if not in_cooldown:
            snapshot_id, caps_summary = await self._capture_diagnostic_snapshot(
                target=target,
                failure_kind=failure_kind,
                reason=reason,
                latency_ms=latency_ms,
                process_alive=process_alive,
                process_access_denied=process_access_denied,
            )
            target.last_snapshot_mono = now_mono
            snapshot_captured = snapshot_id is not None
        else:
            caps_summary = {
                "cooldown_active": True,
                "cooldown_sec": target.cooldown_sec,
            }

        severity: Literal["critical", "warning", "info"] = (
            "critical"
            if failure_kind in ("unresponsive_timeout", "event_loop_hang", "process_crashed")
            else "warning"
        )
        initial_status: Literal["detected", "investigating"] = (
            "investigating" if snapshot_captured else "detected"
        )

        created = await asyncio.to_thread(
            self._repo.create_incident,
            target_id=target.id,
            target_name=target.name,
            pid=target.pid,
            health_url=target.health_url,
            status=initial_status,
            severity=severity,
            failure_kind=failure_kind,
            detection_reason=reason,
            snapshot_id=snapshot_id,
            capabilities=caps_summary,
            owner_id=target.owner_id,
            details={
                "probe_latency_ms": latency_ms,
                "process_alive": process_alive,
                "cooldown_suppressed_snapshot": in_cooldown,
                "lifecycle_history": [
                    {
                        "status": "detected",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "reason": reason,
                    },
                    *(
                        [
                            {
                                "status": "investigating",
                                "timestamp": datetime.now(timezone.utc).isoformat(),
                                "reason": f"Captured automated diagnostic snapshot {snapshot_id}.",
                            }
                        ]
                        if snapshot_captured
                        else []
                    ),
                ],
            },
        )
        target.active_incident_id = created.id
        await asyncio.to_thread(
            self._repo.prune_incidents,
            max_keep=self._settings.watchdog_max_incidents,
        )
        return created, snapshot_captured, snapshot_id

    async def _capture_diagnostic_snapshot(
        self,
        *,
        target: _WatchTargetState,
        failure_kind: IncidentFailureKind,
        reason: str,
        latency_ms: float,
        process_alive: bool | None,
        process_access_denied: bool,
    ) -> tuple[str | None, dict[str, Any]]:
        target_pid = target.pid if target.pid is not None else self._current_pid
        is_self = target_pid == self._current_pid
        caps_report = detect_capabilities()
        unavailable: dict[str, str] = {}
        payload: dict[str, Any] = {
            "incident_context": {
                "target_id": target.id,
                "target_name": target.name,
                "health_url": target.health_url,
                "failure_kind": failure_kind,
                "detection_reason": reason,
                "probe_latency_ms": latency_ms,
                "timeout_threshold_ms": target.timeout_ms,
                "process_alive": process_alive,
                "captured_at": datetime.now(timezone.utc).isoformat(),
            }
        }

        if process_alive is False:
            unavailable["resources"] = (
                f"Process PID {target_pid} is no longer alive; OS resource collection skipped."
            )
            unavailable["threads"] = (
                f"Process PID {target_pid} crashed/exited; thread dumps unavailable."
            )
            unavailable["async"] = (
                f"Process PID {target_pid} crashed/exited; coroutine states unavailable."
            )
        else:
            try:
                proc_meta = await asyncio.to_thread(
                    self._external_pid_profiler.get_process_metadata, target_pid
                )
                payload["process_metadata"] = proc_meta.model_dump(mode="json")
            except (ProcessNotFoundError, ProcessAccessDeniedError) as exc:
                unavailable["process_metadata"] = exc.message

            try:
                res_snap = await asyncio.to_thread(self._resource_monitor.collect, target_pid)
                payload["resources"] = res_snap.model_dump(mode="json")
            except (ProcessNotFoundError, ProcessAccessDeniedError) as exc:
                unavailable["resources"] = exc.message

            if is_self:
                async_snap = self._async_profiler.collect_snapshot(
                    include_completed=True, task_limit=50
                )
                payload["async"] = async_snap.model_dump(mode="json")

                thread_snap = await asyncio.to_thread(
                    self._thread_profiler.collect_snapshot,
                    include_dumps=True,
                    max_frames=self._settings.max_captured_stack_frames,
                )
                payload["threads"] = thread_snap.model_dump(mode="json")
            else:
                unavailable["async"] = (
                    "Coroutine states and event-loop lag are only inspectable for the local FastAPI process."
                )
                # Attempt external stack sampling only if genuinely supported (e.g. py-spy / 3.15).
                proc_meta_dict = payload.get("process_metadata")
                if (
                    isinstance(proc_meta_dict, dict)
                    and proc_meta_dict.get("stack_sampling_supported")
                ):
                    try:
                        stack_batch = await self._external_pid_profiler.collect_stack_samples(
                            target_pid, sample_count=1, interval_ms=50, max_frames=32
                        )
                        payload["external_stack_samples"] = stack_batch.model_dump(mode="json")
                    except Exception as exc:
                        unavailable["threads"] = str(exc)
                else:
                    unavailable["threads"] = (
                        (proc_meta_dict or {}).get("stack_sampling_reason")
                        if isinstance(proc_meta_dict, dict)
                        else None
                    ) or (
                        f"External thread stack dumps are unsupported on Python {caps_report.python_version} "
                        f"without profiling.sampling or py-spy."
                    )

        if process_access_denied:
            unavailable["permissions"] = (
                f"OS denied full inspection permissions for PID {target_pid}."
            )

        payload["unavailable_capabilities"] = unavailable
        capabilities_meta = {
            "is_current_process": is_self,
            "python_version": caps_report.python_version,
            "platform_system": caps_report.platform_system,
            "external_stack_mechanisms": list(caps_report.external_stack_mechanisms),
            "unavailable_capabilities": unavailable,
        }

        try:
            snap = await asyncio.to_thread(
                self._repo.create_snapshot,
                session_id=None,
                label=f"hang-{target.name[:40]}",
                snapshot_type="diagnostic_hang",
                pid=target_pid,
                metadata=capabilities_meta,
                payload=payload,
                owner_id=target.owner_id,
                max_payload_bytes=self._settings.max_snapshot_payload_bytes,
            )
        except PayloadTooLargeError:
            compact_payload = {
                "incident_context": payload.get("incident_context"),
                "process_metadata": payload.get("process_metadata"),
                "resources": payload.get("resources"),
                "unavailable_capabilities": {
                    **unavailable,
                    "truncated": "Full diagnostic stack dumps omitted to respect snapshot size limit.",
                },
            }
            snap = await asyncio.to_thread(
                self._repo.create_snapshot,
                session_id=None,
                label=f"hang-{target.name[:40]}",
                snapshot_type="diagnostic_hang",
                pid=target_pid,
                metadata={**capabilities_meta, "truncated": True},
                payload=compact_payload,
                owner_id=target.owner_id,
            )
        await asyncio.to_thread(
            self._repo.prune_diagnostic_snapshots,
            max_keep=self._settings.watchdog_max_diagnostic_snapshots,
        )
        return snap.id, capabilities_meta
