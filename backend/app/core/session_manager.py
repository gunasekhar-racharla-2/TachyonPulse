"""Profiling session coordinator managing periodic sampling into SQLite."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from datetime import datetime, timezone

from app.core.config import Settings
from app.core.exceptions import ProcessAccessDeniedError, ProcessNotFoundError
from app.models.schemas import (
    SessionCreateRequest,
    SessionResponse,
    SnapshotCreateRequest,
    SnapshotResponse,
    UserResponse,
)
from app.profiler.async_profiler import AsyncProfiler
from app.profiler.external_pid import ExternalPidProfiler
from app.profiler.resource_monitor import ResourceMonitor
from app.profiler.thread_profiler import ThreadProfiler
from app.storage.database import LEGACY_UNOWNED_OWNER_ID
from app.storage.repository import ProfilerRepository

logger = logging.getLogger(__name__)


class SessionManager:
    """Coordinates active profiling sessions and bounded background sampling loops."""

    def __init__(
        self,
        *,
        repository: ProfilerRepository,
        resource_monitor: ResourceMonitor,
        async_profiler: AsyncProfiler,
        thread_profiler: ThreadProfiler,
        external_pid_profiler: ExternalPidProfiler,
        settings: Settings | None = None,
    ) -> None:
        self._repo = repository
        self._resource_monitor = resource_monitor
        self._async_profiler = async_profiler
        self._thread_profiler = thread_profiler
        self._external_pid_profiler = external_pid_profiler
        self._settings = settings or Settings()
        self._active_tasks: dict[str, asyncio.Task[None]] = {}
        self._current_pid = os.getpid()

    async def start_session(
        self,
        request: SessionCreateRequest,
        *,
        owner_id: str = LEGACY_UNOWNED_OWNER_ID,
        caller: UserResponse | None = None,
    ) -> SessionResponse:
        """Validate PID permissions, enforce quotas atomically, create session, and launch loop."""
        target_pid = request.target_pid if request.target_pid is not None else self._current_pid
        self._external_pid_profiler.ensure_pid_authorized(
            target_pid,
            caller=caller,
            allow_external=self._settings.allow_external_pid_monitoring,
            allowed_pids=self._settings.allowed_pids,
        )
        self._external_pid_profiler.validate_pid(target_pid)

        session = await asyncio.to_thread(
            self._repo.create_session,
            name=request.name,
            target_pid=target_pid,
            sample_interval_ms=request.sample_interval_ms,
            notes=request.notes,
            owner_id=owner_id,
            max_per_user=self._settings.max_active_sessions_per_user,
            max_global=self._settings.max_active_sessions_global,
        )

        try:
            await self._collect_and_persist_once(session.id, target_pid)
            task = asyncio.create_task(
                self._session_loop(session.id, target_pid, request.sample_interval_ms),
                name=f"tachyon-session-{session.id[:8]}",
            )
            self._active_tasks[session.id] = task
        except Exception:
            await asyncio.to_thread(
                self._repo.stop_session,
                session.id,
                append_note="Auto-stopped due to session initialization failure.",
            )
            raise
        return await asyncio.to_thread(self._repo.get_session, session.id)

    async def stop_session(
        self,
        session_id: str,
        *,
        append_note: str | None = None,
        owner_id: str | None = None,
    ) -> SessionResponse:
        """Cancel background sampling for a session and mark it stopped in SQLite."""
        if owner_id is not None:
            # Verify ownership before cancelling any active background loop.
            await asyncio.to_thread(self._repo.get_session, session_id, owner_id=owner_id)
        task = self._active_tasks.pop(session_id, None)
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        return await asyncio.to_thread(
            self._repo.stop_session,
            session_id,
            append_note=append_note,
            owner_id=owner_id,
        )

    async def stop_all(self) -> None:
        """Gracefully stop all running session loops during application shutdown."""
        for session_id in list(self._active_tasks.keys()):
            try:
                await self.stop_session(session_id, append_note="Stopped on server shutdown.")
            except Exception:
                logger.exception("Failed to stop session %s on shutdown.", session_id)

    async def capture_snapshot(
        self,
        request: SnapshotCreateRequest,
        *,
        owner_id: str = LEGACY_UNOWNED_OWNER_ID,
        enforce_session_owner: str | None = None,
        caller: UserResponse | None = None,
    ) -> SnapshotResponse:
        """Capture an on-demand diagnostic snapshot and enforce payload/quota limits."""
        target_pid = self._current_pid
        if request.session_id is not None:
            session = await asyncio.to_thread(
                self._repo.get_session,
                request.session_id,
                owner_id=enforce_session_owner,
            )
            target_pid = session.target_pid

        self._external_pid_profiler.ensure_pid_authorized(
            target_pid,
            caller=caller,
            allow_external=self._settings.allow_external_pid_monitoring,
            allowed_pids=self._settings.allowed_pids,
        )

        payload: dict[str, object] = {}
        if request.include_resources:
            res = self._resource_monitor.collect(pid=target_pid)
            payload["resources"] = res.model_dump(mode="json")

        if target_pid == self._current_pid:
            if request.include_async_tasks:
                async_snap = self._async_profiler.collect_snapshot(
                    include_completed=True, task_limit=50
                )
                payload["async"] = async_snap.model_dump(mode="json")
            if request.include_thread_dumps:
                thread_snap = self._thread_profiler.collect_snapshot(
                    include_dumps=True, max_frames=32
                )
                payload["threads"] = thread_snap.model_dump(mode="json")
        else:
            proc_meta = self._external_pid_profiler.redact_metadata(
                self._external_pid_profiler.get_process_metadata(target_pid),
                caller=caller,
                redact_sensitive=self._settings.redact_sensitive_process_data,
            )
            payload["process_metadata"] = proc_meta.model_dump(mode="json")

        metadata = {
            "is_current_process": target_pid == self._current_pid,
            "captured_sections": list(payload.keys()),
        }
        return await asyncio.to_thread(
            self._repo.create_snapshot,
            session_id=request.session_id,
            label=request.label,
            snapshot_type="manual",
            pid=target_pid,
            metadata=metadata,
            payload=payload,
            owner_id=owner_id,
            enforce_session_owner=enforce_session_owner,
            max_payload_bytes=self._settings.max_snapshot_payload_bytes,
            max_snapshots_per_user=self._settings.max_snapshots_per_user,
        )

    async def _session_loop(
        self,
        session_id: str,
        target_pid: int,
        sample_interval_ms: int,
    ) -> None:
        interval_sec = sample_interval_ms / 1000.0
        try:
            while True:
                await asyncio.sleep(interval_sec)
                still_ok = await self._collect_and_persist_once(session_id, target_pid)
                if not still_ok:
                    break
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Unexpected error in session loop for %s.", session_id)
        finally:
            self._active_tasks.pop(session_id, None)

    async def _collect_and_persist_once(self, session_id: str, target_pid: int) -> bool:
        try:
            res_snap = self._resource_monitor.collect(pid=target_pid)
        except (ProcessNotFoundError, ProcessAccessDeniedError) as exc:
            logger.warning(
                "Target PID %s became unavailable during session %s: %s",
                target_pid,
                session_id,
                exc.message,
            )
            await asyncio.to_thread(
                self._repo.stop_session,
                session_id,
                append_note=f"Auto-stopped: {exc.message}",
            )
            return False

        batch: list[dict[str, object]] = [
            {
                "metric_type": "resource",
                "recorded_at": res_snap.captured_at,
                "cpu_percent": res_snap.process.cpu_percent,
                "memory_rss_bytes": res_snap.process.memory_rss_bytes,
                "active_threads": res_snap.process.num_threads,
                "payload": {
                    "system_cpu_percent": res_snap.system.cpu_percent,
                    "system_memory_percent": res_snap.system.memory_percent,
                    "process_memory_percent": res_snap.process.memory_percent,
                    "uptime_seconds": res_snap.process.uptime_seconds,
                },
            }
        ]

        if target_pid == self._current_pid:
            async_snap = self._async_profiler.collect_snapshot(
                include_completed=False,
                task_limit=10,
                extract_frames=False,
            )
            batch.append(
                {
                    "metric_type": "async",
                    "recorded_at": async_snap.captured_at,
                    "event_loop_lag_ms": async_snap.current_lag_ms,
                    "active_async_tasks": async_snap.active_task_count,
                    "payload": {
                        "max_lag_ms": async_snap.max_lag_ms,
                        "avg_lag_ms": async_snap.avg_lag_ms,
                        "lag_threshold_ms": async_snap.lag_threshold_ms,
                        "blocker_events_count": async_snap.blocker_events_count,
                        "failed_tasks_count": async_snap.failed_tasks_count,
                    },
                }
            )

            thread_snap = self._thread_profiler.collect_snapshot(include_dumps=False)
            batch.append(
                {
                    "metric_type": "thread",
                    "recorded_at": thread_snap.captured_at,
                    "active_threads": thread_snap.active_thread_count,
                    "payload": {
                        "total_threads_seen": thread_snap.total_threads_seen,
                        "terminated_threads_seen": thread_snap.terminated_threads_seen,
                    },
                }
            )

        await asyncio.to_thread(
            self._repo.record_metrics_batch,
            session_id=session_id,
            items=batch,
        )
        return True
