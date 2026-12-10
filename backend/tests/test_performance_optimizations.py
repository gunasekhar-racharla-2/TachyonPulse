"""Tests for Task 6 profiling overhead optimizations."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import psutil
import pytest

from app.core.capabilities import detect_capabilities
from app.core.config import Settings
from app.core.exceptions import ResourceNotFoundError
from app.core.ws_manager import LiveStreamManager
from app.profiler.async_profiler import AsyncProfiler
from app.profiler.external_pid import ExternalPidProfiler
from app.profiler.resource_monitor import ResourceMonitor
from app.profiler.thread_profiler import ThreadProfiler
from app.storage.database import SQLiteDatabase
from app.storage.repository import ProfilerRepository


def test_detect_capabilities_cached() -> None:
    detect_capabilities.cache_clear()
    first = detect_capabilities()
    second = detect_capabilities()
    info = detect_capabilities.cache_info()
    assert first == second
    assert info.hits >= 1


def test_repository_record_metrics_batch(tmp_path: Path) -> None:
    db = SQLiteDatabase(tmp_path / "batch_test.db")
    db.initialize()
    repo = ProfilerRepository(db)
    session = repo.create_session(
        name="batch-session",
        target_pid=os.getpid(),
        sample_interval_ms=1000,
    )

    assert repo.record_metrics_batch(session_id=session.id, items=[]) == 0

    now = datetime.now(timezone.utc)
    inserted = repo.record_metrics_batch(
        session_id=session.id,
        items=[
            {
                "recorded_at": now,
                "metric_type": "resource",
                "cpu_percent": 12.5,
                "memory_rss_bytes": 64_000_000,
                "active_threads": 4,
                "payload": {"cpu_percent": 12.5},
            },
            {
                "recorded_at": now,
                "metric_type": "async",
                "event_loop_lag_ms": 1.25,
                "active_async_tasks": 3,
                "payload": {"current_lag_ms": 1.25},
            },
            {
                "recorded_at": now,
                "metric_type": "thread",
                "active_threads": 4,
                "payload": {"active_thread_count": 4},
            },
        ],
    )
    assert inserted == 3
    records = repo.list_metrics(session.id, limit=20)
    assert len(records) == 3
    assert {r.metric_type for r in records} == {"resource", "async", "thread"}

    with pytest.raises(ResourceNotFoundError):
        repo.record_metrics_batch(
            session_id="non-existent-session",
            items=[{"recorded_at": now, "metric_type": "resource", "payload": {}}],
        )


@pytest.mark.asyncio
async def test_async_profiler_extract_frames_flag() -> None:
    profiler = AsyncProfiler(probe_interval_ms=200, lag_threshold_ms=50.0)
    gate = asyncio.Event()

    async def worker_coro() -> None:
        await gate.wait()

    task = asyncio.create_task(worker_coro(), name="opt-frame-check")
    try:
        # Yield once so the task is executing at await gate.wait() and has a Python frame.
        await asyncio.sleep(0)

        snap_no_frames = profiler.collect_snapshot(extract_frames=False)
        target_no_frame = next(t for t in snap_no_frames.tasks if t.name == "opt-frame-check")
        assert target_no_frame.current_frame is None

        snap_with_frames = profiler.collect_snapshot(extract_frames=True)
        target_with_frame = next(t for t in snap_with_frames.tasks if t.name == "opt-frame-check")
        assert target_with_frame.current_frame is not None
        assert target_with_frame.current_frame.function == "worker_coro"
    finally:
        gate.set()
        await task


def test_external_pid_prefilter_and_static_metadata_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeOsProc:
        pid = 999991
        info = {"pid": 999991, "name": "svchost.exe"}

        def exe(self) -> str:
            raise AssertionError("exe() must not be called for non-Python OS processes")

    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: [_FakeOsProc()])
    profiler = ExternalPidProfiler()
    assert profiler.list_python_processes() == []

    monkeypatch.undo()
    meta1 = profiler.get_process_metadata(os.getpid())
    cache_size_after_first = len(profiler._static_meta_cache)
    meta2 = profiler.get_process_metadata(os.getpid())
    assert cache_size_after_first == 1
    assert len(profiler._static_meta_cache) == 1
    assert meta1.pid == meta2.pid == os.getpid()
    assert meta1.cmdline == meta2.cmdline


@pytest.mark.asyncio
async def test_ws_manager_coalesces_serialized_telemetry(tmp_path: Path) -> None:
    settings = Settings(environment="test", db_path=str(tmp_path / "ws_cache.db"))
    db = SQLiteDatabase(tmp_path / "ws_cache.db")
    db.initialize()
    repo = ProfilerRepository(db)
    ext = ExternalPidProfiler()
    res_mon = ResourceMonitor()
    async_prof = AsyncProfiler()
    thread_prof = ThreadProfiler()

    manager = LiveStreamManager(
        settings=settings,
        started_monotonic=0.0,
        database=db,
        repository=repo,
        resource_monitor=res_mon,
        external_pid_profiler=ext,
        async_profiler=async_prof,
        thread_profiler=thread_prof,
    )

    real_build = manager._build_telemetry
    spy_build = AsyncMock(side_effect=real_build)
    manager._build_telemetry = spy_build  # type: ignore[method-assign]

    first_json = await manager._get_serialized_telemetry(os.getpid(), 2000)
    second_json = await manager._get_serialized_telemetry(os.getpid(), 2000)
    third_json = await manager._get_serialized_telemetry(os.getpid(), 1000)

    assert first_json == second_json
    assert spy_build.await_count == 2  # Once for interval=2000 (cached hit on 2nd), once for interval=1000
    assert f'"target_pid":{os.getpid()}' in third_json
