"""Tests for asyncio profiler, event-loop lag detection, workload simulator, and cProfile."""

from __future__ import annotations

import asyncio

import httpx


async def test_async_task_tracking(async_client: httpx.AsyncClient) -> None:
    async def sample_bg_task() -> None:
        await asyncio.sleep(0.25)

    task = asyncio.create_task(sample_bg_task(), name="tp-tracked-worker")
    try:
        resp = await async_client.get("/api/v1/profiler/async")
        assert resp.status_code == 200
        data = resp.json()
        assert data["loop_running"] is True
        assert data["active_task_count"] >= 1
        assert any(t["name"] == "tp-tracked-worker" for t in data["tasks"])
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


async def test_event_loop_lag_detection_and_exception_capture(
    async_client: httpx.AsyncClient,
) -> None:
    # Lower probe interval and lag threshold for deterministic test detection.
    cfg_resp = await async_client.post(
        "/api/v1/profiler/async/config",
        json={"lag_threshold_ms": 20.0, "probe_interval_ms": 30},
    )
    assert cfg_resp.status_code == 200

    sim_resp = await async_client.post(
        "/api/v1/profiler/async/simulate",
        json={
            "non_blocking_tasks": 2,
            "non_blocking_duration_ms": 40,
            "blocking_tasks": 1,
            "blocking_duration_ms": 140,
            "raise_sample_exception": True,
        },
    )
    assert sim_resp.status_code == 200
    sim = sim_resp.json()
    assert sim["non_blocking_tasks_run"] == 2
    assert sim["blocking_tasks_run"] == 1
    assert sim["exception_task_triggered"] is True
    assert sim["observed_max_lag_ms"] >= 40.0
    assert sim["blocker_events_detected"] >= 1

    async_resp = await async_client.get("/api/v1/profiler/async")
    assert async_resp.status_code == 200
    snap = async_resp.json()
    assert snap["failed_tasks_count"] >= 1
    failed_tasks = [t for t in snap["tasks"] if t["exception_type"] == "RuntimeError"]
    assert len(failed_tasks) >= 1
    assert len(snap["recent_blockers"]) >= 1
    assert any(
        "(" in item and ")" in item
        for blocker in snap["recent_blockers"]
        for item in blocker["suspected_tasks"]
    )


async def test_cprofile_bounded_capture(async_client: httpx.AsyncClient) -> None:
    resp = await async_client.post(
        "/api/v1/profiler/cprofile",
        json={"duration_sec": 0.1, "top_n": 10},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["duration_sec"] >= 0.05
    assert data["total_calls"] > 0
    assert len(data["top_functions"]) >= 1

    invalid_resp = await async_client.post(
        "/api/v1/profiler/cprofile",
        json={"duration_sec": 999.0, "top_n": 10},
    )
    assert invalid_resp.status_code == 422
