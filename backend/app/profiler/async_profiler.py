"""Asyncio task discovery, lifecycle tracking, event-loop lag & blocker detection."""

from __future__ import annotations

import asyncio
import contextlib
import linecache
import logging
import time
import weakref
from collections import OrderedDict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from app.models.schemas import (
    AsyncBlockerEvent,
    AsyncMetricsSnapshot,
    AsyncTaskInfo,
    StackFrame,
)

logger = logging.getLogger(__name__)


@dataclass
class _TrackedAsyncTask:
    task_id: str
    name: str
    coro_name: str
    state: Literal["pending", "done", "cancelled"]
    first_seen_at: datetime
    last_seen_at: datetime
    first_seen_mono: float
    last_seen_mono: float
    done: bool
    cancelled: bool
    task_ref: weakref.ref[asyncio.Task[Any]] | None = None
    exception_recorded: bool = False
    exception_type: str | None = None
    exception_message: str | None = None
    current_frame: StackFrame | None = None


def _extract_coro_name(task: asyncio.Task) -> str:
    coro = task.get_coro()
    if coro is None:
        return "<none>"
    qualname = getattr(coro, "__qualname__", None) or getattr(coro, "__name__", None)
    if qualname:
        return str(qualname)
    return type(coro).__name__


def _extract_top_frame(task: asyncio.Task) -> StackFrame | None:
    try:
        frames = task.get_stack(limit=1)
        if not frames:
            return None
        frame = frames[0]
        filename = frame.f_code.co_filename
        lineno = frame.f_lineno
        code_line = linecache.getline(filename, lineno).strip() or None
        return StackFrame(
            filename=filename,
            lineno=lineno,
            function=frame.f_code.co_name,
            code_line=code_line,
        )
    except Exception:
        return None


def _format_suspected_task(tracked: _TrackedAsyncTask) -> str:
    loc = (
        f" @ {Path(tracked.current_frame.filename).name}:{tracked.current_frame.lineno}"
        if tracked.current_frame is not None
        else ""
    )
    if tracked.coro_name and tracked.coro_name != tracked.name:
        return f"{tracked.name} ({tracked.coro_name}){loc}"
    return f"{tracked.name}{loc}"


