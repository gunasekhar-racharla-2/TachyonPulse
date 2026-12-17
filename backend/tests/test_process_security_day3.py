"""Phase 10 Day 3: Process access controls, redaction, quotas, payload limits, simulator & cProfile guards."""

from __future__ import annotations

import asyncio
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.exceptions import PayloadTooLargeError, QuotaExceededError
from app.main import create_app
from app.profiler.external_pid import redact_cmdline, redact_sensitive_paths
from app.storage.database import SQLiteDatabase
from app.storage.repository import ProfilerRepository


def _provision_team(client: TestClient) -> dict[str, dict[str, str]]:
    """Bootstrap admin and create operator + viewer accounts returning auth header dicts."""
    assert (
        client.post(
            "/api/v1/auth/bootstrap",
            json={"username": "admin_d3", "password": "AdminPassword!2026"},
        ).status_code
        == 201
    )
    admin_tok = client.post(
        "/api/v1/auth/login",
        json={"username": "admin_d3", "password": "AdminPassword!2026"},
    ).json()["access_token"]
    admin_h = {"Authorization": f"Bearer {admin_tok}"}

    for uname, role in [
        ("op_alice", "operator"),
        ("op_bob", "operator"),
        ("viewer_eve", "viewer"),
    ]:
        res = client.post(
            "/api/v1/auth/users",
            headers=admin_h,
            json={"username": uname, "password": "TeamPassword!2026", "role": role},
        )
        assert res.status_code == 201

    def _hdr(u: str) -> dict[str, str]:
        tok = client.post(
            "/api/v1/auth/login",
            json={"username": u, "password": "TeamPassword!2026"},
        ).json()["access_token"]
        return {"Authorization": f"Bearer {tok}"}

    return {
        "admin": admin_h,
        "alice": _hdr("op_alice"),
        "bob": _hdr("op_bob"),
        "viewer": _hdr("viewer_eve"),
    }


def test_cmdline_and_path_redaction_primitives() -> None:
    raw_args = [
        r"C:\Users\alice\AppData\Local\Programs\Python\python.exe",
        r"C:\Users\alice\projects\service.py",
        "--token=supersecret-token-value",
        "--password",
        "hunter2pass",
        "DB_PASSWORD=dbsecret",
        "--dsn=postgresql://svc:topsecret@10.0.0.5:5432/prod",
        "/home/alice/work/config.yaml",
    ]
    cleaned = redact_cmdline(raw_args, redact_paths=True)
    joined = " ".join(cleaned)
    assert "supersecret-token-value" not in joined
    assert "hunter2pass" not in joined
    assert "dbsecret" not in joined
    assert "topsecret" not in joined
    assert "C:\\Users\\alice" not in joined
    assert "/home/alice" not in joined
    assert "--token=<redacted>" in cleaned
    assert "<redacted>" in cleaned
    assert "<user-home>" in cleaned[0]
    assert "--dsn=postgresql://svc:<redacted>@10.0.0.5:5432/prod" in cleaned
    assert redact_sensitive_paths(r"C:\Users\someone\secret.py") == r"<user-home>\secret.py"


