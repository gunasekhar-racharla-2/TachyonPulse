"""Tests for thread monitoring, psutil resource metrics, and concurrent collection."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import httpx
import psutil
import pytest

from app.profiler.resource_monitor import ResourceMonitor


async def test_thread_monitoring_and_lifecycle(async_client: httpx.AsyncClient) -> None:
    started_evt = threading.Event()
    stop_evt = threading.Event()

    def worker() -> None:
        started_evt.set()
        stop_evt.wait(timeout=5.0)

    t = threading.Thread(target=worker, name="tp-test-worker-thread", daemon=True)
    t.start()
    assert started_evt.wait(timeout=2.0)

    try:
        resp = await async_client.get("/api/v1/profiler/threads?include_dumps=true")
        assert resp.status_code == 200
        data = resp.json()
        assert data["active_thread_count"] >= 2
        names = [item["name"] for item in data["threads"]]
        assert "tp-test-worker-thread" in names
        dumps = [d for d in data["thread_dumps"] if d["name"] == "tp-test-worker-thread"]
        assert len(dumps) == 1
        assert len(dumps[0]["frames"]) >= 1
    finally:
        stop_evt.set()
        t.join(timeout=2.0)

    after_resp = await async_client.get("/api/v1/profiler/threads?include_dumps=false")
    assert after_resp.status_code == 200
    after_data = after_resp.json()
    assert after_data["terminated_threads_seen"] >= 1


async def test_resource_metrics_collection(async_client: httpx.AsyncClient) -> None:
    resp = await async_client.get("/api/v1/profiler/resources")
    assert resp.status_code == 200
    data = resp.json()
    assert data["system"]["cpu_count_logical"] >= 1
    assert data["system"]["memory_total_bytes"] > 0
    assert data["process"]["pid"] == os.getpid()
    assert data["process"]["memory_rss_bytes"] > 0
    assert data["process"]["num_threads"] >= 1
    assert data["process"]["uptime_seconds"] >= 0.0
    assert data["collection_overhead_ms"] >= 0.0


async def test_concurrent_collection_safety(async_client: httpx.AsyncClient) -> None:
    requests = [
        async_client.get("/api/v1/profiler/async"),
        async_client.get("/api/v1/profiler/threads"),
        async_client.get("/api/v1/profiler/resources"),
    ] * 4
    responses = await asyncio.gather(*requests)
    assert all(r.status_code == 200 for r in responses)


def test_resource_monitor_bounded_primed_cache_and_external_cpu_warmup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monitor = ResourceMonitor(max_primed_pids=16)

    class _FakeProc:
        def __init__(self, pid: int) -> None:
            self.pid = pid

        def status(self) -> str:
            return "running"

        def create_time(self) -> float:
            return 1000.0 + self.pid

    monkeypatch.setattr(psutil, "pid_exists", lambda pid: True)
    monkeypatch.setattr(psutil, "Process", _FakeProc)

    for fake_pid in range(100000, 100030):
        proc, warmup = monitor._resolve_process(fake_pid)
        assert proc.pid == fake_pid
        assert warmup is True

    assert len(monitor._primed_pids) <= 16
    assert os.getpid() in monitor._primed_pids
    # Second call with same cached PID no longer requires warmup.
    _, second_warmup = monitor._resolve_process(100029)
    assert second_warmup is False


def test_external_subprocess_cpu_warmup_then_real_sample() -> None:
    monitor = ResourceMonitor()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import time\nfor _ in range(40): sum(range(10000))\ntime.sleep(0.5)",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        first = monitor.collect(proc.pid)
        assert first.process.pid == proc.pid
        assert first.process.cpu_warmup is True

        time.sleep(0.15)
        second = monitor.collect(proc.pid)
        assert second.process.cpu_warmup is False
        assert second.process.cpu_percent >= 0.0
    finally:
        proc.terminate()
        proc.wait(timeout=5)
