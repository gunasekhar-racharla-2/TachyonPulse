"""System and process resource monitoring powered by psutil."""

from __future__ import annotations

import os
import threading
import time
from collections import OrderedDict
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

    def __init__(self, *, max_primed_pids: int = 512) -> None:
        self._lock = threading.Lock()
        self._max_primed_pids = max(16, max_primed_pids)
        self._current_process = psutil.Process(os.getpid())
        # Prime baseline counters so subsequent non-blocking calls return meaningful deltas.
        psutil.cpu_percent(interval=None)
        try:
            current_create_time = float(self._current_process.create_time())
            self._current_process.cpu_percent(interval=None)
        except psutil.Error:
            current_create_time = 0.0
        self._primed_pids: OrderedDict[int, tuple[psutil.Process, float]] = OrderedDict(
            {self._current_process.pid: (self._current_process, current_create_time)}
        )

    def _resolve_process(self, pid: int | None) -> tuple[psutil.Process, bool]:
        """Return a cached psutil.Process instance and whether initial CPU baseline needs warmup."""
        target_pid = self._current_process.pid if pid is None else pid
        if target_pid <= 0:
            raise InvalidPidError(
                f"PID must be a positive integer, got {target_pid}.",
                details={"pid": target_pid},
            )
        if target_pid == self._current_process.pid:
            return self._current_process, False

        with self._lock:
            cached = self._primed_pids.get(target_pid)
            if cached is not None:
                cached_proc, cached_create_time = cached
                try:
                    if abs(float(cached_proc.create_time()) - cached_create_time) < 1e-3:
                        self._primed_pids.move_to_end(target_pid)
                        return cached_proc, False
                except psutil.Error:
                    self._primed_pids.pop(target_pid, None)

        if not psutil.pid_exists(target_pid):
            with self._lock:
                self._primed_pids.pop(target_pid, None)
            raise ProcessNotFoundError(
                f"Process with PID {target_pid} does not exist.",
                details={"pid": target_pid},
            )

        try:
            proc = psutil.Process(target_pid)
            create_time = float(proc.create_time())
        except psutil.NoSuchProcess as exc:
            with self._lock:
                self._primed_pids.pop(target_pid, None)
            raise ProcessNotFoundError(
                f"Process with PID {target_pid} terminated before inspection.",
                details={"pid": target_pid},
            ) from exc
        except psutil.AccessDenied as exc:
            raise ProcessAccessDeniedError(
                f"Access denied when inspecting PID {target_pid}.",
                details={"pid": target_pid},
            ) from exc

        with self._lock:
            self._primed_pids[target_pid] = (proc, create_time)
            self._primed_pids.move_to_end(target_pid)
            while len(self._primed_pids) > self._max_primed_pids:
                evict_key = next(
                    (k for k in self._primed_pids if k != self._current_process.pid),
                    None,
                )
                if evict_key is None:
                    break
                self._primed_pids.pop(evict_key, None)

        return proc, True

    def collect(self, pid: int | None = None) -> ResourceMetricsSnapshot:
        """Capture current system and target process resource metrics."""
        t0 = time.perf_counter()
        proc, cpu_warmup = self._resolve_process(pid)

        sys_cpu = float(psutil.cpu_percent(interval=None))
        cpu_logical = psutil.cpu_count(logical=True) or 1
        cpu_physical = psutil.cpu_count(logical=False)
        vmem = psutil.virtual_memory()

        try:
            with proc.oneshot():
                # Keep one cpu_percent(interval=None) call per sample so new PIDs prime here
                # and subsequent polls reuse the cached psutil.Process baseline cleanly.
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
            with self._lock:
                self._primed_pids.pop(proc.pid, None)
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
                cpu_warmup=cpu_warmup,
            ),
        )