class AsyncProfiler:
    """Monitors an asyncio event loop for lag, blockers, task lifecycles, and exceptions."""

    def __init__(
        self,
        *,
        probe_interval_ms: int = 100,
        lag_threshold_ms: float = 50.0,
        max_samples: int = 500,
        max_tracked_tasks: int = 500,
    ) -> None:
        self._probe_interval_ms = max(20, probe_interval_ms)
        self._lag_threshold_ms = max(1.0, lag_threshold_ms)
        self._max_samples = max(10, max_samples)
        self._max_tracked_tasks = max(20, max_tracked_tasks)

        self._loop: asyncio.AbstractEventLoop | None = None
        self._probe_task: asyncio.Task[None] | None = None
        self._running = False

        self._lag_history: deque[float] = deque(maxlen=self._max_samples)
        self._blockers: deque[AsyncBlockerEvent] = deque(maxlen=self._max_samples)
        self._tasks: OrderedDict[str, _TrackedAsyncTask] = OrderedDict()
        self._hooked_tasks: weakref.WeakSet[asyncio.Task[Any]] = weakref.WeakSet()

        self._current_lag_ms: float = 0.0
        self._max_lag_ms: float = 0.0
        self._last_probe_overhead_ms: float = 0.0
        self._total_tasks_tracked: int = 0
        self._completed_tasks_count: int = 0
        self._failed_tasks_count: int = 0
        self._blocker_events_count: int = 0

    @property
    def is_running(self) -> bool:
        return self._running and self._probe_task is not None and not self._probe_task.done()

    @property
    def lag_threshold_ms(self) -> float:
        return self._lag_threshold_ms

    @lag_threshold_ms.setter
    def lag_threshold_ms(self, value: float) -> None:
        self._lag_threshold_ms = max(1.0, float(value))

    @property
    def probe_interval_ms(self) -> int:
        return self._probe_interval_ms

    @probe_interval_ms.setter
    def probe_interval_ms(self, value: int) -> None:
        self._probe_interval_ms = max(20, int(value))

    def start(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        """Start background event-loop lag probe on the active loop."""
        if self.is_running:
            return
        self._loop = loop or asyncio.get_running_loop()
        self._running = True
        self._probe_task = self._loop.create_task(
            self._probe_loop(),
            name="tachyon-async-lag-probe",
        )

    async def stop(self) -> None:
        """Stop background event-loop probe cleanly."""
        self._running = False
        if self._probe_task is not None:
            self._probe_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._probe_task
            self._probe_task = None

    async def _probe_loop(self) -> None:
        """Periodically measure event-loop scheduling lag and record blocker events."""
        while self._running:
            interval_sec = self._probe_interval_ms / 1000.0
            expected_wake = time.perf_counter() + interval_sec
            await asyncio.sleep(interval_sec)
            wake_time = time.perf_counter()

            t_overhead_start = wake_time
            lag_ms = max(0.0, (wake_time - expected_wake) * 1000.0)
            self._current_lag_ms = round(lag_ms, 3)
            self._lag_history.append(self._current_lag_ms)
            if self._current_lag_ms > self._max_lag_ms:
                self._max_lag_ms = self._current_lag_ms

            try:
                self.scan_tasks(extract_frames=False)
            except Exception:
                logger.exception("Async task scan failed inside probe loop.")

            if lag_ms >= self._lag_threshold_ms:
                suspected = [
                    _format_suspected_task(t)
                    for t in self._tasks.values()
                    if t.state == "pending" and t.name != "tachyon-async-lag-probe"
                ][:20]
                event = AsyncBlockerEvent(
                    detected_at=datetime.now(timezone.utc),
                    lag_ms=round(lag_ms, 3),
                    threshold_ms=self._lag_threshold_ms,
                    active_task_count=sum(1 for t in self._tasks.values() if t.state == "pending"),
                    suspected_tasks=suspected,
                )
                self._blockers.append(event)
                self._blocker_events_count += 1

            self._last_probe_overhead_ms = round(
                (time.perf_counter() - t_overhead_start) * 1000.0, 3
            )

    def scan_tasks(self, *, extract_frames: bool = True) -> None:
        """Discover all tasks on the target loop and update lifecycle states."""
        loop = self._loop
        if loop is None or loop.is_closed():
            try:
                loop = asyncio.get_running_loop()
                self._loop = loop
            except RuntimeError:
                return

        now_utc = datetime.now(timezone.utc)
        now_mono = time.perf_counter()
        live_tasks = asyncio.all_tasks(loop)
        live_ids: set[str] = set()

        for task in live_tasks:
            task_id = str(id(task))
            live_ids.add(task_id)
            done = task.done()
            cancelled = task.cancelled()
            state: Literal["pending", "done", "cancelled"] = (
                "cancelled" if cancelled else ("done" if done else "pending")
            )

            exc_type: str | None = None
            exc_msg: str | None = None
            if done and not cancelled:
                try:
                    exc = task.exception()
                    if exc is not None:
                        exc_type = type(exc).__name__
                        exc_msg = str(exc)[:300]
                except Exception:
                    pass

            top_frame = None if (done or not extract_frames) else _extract_top_frame(task)
            existing = self._tasks.get(task_id)
            if task not in self._hooked_tasks:
                self._hooked_tasks.add(task)
                if not done:
                    task.add_done_callback(self._on_task_done)

            if existing is None:
                self._total_tasks_tracked += 1
                tracked = _TrackedAsyncTask(
                    task_id=task_id,
                    name=task.get_name(),
                    coro_name=_extract_coro_name(task),
                    state=state,
                    first_seen_at=now_utc,
                    last_seen_at=now_utc,
                    first_seen_mono=now_mono,
                    last_seen_mono=now_mono,
                    done=done,
                    cancelled=cancelled,
                    task_ref=weakref.ref(task),
                    exception_recorded=(exc_type is not None),
                    exception_type=exc_type,
                    exception_message=exc_msg,
                    current_frame=top_frame,
                )
                self._tasks[task_id] = tracked
                if done:
                    self._completed_tasks_count += 1
                    if exc_type is not None:
                        self._failed_tasks_count += 1
            else:
                was_done = existing.done
                existing.name = task.get_name()
                existing.state = state
                existing.last_seen_at = now_utc
                existing.last_seen_mono = now_mono
                existing.done = done
                existing.cancelled = cancelled
                existing.current_frame = top_frame
                if exc_type is not None:
                    existing.exception_type = exc_type
                    existing.exception_message = exc_msg
                if not was_done and done:
                    self._completed_tasks_count += 1
                if exc_type is not None and not existing.exception_recorded:
                    existing.exception_recorded = True
                    self._failed_tasks_count += 1
                self._tasks.move_to_end(task_id)

        # Tasks that disappeared from asyncio.all_tasks() between scans have completed.
        for task_id, tracked in list(self._tasks.items()):
            if task_id not in live_ids:
                task_obj = tracked.task_ref() if tracked.task_ref is not None else None
                if task_obj is not None and task_obj.done():
                    self._finalize_tracked_task(tracked, task_obj, now_utc=now_utc, now_mono=now_mono)
                elif not tracked.done:
                    tracked.done = True
                    tracked.state = "done"
                    tracked.last_seen_at = now_utc
                    tracked.last_seen_mono = now_mono
                    tracked.current_frame = None
                    self._completed_tasks_count += 1

        # Keep bounded task history by evicting oldest completed tasks first.
        while len(self._tasks) > self._max_tracked_tasks:
            evict_id = next(
                (tid for tid, t in self._tasks.items() if t.done),
                next(iter(self._tasks)),
            )
            self._tasks.pop(evict_id, None)

    def _on_task_done(self, task: asyncio.Task[Any]) -> None:
        """Capture exact completion state and exception metadata when a tracked task finishes."""
        tracked = self._tasks.get(str(id(task)))
        if tracked is None:
            return
        self._finalize_tracked_task(
            tracked,
            task,
            now_utc=datetime.now(timezone.utc),
            now_mono=time.perf_counter(),
        )

    def _finalize_tracked_task(
        self,
        tracked: _TrackedAsyncTask,
        task: asyncio.Task[Any],
        *,
        now_utc: datetime,
        now_mono: float,
    ) -> None:
        """Idempotently record task completion, cancellation, and exception details."""
        cancelled = task.cancelled()
        exc_type: str | None = None
        exc_msg: str | None = None
        if not cancelled:
            try:
                exc = task.exception()
                if exc is not None:
                    exc_type = type(exc).__name__
                    exc_msg = str(exc)[:300]
            except Exception:
                pass

        was_done = tracked.done
        tracked.done = True
        tracked.cancelled = cancelled
        tracked.state = "cancelled" if cancelled else "done"
        tracked.last_seen_at = now_utc
        tracked.last_seen_mono = now_mono
        tracked.current_frame = None
        if exc_type is not None:
            tracked.exception_type = exc_type
            tracked.exception_message = exc_msg

        if not was_done:
            self._completed_tasks_count += 1
        if exc_type is not None and not tracked.exception_recorded:
            tracked.exception_recorded = True
            self._failed_tasks_count += 1

    def collect_snapshot(
        self,
        *,
        include_completed: bool = True,
        task_limit: int = 100,
        extract_frames: bool = True,
    ) -> AsyncMetricsSnapshot:
        """Scan current tasks and return an immutable snapshot of async profiler state."""
        t0 = time.perf_counter()
        self.scan_tasks(extract_frames=extract_frames)

        avg_lag = (
            round(sum(self._lag_history) / len(self._lag_history), 3)
            if self._lag_history
            else 0.0
        )

        selected_tasks: list[AsyncTaskInfo] = []
        # Return newest/active tasks first.
        for tracked in reversed(self._tasks.values()):
            if not include_completed and tracked.done:
                continue
            selected_tasks.append(
                AsyncTaskInfo(
                    task_id=tracked.task_id,
                    name=tracked.name,
                    coro_name=tracked.coro_name,
                    state=tracked.state,
                    first_seen_at=tracked.first_seen_at,
                    last_seen_at=tracked.last_seen_at,
                    observed_duration_ms=round(
                        max(0.0, (tracked.last_seen_mono - tracked.first_seen_mono) * 1000.0), 3
                    ),
                    done=tracked.done,
                    cancelled=tracked.cancelled,
                    exception_type=tracked.exception_type,
                    exception_message=tracked.exception_message,
                    current_frame=tracked.current_frame,
                )
            )
            if len(selected_tasks) >= task_limit:
                break

        active_count = sum(1 for t in self._tasks.values() if t.state == "pending")
        overhead_ms = round(
            max(self._last_probe_overhead_ms, (time.perf_counter() - t0) * 1000.0), 3
        )

        return AsyncMetricsSnapshot(
            captured_at=datetime.now(timezone.utc),
            loop_running=self.is_running,
            probe_interval_ms=float(self._probe_interval_ms),
            current_lag_ms=self._current_lag_ms,
            max_lag_ms=self._max_lag_ms,
            avg_lag_ms=avg_lag,
            lag_threshold_ms=self._lag_threshold_ms,
            active_task_count=active_count,
            total_tasks_tracked=self._total_tasks_tracked,
            completed_tasks_count=self._completed_tasks_count,
            failed_tasks_count=self._failed_tasks_count,
            blocker_events_count=self._blocker_events_count,
            profiler_overhead_ms=overhead_ms,
            tasks=selected_tasks,
            recent_blockers=list(self._blockers)[-25:],
        )

    def reset_stats(self) -> None:
        """Reset accumulated lag/blocker counters (useful between isolated experiments)."""
        self._lag_history.clear()
        self._blockers.clear()
        self._current_lag_ms = 0.0
        self._max_lag_ms = 0.0
        self._blocker_events_count = 0
