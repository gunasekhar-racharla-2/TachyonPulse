"""Tests for SQLite persistence, sessions, snapshots, and terminated target handling."""

from __future__ import annotations

import asyncio
import subprocess
import sys

import httpx
import pytest

from app.core.exceptions import StorageError
from app.storage.database import SQLiteDatabase


async def test_session_lifecycle_metrics_and_snapshots(async_client: httpx.AsyncClient) -> None:
    create_resp = await async_client.post(
        "/api/v1/sessions",
        json={
            "name": "integration-session",
            "sample_interval_ms": 80,
            "notes": "Automated persistence check",
        },
    )
    assert create_resp.status_code == 201
    session = create_resp.json()
    session_id = session["id"]
    assert session["status"] == "active"

    # Let the background sampler collect at least one more cycle.
    await asyncio.sleep(0.18)

    snap_resp = await async_client.post(
        "/api/v1/snapshots",
        json={
            "session_id": session_id,
            "label": "mid-run-snapshot",
            "include_thread_dumps": True,
            "include_async_tasks": True,
            "include_resources": True,
        },
    )
    assert snap_resp.status_code == 201
    snapshot = snap_resp.json()
    assert snapshot["session_id"] == session_id
    assert "resources" in snapshot["payload"]
    assert "async" in snapshot["payload"]
    assert "threads" in snapshot["payload"]

    get_snap_resp = await async_client.get(f"/api/v1/snapshots/{snapshot['id']}")
    assert get_snap_resp.status_code == 200
    assert get_snap_resp.json()["label"] == "mid-run-snapshot"

    metrics_resp = await async_client.get(f"/api/v1/sessions/{session_id}/metrics")
    assert metrics_resp.status_code == 200
    metrics = metrics_resp.json()
    assert len(metrics) >= 3  # resource + async + thread

    stop_resp = await async_client.post(f"/api/v1/sessions/{session_id}/stop")
    assert stop_resp.status_code == 200
    stopped = stop_resp.json()
    assert stopped["status"] == "stopped"
    assert stopped["stopped_at"] is not None

    detail_resp = await async_client.get(f"/api/v1/sessions/{session_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["session"]["id"] == session_id
    assert len(detail["recent_metrics"]) >= 3
    assert len(detail["snapshots"]) == 1


async def test_session_auto_stops_when_target_terminates(
    async_client: httpx.AsyncClient,
) -> None:
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(10)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        create_resp = await async_client.post(
            "/api/v1/sessions",
            json={
                "name": "external-target-session",
                "target_pid": proc.pid,
                "sample_interval_ms": 75,
            },
        )
        assert create_resp.status_code == 201
        session_id = create_resp.json()["id"]
    finally:
        proc.terminate()
        proc.wait(timeout=5)

    # Wait briefly for the sampler loop to detect process exit and auto-stop cleanly.
    for _ in range(15):
        detail_resp = await async_client.get(f"/api/v1/sessions/{session_id}")
        assert detail_resp.status_code == 200
        if detail_resp.json()["session"]["status"] == "stopped":
            break
        await asyncio.sleep(0.05)

    final_session = (await async_client.get(f"/api/v1/sessions/{session_id}")).json()["session"]
    assert final_session["status"] == "stopped"
    assert "Auto-stopped" in (final_session["notes"] or "")


async def test_missing_session_and_snapshot_return_404(async_client: httpx.AsyncClient) -> None:
    s_resp = await async_client.get("/api/v1/sessions/nonexistent-id")
    assert s_resp.status_code == 404
    assert s_resp.json()["error"]["code"] == "resource_not_found"

    sn_resp = await async_client.get("/api/v1/snapshots/nonexistent-id")
    assert sn_resp.status_code == 404
    assert sn_resp.json()["error"]["code"] == "resource_not_found"


def test_sqlite_uninitialized_error_handling() -> None:
    db = SQLiteDatabase(":memory:")
    with pytest.raises(StorageError):
        db.run_in_tx(lambda conn: conn.execute("SELECT 1;"))
    assert db.ping() is False
