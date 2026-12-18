"""End-to-end integration tests for TachyonPulse user workflows and live Uvicorn streaming."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
import websockets
from starlette.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def test_e2e_full_profiling_comparison_and_incident_workflow(
    async_client: httpx.AsyncClient,
) -> None:
    """Validate end-to-end session, simulation, snapshot, comparison, and incident flows."""
    # 1. Health, capabilities, and process discovery
    health = await async_client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json()["database_wal_enabled"] is True

    caps = (await async_client.get("/api/v1/capabilities")).json()
    current_pid = caps["pid"]

    processes = (await async_client.get("/api/v1/processes")).json()
    assert any(p["pid"] == current_pid for p in processes)

    # 2. Baseline session: simulate workload, capture manual + cProfile snapshots, stop session
    base_sess_resp = await async_client.post(
        "/api/v1/sessions",
        json={"name": "e2e-baseline", "sample_interval_ms": 100, "notes": "slow build"},
    )
    assert base_sess_resp.status_code == 201
    base_id = base_sess_resp.json()["id"]

    sim_task = asyncio.create_task(
        async_client.post(
            "/api/v1/profiler/async/simulate",
            json={
                "non_blocking_tasks": 2,
                "non_blocking_duration_ms": 40,
                "blocking_tasks": 1,
                "blocking_duration_ms": 80,
                "raise_sample_exception": True,
            },
        )
    )
    base_cprof = await async_client.post(
        "/api/v1/profiler/cprofile",
        json={"duration_sec": 0.25, "top_n": 20, "session_id": base_id},
    )
    sim_res = await sim_task
    assert sim_res.status_code == 200
    assert base_cprof.status_code == 200
    assert base_cprof.json()["snapshot_id"] is not None

    manual_snap_resp = await async_client.post(
        "/api/v1/snapshots",
        json={"session_id": base_id, "label": "e2e-manual-diag"},
    )
    assert manual_snap_resp.status_code == 201
    manual_snap_id = manual_snap_resp.json()["id"]

    stopped_base = await async_client.post(f"/api/v1/sessions/{base_id}/stop")
    assert stopped_base.status_code == 200
    assert stopped_base.json()["status"] == "stopped"

    # 3. Verify historical session browsing, metrics filtering & snapshot inspection/exports
    detail_resp = await async_client.get(f"/api/v1/sessions/{base_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["session"]["id"] == base_id
    assert len(detail_resp.json()["snapshots"]) >= 2

    all_snaps = (await async_client.get("/api/v1/snapshots", params={"session_id": base_id})).json()
    assert any(s["id"] == manual_snap_id for s in all_snaps)

    snap_json_export = await async_client.get(
        f"/api/v1/snapshots/{manual_snap_id}/export",
        params={"format": "json"},
    )
    snap_html_export = await async_client.get(
        f"/api/v1/snapshots/{manual_snap_id}/export",
        params={"format": "html"},
    )
    assert snap_json_export.status_code == 200
    assert snap_html_export.status_code == 200
    assert "e2e-manual-diag" in snap_html_export.text

    # 4. Comparison session & differential report export
    comp_sess_resp = await async_client.post(
        "/api/v1/sessions",
        json={"name": "e2e-optimized", "sample_interval_ms": 100},
    )
    assert comp_sess_resp.status_code == 201
    comp_id = comp_sess_resp.json()["id"]

    comp_cprof = await async_client.post(
        "/api/v1/profiler/cprofile",
        json={"duration_sec": 0.2, "top_n": 20, "session_id": comp_id},
    )
    assert comp_cprof.status_code == 200
    await async_client.post(f"/api/v1/sessions/{comp_id}/stop")

    cmp_resp = await async_client.post(
        "/api/v1/comparisons",
        json={
            "name": "e2e-diff-report",
            "baseline_session_id": base_id,
            "comparison_session_id": comp_id,
        },
    )
    assert cmp_resp.status_code == 201
    cmp_body = cmp_resp.json()
    assert cmp_body["compatibility_status"] == "compatible"
    assert cmp_body["function_comparison_available"] is True

    cmp_html = await async_client.get(f"/api/v1/comparisons/{cmp_body['id']}/report")
    assert cmp_html.status_code == 200
    assert "e2e-diff-report" in cmp_html.text

    # 5. Watchdog incident detection, recovery & clean deletion
    dead_proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(0.05)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    dead_proc.wait(timeout=5)
    target_resp = await async_client.post(
        "/api/v1/incidents/targets",
        json={
            "name": "e2e-exited-worker",
            "pid": dead_proc.pid,
            "timeout_ms": 200,
            "cooldown_sec": 1.0,
            "enabled": False,
        },
    )
    assert target_resp.status_code == 201
    target_id = target_resp.json()["id"]

    check_res = await async_client.post(f"/api/v1/incidents/targets/{target_id}/check")
    assert check_res.status_code == 200
    assert check_res.json()["failure_kind"] == "process_crashed"
    inc_id = check_res.json()["incident_id"]
    assert inc_id is not None

    recovered = await async_client.post(
        f"/api/v1/incidents/{inc_id}/status",
        json={"status": "recovered", "note": "Restarted service in E2E verification."},
    )
    assert recovered.status_code == 200
    assert recovered.json()["status"] == "recovered"

    del_resp = await async_client.delete(f"/api/v1/incidents/targets/{target_id}")
    assert del_resp.status_code == 204


def test_ws_rejects_oversized_control_message(tmp_path: Path) -> None:
    """Ensure oversized inbound WebSocket control payloads return message_too_large error."""
    settings = Settings(
        environment="test",
        db_path=str(tmp_path / "ws_size_test.db"),
        ws_default_interval_ms=500,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        client.post(
            "/api/v1/auth/bootstrap",
            json={"username": "e2e_ws_admin", "password": "AdminPassword!2026"},
        )
        tok = client.post(
            "/api/v1/auth/login",
            json={"username": "e2e_ws_admin", "password": "AdminPassword!2026"},
        ).json()["access_token"]
        ticket = client.post(
            "/api/v1/auth/ws-ticket",
            headers={"Authorization": f"Bearer {tok}"},
        ).json()["ticket"]
        with client.websocket_connect(f"/api/v1/ws/metrics?ticket={ticket}&interval_ms=500") as ws:
            first = ws.receive_json()
            assert first["type"] == "telemetry"

            ws.send_text("x" * 9000)
            err_msg = ws.receive_json()
            assert err_msg["type"] == "error"
            assert err_msg["code"] == "message_too_large"


async def test_live_uvicorn_e2e_concurrent_ws_and_workflow(tmp_path: Path) -> None:
    """Boot a real Uvicorn server process and verify live HTTP + multi-client WS + reconnect."""
    port = _find_free_port()
    db_file = tmp_path / "live_e2e.db"
    backend_dir = Path(__file__).resolve().parents[1]

    env = os.environ.copy()
    env["TACHYON_ENVIRONMENT"] = "test"
    env["TACHYON_LOG_LEVEL"] = "WARNING"
    env["TACHYON_DB_PATH"] = str(db_file)
    env["TACHYON_WATCHDOG_ENABLED"] = "true"

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(backend_dir),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    base_http = f"http://127.0.0.1:{port}"
    ws_base = f"ws://127.0.0.1:{port}/api/v1/ws/metrics?interval_ms=500"

    try:
        # Poll real HTTP /health until live server binds cleanly
        async with httpx.AsyncClient(base_url=base_http, timeout=5.0) as client:
            ready = False
            for _ in range(50):
                try:
                    r = await client.get("/health")
                    if r.status_code == 200:
                        ready = True
                        break
                except httpx.RequestError:
                    pass
                await asyncio.sleep(0.1)
            assert ready, "Live Uvicorn server failed to become healthy within 5s."

            await client.post(
                "/api/v1/auth/bootstrap",
                json={"username": "live_admin", "password": "AdminPassword!2026"},
            )
            login_resp = await client.post(
                "/api/v1/auth/login",
                json={"username": "live_admin", "password": "AdminPassword!2026"},
            )
            assert login_resp.status_code == 200
            client.headers["Authorization"] = f"Bearer {login_resp.json()['access_token']}"

            t1 = (await client.post("/api/v1/auth/ws-ticket")).json()["ticket"]
            t2 = (await client.post("/api/v1/auth/ws-ticket")).json()["ticket"]

            # Two concurrent live WebSocket connections + control ping + reconnect
            async with (
                websockets.connect(f"{ws_base}&ticket={t1}") as ws1,
                websockets.connect(f"{ws_base}&ticket={t2}") as ws2,
            ):
                msg1 = json.loads(await asyncio.wait_for(ws1.recv(), timeout=4.0))
                msg2 = json.loads(await asyncio.wait_for(ws2.recv(), timeout=4.0))
                assert msg1["type"] == "telemetry"
                assert msg2["type"] == "telemetry"

                await ws1.send(json.dumps({"action": "ping"}))
                # Drain telemetry until pong arrives
                got_pong = False
                for _ in range(5):
                    payload = json.loads(await asyncio.wait_for(ws1.recv(), timeout=3.0))
                    if payload.get("type") == "pong":
                        got_pong = True
                        break
                assert got_pong

            # Reconnect after closing first connections using a fresh single-use ticket
            t3 = (await client.post("/api/v1/auth/ws-ticket")).json()["ticket"]
            async with websockets.connect(f"{ws_base}&ticket={t3}") as ws_reconnected:
                reconnected_msg = json.loads(
                    await asyncio.wait_for(ws_reconnected.recv(), timeout=4.0)
                )
                assert reconnected_msg["type"] == "telemetry"
                assert reconnected_msg["target_pid"] > 0

            # Live REST session + snapshot check against running server
            sess = await client.post("/api/v1/sessions", json={"name": "live-tcp-session"})
            assert sess.status_code == 201
            sid = sess.json()["id"]
            snap = await client.post(
                "/api/v1/snapshots",
                json={"session_id": sid, "label": "live-tcp-snap"},
            )
            assert snap.status_code == 201
            assert (await client.post(f"/api/v1/sessions/{sid}/stop")).status_code == 200
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