def test_pid_policy_enumeration_prevention_and_redaction(tmp_path: Path) -> None:
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import time; time.sleep(20)",
            "--token=my-live-secret-999",
            "--password",
            "pass-live-123",
            r"C:\Users\secretuser\service\main.py",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    settings = Settings(
        environment="test",
        db_path=str(tmp_path / "pid_policy.db"),
        auth_mode="required",
        auth_secret_key="day3-pid-security-test-secret-012345",
        allow_external_pid_monitoring=True,
        redact_sensitive_process_data=True,
    )
    try:
        app = create_app(settings)
        with TestClient(app) as client:
            hdrs = _provision_team(client)

            # Viewer only sees current process in list & is blocked from external or nonexistent PIDs uniformly (403)
            v_list = client.get("/api/v1/processes", headers=hdrs["viewer"])
            assert v_list.status_code == 200
            v_pids = [p["pid"] for p in v_list.json()]
            assert os.getpid() in v_pids
            assert child.pid not in v_pids
            assert v_list.json()[0]["username"] == "<redacted>"

            r_ext_real = client.get(f"/api/v1/processes/{child.pid}", headers=hdrs["viewer"])
            r_ext_fake = client.get("/api/v1/processes/99999991", headers=hdrs["viewer"])
            assert r_ext_real.status_code == 403
            assert r_ext_fake.status_code == 403
            # Uniform message & error code prevents PID enumeration
            assert r_ext_real.json()["error"]["code"] == r_ext_fake.json()["error"]["code"]
            assert r_ext_real.json()["error"]["message"] == r_ext_fake.json()["error"]["message"]
            assert (
                client.get(f"/api/v1/profiler/resources?pid={child.pid}", headers=hdrs["viewer"]).status_code
                == 403
            )

            # Viewer inspecting current runtime receives redacted cmdline & cwd
            v_self = client.get(f"/api/v1/processes/{os.getpid()}", headers=hdrs["viewer"]).json()
            assert v_self["cwd"] == "<redacted>"
            assert v_self["username"] == "<redacted>"
            assert v_self["cmdline"][-1] == "<redacted>"

            # Operator inspects child Python process -> sensitive flags/tokens & paths redacted
            op_meta = client.get(f"/api/v1/processes/{child.pid}", headers=hdrs["alice"])
            assert op_meta.status_code == 200
            op_body = op_meta.json()
            assert op_body["cwd"] == "<redacted>"
            assert op_body["username"] == "<redacted>"
            op_cmd = " ".join(op_body["cmdline"])
            assert "my-live-secret-999" not in op_cmd
            assert "pass-live-123" not in op_cmd
            assert "secretuser" not in op_cmd

            # Admin sees full unredacted process details
            adm_meta = client.get(f"/api/v1/processes/{child.pid}", headers=hdrs["admin"])
            assert adm_meta.status_code == 200
            adm_cmd = " ".join(adm_meta.json()["cmdline"])
            assert "my-live-secret-999" in adm_cmd
            assert adm_meta.json()["username"] is not None

            # Cross-OS-user / protected PID inspection mocked as AccessDenied -> uniform 403
            r_sys = client.get("/api/v1/processes/4", headers=hdrs["alice"])
            if os.name == "nt":
                assert r_sys.status_code == 403
    finally:
        child.terminate()
        child.wait(timeout=5)


def test_operator_blocked_when_external_pid_monitoring_disabled(tmp_path: Path) -> None:
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(10)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    settings = Settings(
        environment="test",
        db_path=str(tmp_path / "pid_locked.db"),
        auth_mode="required",
        auth_secret_key="day3-external-disabled-secret-012345",
        allow_external_pid_monitoring=False,
    )
    try:
        app = create_app(settings)
        with TestClient(app) as client:
            hdrs = _provision_team(client)
            op_procs = client.get("/api/v1/processes", headers=hdrs["alice"]).json()
            assert [p["pid"] for p in op_procs] == [os.getpid()]
            assert client.get(f"/api/v1/processes/{child.pid}", headers=hdrs["alice"]).status_code == 403
            assert (
                client.post(
                    "/api/v1/sessions",
                    headers=hdrs["alice"],
                    json={"name": "blocked-ext", "target_pid": child.pid},
                ).status_code
                == 403
            )
    finally:
        child.terminate()
        child.wait(timeout=5)


