"""Tests for health-check and runtime capability endpoints."""

from __future__ import annotations

import os
import platform

import httpx


async def test_health_endpoints(async_client: httpx.AsyncClient) -> None:
    resp_v1 = await async_client.get("/api/v1/health")
    assert resp_v1.status_code == 200
    payload = resp_v1.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "TachyonPulse"
    assert payload["database_connected"] is True
    assert payload["database_wal_enabled"] is True
    assert payload["async_profiler_running"] is True
    assert payload["uptime_seconds"] >= 0.0

    resp_root = await async_client.get("/health")
    assert resp_root.status_code == 200
    assert resp_root.json()["status"] == "ok"


async def test_capabilities_endpoint(async_client: httpx.AsyncClient) -> None:
    resp = await async_client.get("/api/v1/capabilities")
    assert resp.status_code == 200
    data = resp.json()
    assert data["python_version"] == platform.python_version()
    assert data["pid"] == os.getpid()
    assert data["psutil_available"] is True
    assert data["sys_current_frames_available"] is True
    assert data["tachyon_sampling_implemented"] is False
    assert isinstance(data["is_elevated"], bool)
    assert "self_current_frames" in data["in_process_stack_mechanisms"]
    assert "self_current_frames" in data["external_stack_mechanisms"]
    assert isinstance(data["limitations"], list)
