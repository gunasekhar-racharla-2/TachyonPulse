"""Tests for hung process detection, automated diagnostic snapshots, lifecycle, and exports."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def _find_unused_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _ControllableHealthServer:
    """Real local HTTP server whose latency can be toggled between fast and hung."""

    def __init__(self) -> None:
        self.delay_sec = 0.0
        self.status_code = 200
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if outer.delay_sec > 0:
                    time.sleep(outer.delay_sec)
                self.send_response(outer.status_code)
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')

            def log_message(self, format: str, *args: object) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_port
        self.url = f"http://127.0.0.1:{self.port}/health"
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="tp-test-health-server",
            daemon=True,
        )

    def __enter__(self) -> _ControllableHealthServer:
        self._thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2.0)


async def test_health_check_timeout_dedup_recovery_and_cooldown(
    async_client: httpx.AsyncClient,
) -> None:
    with _ControllableHealthServer() as srv:
        # Register a watch target pointing at our own PID + controllable health server.
        reg = await async_client.post(
            "/api/v1/incidents/targets",
            json={
                "name": "self-api-target-<script>",
                "pid": os.getpid(),
                "health_url": srv.url,
                "check_interval_ms": 5000,
                "timeout_ms": 80,
                "cooldown_sec": 30.0,
                "failure_threshold": 1,
                "check_event_loop": False,
                "enabled": False,
            },
        )
        assert reg.status_code == 201
        target_id = reg.json()["id"]

        # 1. Healthy check passes cleanly.
        ok_check = await async_client.post(f"/api/v1/incidents/targets/{target_id}/check")
        assert ok_check.status_code == 200
        ok_data = ok_check.json()
        assert ok_data["healthy"] is True
        assert ok_data["process_alive"] is True
        assert ok_data["snapshot_captured"] is False

        # 2. Hang server (>80ms) -> triggers unresponsive_timeout + automated snapshot.
        srv.delay_sec = 0.25
        hang1 = await async_client.post(f"/api/v1/incidents/targets/{target_id}/check")
        assert hang1.status_code == 200
        h1 = hang1.json()
        assert h1["healthy"] is False
        assert h1["process_alive"] is True
        assert h1["failure_kind"] == "unresponsive_timeout"
        assert h1["snapshot_captured"] is True
        assert h1["snapshot_id"] is not None
        incident_id = h1["incident_id"]
        snapshot_id = h1["snapshot_id"]

        # 3. Repeated failure while active -> deduplicated (no duplicate incident/snapshot).
        hang2 = await async_client.post(f"/api/v1/incidents/targets/{target_id}/check")
        assert hang2.status_code == 200
        h2 = hang2.json()
        assert h2["incident_id"] == incident_id
        assert h2["snapshot_captured"] is False

        detail = (await async_client.get(f"/api/v1/incidents/{incident_id}")).json()
        assert detail["incident"]["status"] == "investigating"
        assert detail["incident"]["occurrence_count"] == 2
        assert detail["snapshot"] is not None
        assert "resources" in detail["snapshot"]["payload"]
        assert "async" in detail["snapshot"]["payload"]
        assert "threads" in detail["snapshot"]["payload"]
        assert len(detail["snapshot"]["payload"]["threads"]["thread_dumps"]) >= 1

        # Verify JSON and HTML snapshot export (with XSS escaping).
        json_exp = await async_client.get(f"/api/v1/snapshots/{snapshot_id}/export?format=json")
        assert json_exp.status_code == 200
        assert json_exp.json()["id"] == snapshot_id

        html_exp = await async_client.get(f"/api/v1/snapshots/{snapshot_id}/export?format=html")
        assert html_exp.status_code == 200
        assert "text/html" in html_exp.headers["content-type"]
        assert "<script>" not in html_exp.text
        assert "&lt;script&gt;" in html_exp.text

        # 4. Restore fast health response -> incident auto-recovers.
        srv.delay_sec = 0.0
        rec = await async_client.post(f"/api/v1/incidents/targets/{target_id}/check")
        assert rec.status_code == 200
        assert rec.json()["healthy"] is True

        recovered_inc = (await async_client.get(f"/api/v1/incidents/{incident_id}")).json()[
            "incident"
        ]
        assert recovered_inc["status"] == "recovered"
        assert recovered_inc["recovered_at"] is not None

        # 5. Re-fail inside 30s cooldown -> new incident created without duplicate snapshot storm.
        srv.delay_sec = 0.25
        hang3 = await async_client.post(f"/api/v1/incidents/targets/{target_id}/check")
        assert hang3.status_code == 200
        h3 = hang3.json()
        assert h3["incident_id"] != incident_id
        assert h3["snapshot_captured"] is False

        srv.delay_sec = 0.0
        await async_client.delete(f"/api/v1/incidents/targets/{target_id}")


async def test_distinguishes_crash_network_failure_and_external_limitations(
    async_client: httpx.AsyncClient,
) -> None:
    # A. Alive external Python process + unused port -> network_failure (process_alive=True)
    unused_port = _find_unused_port()
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(15)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        reg_ext = await async_client.post(
            "/api/v1/incidents/targets",
            json={
                "name": "external-worker",
                "pid": proc.pid,
                "health_url": f"http://127.0.0.1:{unused_port}/health",
                "timeout_ms": 200,
                "cooldown_sec": 1.0,
                "check_event_loop": False,
                "enabled": False,
            },
        )
        assert reg_ext.status_code == 201
        ext_id = reg_ext.json()["id"]

        net_res = (
            await async_client.post(f"/api/v1/incidents/targets/{ext_id}/check")
        ).json()
        assert net_res["healthy"] is False
        assert net_res["process_alive"] is True
        assert net_res["failure_kind"] == "network_failure"
        assert net_res["snapshot_captured"] is True

        # Snapshot for external PID must include real resources but honest unavailable_capabilities.
        ext_detail = (
            await async_client.get(f"/api/v1/incidents/{net_res['incident_id']}")
        ).json()
        snap_payload = ext_detail["snapshot"]["payload"]
        assert "resources" in snap_payload
        assert "async" not in snap_payload
        assert "threads" not in snap_payload
        assert "async" in snap_payload["unavailable_capabilities"]
        assert "threads" in snap_payload["unavailable_capabilities"]

        # Recover manually so next check can detect crash distinctly.
        await async_client.post(
            f"/api/v1/incidents/{net_res['incident_id']}/status",
            json={"status": "recovered", "note": "Ack"},
        )
    finally:
        proc.terminate()
        proc.wait(timeout=5)

    # B. After external process exits -> failure_kind must be process_crashed (process_alive=False).
    crash_res = (
        await async_client.post(f"/api/v1/incidents/targets/{ext_id}/check")
    ).json()
    assert crash_res["healthy"] is False
    assert crash_res["process_alive"] is False
    assert crash_res["failure_kind"] == "process_crashed"

    await async_client.delete(f"/api/v1/incidents/targets/{ext_id}")


async def test_event_loop_hang_detection_and_snapshot_bounds(
    test_settings: Settings,
) -> None:
    bounded_settings = test_settings.model_copy(
        update={"watchdog_max_diagnostic_snapshots": 2, "watchdog_max_incidents": 10}
    )
    app = create_app(bounded_settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            await client.post(
                "/api/v1/auth/bootstrap",
                json={"username": "hang_admin", "password": "AdminPassword!2026"},
            )
            tok = (
                await client.post(
                    "/api/v1/auth/login",
                    json={"username": "hang_admin", "password": "AdminPassword!2026"},
                )
            ).json()["access_token"]
            client.headers["Authorization"] = f"Bearer {tok}"
            # Lower async probe interval and induce real loop lag.
            await client.post(
                "/api/v1/profiler/async/config",
                json={"lag_threshold_ms": 20.0, "probe_interval_ms": 25},
            )
            reg = await client.post(
                "/api/v1/incidents/targets",
                json={
                    "name": "self-loop-watchdog",
                    "pid": os.getpid(),
                    "timeout_ms": 30,
                    "cooldown_sec": 0.5,
                    "check_event_loop": True,
                    "enabled": False,
                },
            )
            target_id = reg.json()["id"]

            # Simulate a 180ms blocking task -> guaranteed lag > 30ms timeout even on initial 100ms tick.
            await client.post(
                "/api/v1/profiler/async/simulate",
                json={
                    "non_blocking_tasks": 1,
                    "non_blocking_duration_ms": 20,
                    "blocking_tasks": 1,
                    "blocking_duration_ms": 180,
                    "raise_sample_exception": False,
                },
            )
            chk = (
                await client.post(f"/api/v1/incidents/targets/{target_id}/check")
            ).json()
            assert chk["healthy"] is False
            assert chk["failure_kind"] == "event_loop_hang"
            assert chk["snapshot_captured"] is True

            # Verify filtering & search on /api/v1/incidents
            listed = (
                await client.get("/api/v1/incidents?status=investigating&search=self-loop")
            ).json()
            assert len(listed) == 1

            # Verify bounded snapshot pruning helper works cleanly.
            repo = app.state.container.repository
            for i in range(4):
                repo.create_snapshot(
                    session_id=None,
                    label=f"extra-{i}",
                    snapshot_type="diagnostic_hang",
                    pid=os.getpid(),
                    metadata={},
                    payload={},
                )
            repo.prune_diagnostic_snapshots(max_keep=2)
            remaining = repo.list_snapshots(snapshot_type="diagnostic_hang", limit=50)
            assert len(remaining) <= 2


def test_websocket_streams_active_incidents(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        client.post(
            "/api/v1/auth/bootstrap",
            json={"username": "ws_inc_admin", "password": "AdminPassword!2026"},
        )
        login_data = client.post(
            "/api/v1/auth/login",
            json={"username": "ws_inc_admin", "password": "AdminPassword!2026"},
        ).json()
        hdrs = {"Authorization": f"Bearer {login_data['access_token']}"}
        repo = app.state.container.repository
        inc = repo.create_incident(
            target_id="t1",
            target_name="ws-alert-target",
            pid=os.getpid(),
            health_url=None,
            status="investigating",
            severity="critical",
            failure_kind="unresponsive_timeout",
            detection_reason="Simulated timeout for WS test",
            owner_id=login_data["user"]["id"],
        )
        ticket = client.post("/api/v1/auth/ws-ticket", headers=hdrs).json()["ticket"]
        with client.websocket_connect(f"/api/v1/ws/metrics?ticket={ticket}") as ws:
            msg = ws.receive_json()
            assert msg["type"] == "telemetry"
            assert any(item["id"] == inc.id for item in msg["active_incidents"])


def test_watch_targets_persist_and_restore_across_restart(test_settings: Settings) -> None:
    with _ControllableHealthServer() as srv:
        srv.status_code = 503
        # Session 1: register target, trigger incident, then tear down backend completely.
        app1 = create_app(test_settings)
        with TestClient(app1) as client1:
            client1.post(
                "/api/v1/auth/bootstrap",
                json={"username": "persist_admin", "password": "AdminPassword!2026"},
            )
            tok1 = client1.post(
                "/api/v1/auth/login",
                json={"username": "persist_admin", "password": "AdminPassword!2026"},
            ).json()["access_token"]
            client1.headers.update({"Authorization": f"Bearer {tok1}"})
            created = client1.post(
                "/api/v1/incidents/targets",
                json={
                    "name": "  persisted-service  ",
                    "pid": os.getpid(),
                    "health_url": srv.url,
                    "check_interval_ms": 5000,
                    "timeout_ms": 200,
                    "cooldown_sec": 30.0,
                    "failure_threshold": 1,
                    "check_event_loop": False,
                    "enabled": False,
                },
            )
            assert created.status_code == 201
            target = created.json()
            assert target["name"] == "persisted-service"
            target_id = target["id"]

            chk = client1.post(f"/api/v1/incidents/targets/{target_id}/check")
            assert chk.status_code == 200
            incident_id = chk.json()["incident_id"]
            snapshot_id = chk.json()["snapshot_id"]
            assert incident_id is not None
            assert snapshot_id is not None

            # Also insert one corrupt persisted target row directly to prove safe startup handling.
            app1.state.container.database.run_in_tx(
                lambda conn: conn.execute(
                    """
                    INSERT INTO watch_targets (
                        id, name, pid, health_url, check_interval_ms, timeout_ms, cooldown_sec,
                        failure_threshold, check_event_loop, enabled, consecutive_failures,
                        last_status, created_at, updated_at
                    )
                    VALUES ('bad-row', 'bad-url', NULL, 'ftp://invalid.local', 2000, 500, 30.0, 1, 0, 1, 0, 'pending', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')
                    """
                )
            )

        # Session 2: fresh app instance opening the same SQLite DB must restore valid target & links.
        app2 = create_app(test_settings)
        with TestClient(app2) as client2:
            tok2 = client2.post(
                "/api/v1/auth/login",
                json={"username": "persist_admin", "password": "AdminPassword!2026"},
            ).json()["access_token"]
            client2.headers.update({"Authorization": f"Bearer {tok2}"})
            targets = client2.get("/api/v1/incidents/targets").json()
            assert [t["id"] for t in targets] == [target_id]
            restored = targets[0]
            assert restored["name"] == "persisted-service"
            assert restored["active_incident_id"] == incident_id
            assert restored["last_status"] == "degraded"

            # Recover target cleanly after simulated backend restart.
            srv.status_code = 200
            recovered = client2.post(f"/api/v1/incidents/targets/{target_id}/check").json()
            assert recovered["healthy"] is True
            assert recovered["incident_id"] == incident_id

            detail = client2.get(f"/api/v1/incidents/{incident_id}").json()
            assert detail["incident"]["status"] == "recovered"
            assert detail["snapshot"]["id"] == snapshot_id

            # Delete target and ensure deletion persists across next restart.
            del_resp = client2.delete(f"/api/v1/incidents/targets/{target_id}")
            assert del_resp.status_code == 204

        app3 = create_app(test_settings)
        with TestClient(app3) as client3:
            tok3 = client3.post(
                "/api/v1/auth/login",
                json={"username": "persist_admin", "password": "AdminPassword!2026"},
            ).json()["access_token"]
            client3.headers.update({"Authorization": f"Bearer {tok3}"})
            remaining_ids = [t["id"] for t in client3.get("/api/v1/incidents/targets").json()]
            assert target_id not in remaining_ids
