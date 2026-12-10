"""System and process resource monitoring powered by psutil."""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone

import psutil

from app.core.exceptions import InvalidPidError, ProcessAccessDeniedError, ProcessNotFoundError
from app.models.schemas import (
    ProcessResourceSnapshot,
    ResourceMetricsSnapshot,
    SystemResourceSnapshot,
)


class ResourceMonitor:
    """Collects real OS-level and process-level CPU, memory, and thread metrics."""

    def __init__(self) -> None:
        self._current_process = psutil.Process(os.getpid())
        # Prime baseline counters so subsequent non-blocking calls return meaningful deltas.
        psutil.cpu_percent(interval=None)
        try:
            self._current_process.cpu_percent(interval=None)
        except psutil.Error:
            pass
        self._primed_pids: set[int] = {os.getpid()}

    def _resolve_process(self, pid: int | None) -> psutil.Process:
        if pid is None:
            return self._current_process
        if pid <= 0:
            raise InvalidPidError(
                f"PID must be a positive integer, got {pid}.",
                details={"pid": pid},
            )
        if not psutil.pid_exists(pid):
            raise ProcessNotFoundError(
                f"Process with PID {pid} does not exist.",
                details={"pid": pid},
            )
        try:
            proc = psutil.Process(pid)
            if pid not in self._primed_pids:
                proc.cpu_percent(interval=None)
                self._primed_pids.add(pid)
            return proc
        except psutil.NoSuchProcess as exc:
            raise ProcessNotFoundError(
                f"Process with PID {pid} terminated before inspection.",
                details={"pid": pid},
            ) from exc
        except psutil.AccessDenied as exc:
            raise ProcessAccessDeniedError(
                f"Access denied when inspecting PID {pid}.",
                details={"pid": pid},
            ) from exc

    def collect(self, pid: int | None = None) -> ResourceMetricsSnapshot:
        """Capture current system and target process resource metrics."""
        t0 = time.perf_counter()
        proc = self._resolve_process(pid)

        sys_cpu = float(psutil.cpu_percent(interval=None))
        cpu_logical = psutil.cpu_count(logical=True) or 1
        cpu_physical = psutil.cpu_count(logical=False)
        vmem = psutil.virtual_memory()

        try:
            with proc.oneshot():
                proc_cpu = float(proc.cpu_percent(interval=None))
                mem_info = proc.memory_info()
                mem_pct = float(proc.memory_percent())
                num_threads = int(proc.num_threads())
                create_time = float(proc.create_time())
                handles_or_fds: int | None = None
                if hasattr(proc, "num_handles"):
                    handles_or_fds = int(proc.num_handles())
                elif hasattr(proc, "num_fds"):
                    handles_or_fds = int(proc.num_fds())
        except psutil.NoSuchProcess as exc:
            raise ProcessNotFoundError(
                f"Process with PID {proc.pid} terminated during metric collection.",
                details={"pid": proc.pid},
            ) from exc
        except psutil.AccessDenied as exc:
            raise ProcessAccessDeniedError(
                f"Access denied while collecting metrics for PID {proc.pid}.",
                details={"pid": proc.pid},
            ) from exc

        uptime_seconds = max(0.0, time.time() - create_time)
        overhead_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        return ResourceMetricsSnapshot(
            captured_at=datetime.now(timezone.utc),
            collection_overhead_ms=overhead_ms,
            system=SystemResourceSnapshot(
                cpu_percent=round(sys_cpu, 2),
                cpu_count_logical=cpu_logical,
                cpu_count_physical=cpu_physical,
                memory_total_bytes=int(vmem.total),
                memory_available_bytes=int(vmem.available),
                memory_used_bytes=int(vmem.used),
                memory_percent=round(float(vmem.percent), 2),
            ),
            process=ProcessResourceSnapshot(
                pid=proc.pid,
                cpu_percent=round(proc_cpu, 2),
                memory_rss_bytes=int(mem_info.rss),
                memory_vms_bytes=int(mem_info.vms),
                memory_percent=round(mem_pct, 3),
                num_threads=num_threads,
                uptime_seconds=round(uptime_seconds, 3),
                open_handles_or_fds=handles_or_fds,
            ),
        )
