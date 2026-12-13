"""Tests for external PID discovery, validation, permission handling, and termination."""

from __future__ import annotations

import os
import subprocess
import sys

import httpx
import psutil
import pytest


async def test_process_discovery_includes_current_process(async_client: httpx.AsyncClient) -> None:
    resp = await async_client.get("/api/v1/processes")
    assert resp.status_code == 200
    processes = resp.json()
    assert len(processes) >= 1
    current = [p for p in processes if p["pid"] == os.getpid()]
    assert len(current) == 1
    assert current[0]["is_current_process"] is True
    assert current[0]["accessible"] is True
    assert "ppid" in current[0]


async def test_pid_validation_errors(async_client: httpx.AsyncClient) -> None:
    # Non-positive PID -> custom InvalidPidError (400)
    resp_zero = await async_client.get("/api/v1/processes/0")
    assert resp_zero.status_code == 400
    assert resp_zero.json()["error"]["code"] == "invalid_pid"

    resp_neg = await async_client.get("/api/v1/processes/-42")
    assert resp_neg.status_code == 400
    assert resp_neg.json()["error"]["code"] == "invalid_pid"

    # Non-integer PID -> FastAPI request validation (422)
    resp_alpha = await async_client.get("/api/v1/processes/notapid")
    assert resp_alpha.status_code == 422
    assert resp_alpha.json()["error"]["code"] == "request_validation_error"

    # Non-existent PID -> ProcessNotFoundError (404)
    resp_missing = await async_client.get("/api/v1/processes/99999999")
    assert resp_missing.status_code == 404
    assert resp_missing.json()["error"]["code"] == "process_not_found"


async def test_self_process_stack_sampling(async_client: httpx.AsyncClient) -> None:
    pid = os.getpid()
    meta_resp = await async_client.get(f"/api/v1/processes/{pid}")
    assert meta_resp.status_code == 200
    meta = meta_resp.json()
    assert meta["is_current_process"] is True
    assert meta["is_python_process"] is True
    assert meta["stack_sampling_supported"] is True
    assert meta["stack_sampling_mechanism"] == "self_current_frames"

    stack_resp = await async_client.post(
        f"/api/v1/processes/{pid}/stack-samples",
        json={"sample_count": 2, "interval_ms": 20, "max_frames": 16},
    )
    assert stack_resp.status_code == 200
    batch = stack_resp.json()
    assert batch["pid"] == pid
    assert batch["mechanism"] == "self_current_frames"
    assert batch["collected_samples"] == 2
    assert len(batch["samples"]) == 2
    assert len(batch["samples"][0]["threads"]) >= 1
    assert len(batch["samples"][0]["threads"][0]["frames"]) >= 1


async def test_external_python_process_metadata_and_termination(
    async_client: httpx.AsyncClient,
) -> None:
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(15)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        meta_resp = await async_client.get(f"/api/v1/processes/{proc.pid}")
        assert meta_resp.status_code == 200
        meta = meta_resp.json()
        assert meta["pid"] == proc.pid
        assert meta["is_current_process"] is False
        assert meta["is_python_process"] is True
        assert meta["memory_rss_bytes"] > 0
        assert meta["num_threads"] >= 1

        # On Python <3.15 without py-spy, external stack attachment must honestly report 501.
        if not meta["stack_sampling_supported"]:
            stack_resp = await async_client.post(
                f"/api/v1/processes/{proc.pid}/stack-samples",
                json={"sample_count": 1, "interval_ms": 50},
            )
            assert stack_resp.status_code == 501
            assert stack_resp.json()["error"]["code"] == "unsupported_external_attachment"
    finally:
        proc.terminate()
        proc.wait(timeout=5)

    # After termination, process lookup must fail with 404.
    after_resp = await async_client.get(f"/api/v1/processes/{proc.pid}")
    assert after_resp.status_code == 404
    assert after_resp.json()["error"]["code"] == "process_not_found"


async def test_process_permission_error_handling(
    async_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_pid = 424242

    monkeypatch.setattr(psutil, "pid_exists", lambda pid: pid == fake_pid)

    class DeniedProcess:
        def __init__(self, pid: int) -> None:
            self.pid = pid

        def status(self) -> str:
            raise psutil.AccessDenied(pid=self.pid)

        def name(self) -> str:
            raise psutil.AccessDenied(pid=self.pid)

    monkeypatch.setattr(psutil, "Process", DeniedProcess)

    resp = await async_client.get(f"/api/v1/processes/{fake_pid}")
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "process_access_denied"
