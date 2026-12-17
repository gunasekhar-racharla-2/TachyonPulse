"""Controlled asyncio workload simulator for testing lag, blockers, and task exceptions."""

from __future__ import annotations

import asyncio
import contextlib
import time
from datetime import datetime, timezone

from app.core.exceptions import ProfilerValidationError, QuotaExceededError
from app.models.schemas import WorkloadSimulationRequest, WorkloadSimulationResponse
from app.profiler.async_profiler import AsyncProfiler

_MAX_TOTAL_BLOCKING_BUDGET_MS = 1500


class AsyncWorkloadSimulator:
    """Runs bounded non-blocking, blocking, and failing async tasks for profiler validation."""

    def __init__(self, async_profiler: AsyncProfiler) -> None:
        self._async_profiler = async_profiler
        self._lock = asyncio.Lock()

    @staticmethod
    async def _non_blocking_worker(duration_ms: int) -> None:
        await asyncio.sleep(duration_ms / 1000.0)

    @staticmethod
    async def _blocking_worker(duration_ms: int) -> None:
        # Yield briefly first so task discovery sees it, then intentionally block the loop.
        await asyncio.sleep(0.005)
        time.sleep(duration_ms / 1000.0)

    @staticmethod
    async def _failing_worker() -> None:
        await asyncio.sleep(0.01)
        raise RuntimeError("Simulated async task exception for safe profiler inspection.")

    async def run(self, request: WorkloadSimulationRequest) -> WorkloadSimulationResponse:
        """Execute configured simulation tasks with strict budget, lock, and cancel cleanup."""
        total_block_ms = request.blocking_tasks * request.blocking_duration_ms
        if total_block_ms > _MAX_TOTAL_BLOCKING_BUDGET_MS:
            raise ProfilerValidationError(
                f"Total blocking budget ({total_block_ms} ms) exceeds safe limit ({_MAX_TOTAL_BLOCKING_BUDGET_MS} ms).",
                details={"requested_ms": total_block_ms, "max_ms": _MAX_TOTAL_BLOCKING_BUDGET_MS},
            )
        if self._lock.locked():
            raise QuotaExceededError(
                "An async workload simulation is already running.",
                details={"max_concurrent_simulations": 1},
            )

        async with self._lock:
            started_at = datetime.now(timezone.utc)
            t0 = time.perf_counter()
            baseline_blockers = self._async_profiler.collect_snapshot(
                include_completed=False, task_limit=20
            ).blocker_events_count
            baseline_max_lag = self._async_profiler.collect_snapshot(
                include_completed=False, task_limit=20
            ).max_lag_ms

            tasks: list[asyncio.Task[None]] = []
            try:
                for idx in range(request.non_blocking_tasks):
                    tasks.append(
                        asyncio.create_task(
                            self._non_blocking_worker(request.non_blocking_duration_ms),
                            name=f"tp-sim-nonblocking-{idx + 1}",
                        )
                    )
                for idx in range(request.blocking_tasks):
                    tasks.append(
                        asyncio.create_task(
                            self._blocking_worker(request.blocking_duration_ms),
                            name=f"tp-sim-blocking-{idx + 1}",
                        )
                    )
                if request.raise_sample_exception:
                    tasks.append(
                        asyncio.create_task(
                            self._failing_worker(),
                            name="tp-sim-exception-task",
                        )
                    )

                if tasks:
                    # Register newly spawned tasks immediately so short-lived failures are tracked.
                    self._async_profiler.scan_tasks()
                    # Bounded execution timeout prevents runaway task waits.
                    await asyncio.wait_for(
                        asyncio.gather(*tasks, return_exceptions=True),
                        timeout=12.0,
                    )
                    await asyncio.sleep(max(0.02, self._async_profiler.probe_interval_ms / 1000.0))
            finally:
                # Guarantee zero zombie simulation tasks remain after client disconnect or failure.
                for t in tasks:
                    if not t.done():
                        t.cancel()
                if tasks:
                    with contextlib.suppress(Exception):
                        await asyncio.gather(*tasks, return_exceptions=True)

            snap = self._async_profiler.collect_snapshot(include_completed=True, task_limit=50)
            finished_at = datetime.now(timezone.utc)
            wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)

            return WorkloadSimulationResponse(
                started_at=started_at,
                finished_at=finished_at,
                wall_duration_ms=wall_ms,
                non_blocking_tasks_run=request.non_blocking_tasks,
                blocking_tasks_run=request.blocking_tasks,
                exception_task_triggered=request.raise_sample_exception,
                observed_max_lag_ms=max(baseline_max_lag, snap.max_lag_ms),
                blocker_events_detected=max(0, snap.blocker_events_count - baseline_blockers),
            )
