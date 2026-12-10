"""Thread discovery, lifecycle tracking, and safe concurrent stack dump collection."""

from __future__ import annotations

import sys
import threading
import time
import traceback
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone

from app.models.schemas import StackFrame, ThreadDumpEntry, ThreadInfo, ThreadMetricsSnapshot


@dataclass
class _TrackedThreadState:
    key: int
    ident: int | None
    native_id: int | None
    name: str
    daemon: bool
    is_alive: bool
    first_seen_at: datetime
    last_seen_at: datetime
    first_seen_mono: float
    last_seen_mono: float


class ThreadProfiler:
    """Thread-safe active thread monitor and stack dump collector with bounded history."""

    def __init__(self, max_tracked_threads: int = 500) -> None:
        self._lock = threading.Lock()
        self._max_tracked_threads = max(10, max_tracked_threads)
        self._tracked: OrderedDict[int, _TrackedThreadState] = OrderedDict()
        self._total_threads_seen = 0
        self._terminated_threads_seen = 0

    def collect_snapshot(
        self,
        *,
        include_dumps: bool = True,
        max_frames: int = 32,
    ) -> ThreadMetricsSnapshot:
        """Capture active threads, update lifecycle state, and optionally collect thread dumps."""
        t0 = time.perf_counter()
        now_utc = datetime.now(timezone.utc)
        now_mono = time.perf_counter()

        active_threads = list(threading.enumerate())
        raw_frames = sys._current_frames() if include_dumps else {}

        active_idents: set[int] = set()
        thread_dumps: list[ThreadDumpEntry] = []

        with self._lock:
            for thread in active_threads:
                ident = thread.ident
                key = ident if ident is not None else id(thread)
                active_idents.add(key)

                native_id = getattr(thread, "native_id", None)
                alive = thread.is_alive()
                existing = self._tracked.get(key)
                if existing is None:
                    self._total_threads_seen += 1
                    self._tracked[key] = _TrackedThreadState(
                        key=key,
                        ident=ident,
                        native_id=native_id,
                        name=thread.name,
                        daemon=thread.daemon,
                        is_alive=alive,
                        first_seen_at=now_utc,
                        last_seen_at=now_utc,
                        first_seen_mono=now_mono,
                        last_seen_mono=now_mono,
                    )
                else:
                    existing.name = thread.name
                    existing.native_id = native_id
                    existing.daemon = thread.daemon
                    existing.is_alive = alive
                    existing.last_seen_at = now_utc
                    existing.last_seen_mono = now_mono
                    self._tracked.move_to_end(key)

                if include_dumps and ident is not None:
                    frame = raw_frames.get(ident)
                    frames: list[StackFrame] = []
                    if frame is not None:
                        try:
                            extracted = traceback.extract_stack(frame, limit=max_frames)
                            frames = [
                                StackFrame(
                                    filename=entry.filename,
                                    lineno=entry.lineno,
                                    function=entry.name,
                                    code_line=entry.line.strip() if entry.line else None,
                                )
                                for entry in extracted
                            ]
                        except Exception:
                            # Thread frame may unwind concurrently while inspecting; skip safely.
                            frames = []

                    thread_dumps.append(
                        ThreadDumpEntry(
                            ident=ident,
                            native_id=native_id,
                            name=thread.name,
                            daemon=thread.daemon,
                            is_alive=alive,
                            frames=frames,
                        )
                    )

            # Mark previously active threads that are no longer enumerated as terminated.
            for key, state in list(self._tracked.items()):
                if key not in active_idents and state.is_alive:
                    state.is_alive = False
                    state.last_seen_at = now_utc
                    state.last_seen_mono = now_mono
                    self._terminated_threads_seen += 1

            # Evict oldest terminated entries first to keep memory bounded.
            while len(self._tracked) > self._max_tracked_threads:
                evict_key = next(
                    (k for k, st in self._tracked.items() if not st.is_alive),
                    next(iter(self._tracked)),
                )
                self._tracked.pop(evict_key, None)

            thread_infos = [
                ThreadInfo(
                    ident=st.ident,
                    native_id=st.native_id,
                    name=st.name,
                    daemon=st.daemon,
                    is_alive=st.is_alive,
                    first_seen_at=st.first_seen_at,
                    last_seen_at=st.last_seen_at,
                    observed_lifetime_seconds=round(
                        max(0.0, st.last_seen_mono - st.first_seen_mono), 4
                    ),
                )
                for st in self._tracked.values()
                if st.is_alive
            ]
            total_seen = self._total_threads_seen
            terminated_seen = self._terminated_threads_seen

        overhead_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return ThreadMetricsSnapshot(
            captured_at=now_utc,
            active_thread_count=len(active_threads),
            total_threads_seen=total_seen,
            terminated_threads_seen=terminated_seen,
            collection_overhead_ms=overhead_ms,
            threads=thread_infos,
            thread_dumps=thread_dumps,
        )
