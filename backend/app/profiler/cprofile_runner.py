"""Bounded on-demand cProfile runner for CPU hotspot inspection."""

from __future__ import annotations

import asyncio
import cProfile
import pstats
import time
from datetime import datetime, timezone

from app.core.exceptions import ProfilerValidationError, QuotaExceededError
from app.models.schemas import CProfileRecord, CProfileRunResponse
from app.profiler.flamegraph import build_flamegraph_from_cprofile


class CProfileRunner:
    """Runs time-boxed cProfile captures without leaving global trace hooks active."""

    def __init__(self, max_duration_sec: float = 10.0) -> None:
        self._max_duration_sec = max_duration_sec
        self._lock = asyncio.Lock()

    async def capture(
        self,
        *,
        duration_sec: float = 1.0,
        top_n: int = 20,
    ) -> CProfileRunResponse:
        """Enable cProfile for a bounded duration and extract top cumulative hotspots."""
        if duration_sec <= 0 or duration_sec > self._max_duration_sec:
            raise ProfilerValidationError(
                f"cProfile duration_sec must be between 0.05 and {self._max_duration_sec}.",
                details={"duration_sec": duration_sec, "max_duration_sec": self._max_duration_sec},
            )

        if self._lock.locked():
            raise QuotaExceededError(
                "A cProfile capture is already in progress.",
                details={"max_concurrent_captures": 1},
            )

        async with self._lock:
            profiler = cProfile.Profile()
            started_at = datetime.now(timezone.utc)
            t0 = time.perf_counter()
            profiler.enable()
            try:
                await asyncio.sleep(duration_sec)
            finally:
                profiler.disable()
            actual_duration = round(time.perf_counter() - t0, 4)
            finished_at = datetime.now(timezone.utc)

            stats = pstats.Stats(profiler)
            stats.sort_stats("cumulative")
            sorted_items = sorted(
                stats.stats.items(),
                key=lambda item: item[1][3],
                reverse=True,
            )[:top_n]

            records: list[CProfileRecord] = []
            for (filename, lineno, func_name), (cc, nc, tt, ct, _) in sorted_items:
                records.append(
                    CProfileRecord(
                        function_name=func_name,
                        filename=filename,
                        lineno=lineno,
                        primitive_calls=int(cc),
                        total_calls=int(nc),
                        total_time_sec=round(float(tt), 6),
                        cumulative_time_sec=round(float(ct), 6),
                    )
                )

            return CProfileRunResponse(
                started_at=started_at,
                finished_at=finished_at,
                duration_sec=actual_duration,
                total_calls=int(getattr(stats, "total_calls", 0)),
                top_functions=records,
                flamegraph=build_flamegraph_from_cprofile(
                    records,
                    duration_sec=actual_duration,
                ),
            )