async def test_session_per_user_global_concurrent_quotas_and_stale_recovery(tmp_path: Path) -> None:
    db_file = tmp_path / "quotas.db"
    settings = Settings(
        environment="test",
        db_path=str(db_file),
        auth_mode="required",
        auth_secret_key="day3-quota-concurrency-secret-012345",
        max_active_sessions_per_user=2,
        max_active_sessions_global=3,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Provision users asynchronously
            assert (
                await client.post(
                    "/api/v1/auth/bootstrap",
                    json={"username": "admin_q", "password": "AdminPassword!2026"},
                )
            ).status_code == 201
            adm_tok = (
                await client.post(
                    "/api/v1/auth/login",
                    json={"username": "admin_q", "password": "AdminPassword!2026"},
                )
            ).json()["access_token"]
            adm_h = {"Authorization": f"Bearer {adm_tok}"}
            for u, role in [("u_alice", "operator"), ("u_bob", "operator"), ("u_viewer", "viewer")]:
                await client.post(
                    "/api/v1/auth/users",
                    headers=adm_h,
                    json={"username": u, "password": "TeamPassword!2026", "role": role},
                )
            alice_h = {
                "Authorization": f"Bearer {(await client.post('/api/v1/auth/login', json={'username': 'u_alice', 'password': 'TeamPassword!2026'})).json()['access_token']}"
            }
            bob_h = {
                "Authorization": f"Bearer {(await client.post('/api/v1/auth/login', json={'username': 'u_bob', 'password': 'TeamPassword!2026'})).json()['access_token']}"
            }
            viewer_h = {
                "Authorization": f"Bearer {(await client.post('/api/v1/auth/login', json={'username': 'u_viewer', 'password': 'TeamPassword!2026'})).json()['access_token']}"
            }

            # Viewer cannot create profiling sessions (403)
            assert (
                await client.post("/api/v1/sessions", headers=viewer_h, json={"name": "v-denied"})
            ).status_code == 403

            # Concurrent quota storm: fire 5 concurrent creates for Alice (per-user cap=2) -> strictly 2 succeed (201), 3 rejected (429)
            results = await asyncio.gather(
                *(
                    client.post(
                        "/api/v1/sessions",
                        headers=alice_h,
                        json={"name": f"alice-race-{i}", "sample_interval_ms": 500},
                    )
                    for i in range(5)
                )
            )
            statuses = sorted(r.status_code for r in results)
            assert statuses == [201, 201, 429, 429, 429]
            created_alice = [r.json()["id"] for r in results if r.status_code == 201]

            # Bob can start 1 session (global active=3), 2nd Bob session hits global cap=3 (429)
            b1 = await client.post("/api/v1/sessions", headers=bob_h, json={"name": "bob-1"})
            assert b1.status_code == 201
            b2 = await client.post("/api/v1/sessions", headers=bob_h, json={"name": "bob-2"})
            assert b2.status_code == 429

            # Stopping one Alice session frees both global & Alice quota (stopped session never counts!)
            assert (
                await client.post(f"/api/v1/sessions/{created_alice[0]}/stop", headers=alice_h)
            ).status_code == 200
            a3 = await client.post("/api/v1/sessions", headers=alice_h, json={"name": "alice-after-stop"})
            assert a3.status_code == 201

    # Simulate an unclean crash leaving stale active rows in SQLite; restart auto-stops them so quota is freed!
    conn = sqlite3.connect(str(db_file))
    # Graceful lifespan exit already stopped sessions; re-mark Bob's session active to simulate SIGKILL/crash
    conn.execute("UPDATE profiling_sessions SET status = 'active', stopped_at = NULL WHERE name = 'bob-1'")
    conn.commit()
    active_before = conn.execute("SELECT COUNT(*) FROM profiling_sessions WHERE status = 'active'").fetchone()[0]
    assert active_before == 1
    conn.close()

    app2 = create_app(settings)
    async with app2.router.lifespan_context(app2):
        conn2 = sqlite3.connect(str(db_file))
        active_after = conn2.execute("SELECT COUNT(*) FROM profiling_sessions WHERE status = 'active'").fetchone()[0]
        conn2.close()
        assert active_after == 0


def test_snapshot_payload_size_and_http_body_and_export_path_protection(tmp_path: Path) -> None:
    db_file = tmp_path / "snap_guard.db"
    settings = Settings(
        environment="test",
        db_path=str(db_file),
        auth_mode="required",
        auth_secret_key="day3-snapshot-size-limit-secret-0123",
        max_request_body_bytes=4096,
        max_snapshot_payload_bytes=2048,
        max_snapshots_per_user=5,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        hdrs = _provision_team(client)

        # Oversized HTTP request body > 4096B -> immediate 413 Payload Too Large before JSON parsing
        oversized = client.post(
            "/api/v1/snapshots",
            headers=hdrs["alice"],
            json={"label": "ok", "extra": "x" * 6000},
        )
        assert oversized.status_code == 413
        assert oversized.json()["error"]["code"] == "payload_too_large"

        # Valid snapshot succeeds
        ok_snap = client.post(
            "/api/v1/snapshots",
            headers=hdrs["alice"],
            json={"label": "valid-snap", "include_thread_dumps": False, "include_async_tasks": False},
        )
        assert ok_snap.status_code == 201

        # Path traversal attempt in export route fails cleanly
        assert (
            client.get(
                "/api/v1/snapshots/..%2F..%2Fetc%2Fpasswd/export?format=json",
                headers=hdrs["alice"],
            ).status_code
            == 404
        )
        assert (
            client.get(
                "/api/v1/sessions/bad;name/export?format=html",
                headers=hdrs["alice"],
            ).status_code
            == 404
        )

    # Repository serialized payload size limit (512 KB default, 2048B here) & per-user quota check
    db = SQLiteDatabase(db_file)
    db.initialize()
    repo = ProfilerRepository(db)
    with pytest.raises(PayloadTooLargeError):
        repo.create_snapshot(
            session_id=None,
            label="huge-snap",
            snapshot_type="manual",
            pid=os.getpid(),
            metadata={},
            payload={"blob": "Z" * 3000},
            max_payload_bytes=2048,
        )
    # Alice exhausts snapshot quota=5 cleanly without blocking Bob's quota
    for i in range(6):
        if i < 4:  # 1 already created above
            repo.create_snapshot(
                session_id=None,
                label=f"s-{i}",
                snapshot_type="manual",
                pid=os.getpid(),
                metadata={},
                payload={"ok": i},
                owner_id="alice-quota-user",
                max_payload_bytes=2048,
                max_snapshots_per_user=4,
            )
    with pytest.raises(QuotaExceededError):
        repo.create_snapshot(
            session_id=None,
            label="over-quota",
            snapshot_type="manual",
            pid=os.getpid(),
            metadata={},
            payload={"ok": 99},
            owner_id="alice-quota-user",
            max_payload_bytes=2048,
            max_snapshots_per_user=4,
        )
    # Bob's separate snapshot quota succeeds independently
    bob_snap = repo.create_snapshot(
        session_id=None,
        label="bob-ok",
        snapshot_type="manual",
        pid=os.getpid(),
        metadata={},
        payload={"ok": 1},
        owner_id="bob-quota-user",
        max_payload_bytes=2048,
        max_snapshots_per_user=4,
    )
    assert bob_snap.owner_id == "bob-quota-user"
    db.close()


async def test_simulator_authorization_budget_responsiveness_and_cprofile_guards(
    tmp_path: Path,
) -> None:
    prod_settings = Settings(
        environment="production",
        db_path=str(tmp_path / "prod_sim.db"),
        auth_mode="required",
        auth_secret_key="day3-prod-simulator-secret-key-01234",
        allow_workload_simulator=False,
    )
    app_prod = create_app(prod_settings)
    async with app_prod.router.lifespan_context(app_prod):
        transport = httpx.ASGITransport(app=app_prod)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Unauthenticated simulator in production -> 401
            assert (await client.post("/api/v1/profiler/async/simulate", json={})).status_code == 401

            await client.post(
                "/api/v1/auth/bootstrap",
                json={"username": "prod_adm", "password": "AdminPassword!2026"},
            )
            adm_h = {
                "Authorization": f"Bearer {(await client.post('/api/v1/auth/login', json={'username': 'prod_adm', 'password': 'AdminPassword!2026'})).json()['access_token']}"
            }
            await client.post(
                "/api/v1/auth/users",
                headers=adm_h,
                json={"username": "prod_op", "password": "TeamPassword!2026", "role": "operator"},
            )
            await client.post(
                "/api/v1/auth/users",
                headers=adm_h,
                json={"username": "prod_view", "password": "TeamPassword!2026", "role": "viewer"},
            )
            op_h = {
                "Authorization": f"Bearer {(await client.post('/api/v1/auth/login', json={'username': 'prod_op', 'password': 'TeamPassword!2026'})).json()['access_token']}"
            }
            view_h = {
                "Authorization": f"Bearer {(await client.post('/api/v1/auth/login', json={'username': 'prod_view', 'password': 'TeamPassword!2026'})).json()['access_token']}"
            }

            # Production disabled simulator -> blocked cleanly even for admin/op/viewer
            assert (await client.post("/api/v1/profiler/async/simulate", headers=view_h, json={})).status_code == 403
            assert (await client.post("/api/v1/profiler/async/simulate", headers=op_h, json={})).status_code == 403
            assert (await client.post("/api/v1/profiler/async/simulate", headers=adm_h, json={})).status_code == 403

            # Viewer cannot run CPU cProfile or stack sampling or async config mutation (403)
            assert (
                await client.post("/api/v1/profiler/cprofile", headers=view_h, json={"duration_sec": 0.1})
            ).status_code == 403
            assert (
                await client.post(f"/api/v1/processes/{os.getpid()}/stack-samples", headers=view_h, json={})
            ).status_code == 403
            assert (
                await client.post("/api/v1/profiler/async/config", headers=view_h, json={"lag_threshold_ms": 40.0})
            ).status_code == 403

            # Operator can run cProfile -> includes overhead_warning; concurrent 2nd cProfile rejected cleanly (429)
            t1 = asyncio.create_task(
                client.post("/api/v1/profiler/cprofile", headers=op_h, json={"duration_sec": 0.35})
            )
            await asyncio.sleep(0.05)
            t2 = await client.post("/api/v1/profiler/cprofile", headers=op_h, json={"duration_sec": 0.2})
            r1 = await t1
            assert r1.status_code == 200
            assert "overhead" in r1.json()["overhead_warning"].lower()
            assert t2.status_code == 429

    # Dev/Test enabled simulator checks admin role, blocking budget limit, synthetic marker & loop responsiveness
    dev_settings = Settings(
        environment="test",
        db_path=str(tmp_path / "dev_sim.db"),
        auth_mode="required",
        auth_secret_key="day3-dev-simulator-secret-key-012345",
        allow_workload_simulator=True,
    )
    app_dev = create_app(dev_settings)
    async with app_dev.router.lifespan_context(app_dev):
        transport = httpx.ASGITransport(app=app_dev)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            await client.post(
                "/api/v1/auth/bootstrap",
                json={"username": "dev_adm", "password": "AdminPassword!2026"},
            )
            adm_h = {
                "Authorization": f"Bearer {(await client.post('/api/v1/auth/login', json={'username': 'dev_adm', 'password': 'AdminPassword!2026'})).json()['access_token']}"
            }
            await client.post(
                "/api/v1/auth/users",
                headers=adm_h,
                json={"username": "dev_op", "password": "TeamPassword!2026", "role": "operator"},
            )
            op_h = {
                "Authorization": f"Bearer {(await client.post('/api/v1/auth/login', json={'username': 'dev_op', 'password': 'TeamPassword!2026'})).json()['access_token']}"
            }

            # Non-admin operator denied (403)
            assert (await client.post("/api/v1/profiler/async/simulate", headers=op_h, json={})).status_code == 403

            # Admin exceeding safe total blocking budget (5 * 500ms = 2500ms > 1500ms) -> 422
            over_budget = await client.post(
                "/api/v1/profiler/async/simulate",
                headers=adm_h,
                json={"blocking_tasks": 5, "blocking_duration_ms": 500},
            )
            assert over_budget.status_code == 422

            # Non-blocking simulation keeps health checks responsive concurrently and sets `simulated=True`
            sim_task = asyncio.create_task(
                client.post(
                    "/api/v1/profiler/async/simulate",
                    headers=adm_h,
                    json={"non_blocking_tasks": 5, "non_blocking_duration_ms": 250, "blocking_tasks": 0},
                )
            )
            await asyncio.sleep(0.05)
            h0 = time.perf_counter()
            health_resp = await client.get("/api/v1/health")
            health_ms = (time.perf_counter() - h0) * 1000.0
            sim_res = await sim_task
            assert health_resp.status_code == 200
            assert health_ms < 200.0
            assert sim_res.status_code == 200
            assert sim_res.json()["simulated"] is True
            assert "synthetic" in sim_res.json()["simulation_notice"].lower()
