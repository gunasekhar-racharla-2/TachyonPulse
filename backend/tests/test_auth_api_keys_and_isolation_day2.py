"""Phase 10 Day 2: API key lifecycle, SQLite online backup/migration, legacy isolation, and IDOR tests."""

from __future__ import annotations

import logging
import os
import shutil
import socket
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.storage.database import LEGACY_UNOWNED_OWNER_ID, SQLiteDatabase

_LEGACY_PRE_DAY2_SCHEMA = """
CREATE TABLE profiling_sessions (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    target_pid INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'stopped')),
    sample_interval_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    stopped_at TEXT,
    notes TEXT
);
CREATE TABLE telemetry_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    metric_type TEXT NOT NULL CHECK (metric_type IN ('resource', 'async', 'thread')),
    cpu_percent REAL,
    memory_rss_bytes INTEGER,
    event_loop_lag_ms REAL,
    active_async_tasks INTEGER,
    active_threads INTEGER,
    payload_json TEXT NOT NULL
);
CREATE TABLE snapshots (
    id TEXT PRIMARY KEY,
    session_id TEXT,
    label TEXT NOT NULL,
    snapshot_type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    pid INTEGER NOT NULL,
    metadata_json TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE TABLE session_comparisons (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    baseline_session_id TEXT NOT NULL,
    comparison_session_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    compatibility_status TEXT NOT NULL,
    overall_status TEXT NOT NULL,
    regression_count INTEGER NOT NULL,
    improvement_count INTEGER NOT NULL,
    result_json TEXT NOT NULL
);
CREATE TABLE incidents (
    id TEXT PRIMARY KEY,
    target_id TEXT NOT NULL,
    target_name TEXT NOT NULL,
    pid INTEGER,
    health_url TEXT,
    status TEXT NOT NULL CHECK (status IN ('detected', 'investigating', 'recovered')),
    severity TEXT NOT NULL CHECK (severity IN ('critical', 'warning', 'info')),
    failure_kind TEXT NOT NULL,
    detection_reason TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    recovered_at TEXT,
    occurrence_count INTEGER NOT NULL DEFAULT 1,
    snapshot_id TEXT,
    capabilities_json TEXT NOT NULL,
    details_json TEXT NOT NULL
);
CREATE TABLE watch_targets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    pid INTEGER,
    health_url TEXT,
    check_interval_ms INTEGER NOT NULL,
    timeout_ms INTEGER NOT NULL,
    cooldown_sec REAL NOT NULL,
    failure_threshold INTEGER NOT NULL,
    check_event_loop INTEGER NOT NULL CHECK (check_event_loop IN (0, 1)),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_checked_at TEXT,
    last_status TEXT NOT NULL DEFAULT 'pending',
    last_latency_ms REAL,
    last_error TEXT,
    active_incident_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _setup_users(client: TestClient) -> tuple[dict[str, str], dict[str, str], dict[str, str], dict[str, str]]:
    """Bootstrap admin and create Alice (operator) and Bob (operator) returning auth headers + user IDs."""
    boot = client.post(
        "/api/v1/auth/bootstrap",
        json={"username": "admin_ops", "password": "AdminPassword!2026"},
    )
    assert boot.status_code == 201
    admin_tok = client.post(
        "/api/v1/auth/login",
        json={"username": "admin_ops", "password": "AdminPassword!2026"},
    ).json()["access_token"]
    admin_h = {"Authorization": f"Bearer {admin_tok}"}

    a_user = client.post(
        "/api/v1/auth/users",
        headers=admin_h,
        json={"username": "alice_op", "password": "AlicePassword!2026", "role": "operator"},
    ).json()
    b_user = client.post(
        "/api/v1/auth/users",
        headers=admin_h,
        json={"username": "bob_op", "password": "BobPassword!2026", "role": "operator"},
    ).json()

    a_tok = client.post(
        "/api/v1/auth/login",
        json={"username": "alice_op", "password": "AlicePassword!2026"},
    ).json()["access_token"]
    b_tok = client.post(
        "/api/v1/auth/login",
        json={"username": "bob_op", "password": "BobPassword!2026"},
    ).json()["access_token"]
    return (
        admin_h,
        {"Authorization": f"Bearer {a_tok}"},
        {"Authorization": f"Bearer {b_tok}"},
        {"admin_id": boot.json()["id"], "alice_id": a_user["id"], "bob_id": b_user["id"]},
    )


def test_api_key_lifecycle_headers_expiration_revocation_and_security(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = tmp_path / "api_keys.db"
    settings = Settings(
        environment="test",
        db_path=str(db_file),
        auth_mode="required",
        auth_secret_key="day2-api-key-test-secret-0123456789",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        admin_h, alice_h, bob_h, ids = _setup_users(client)

        # Operator cannot mint an admin API key (403)
        esc = client.post(
            "/api/v1/auth/api-keys",
            headers=alice_h,
            json={"name": "privesc-key", "role": "admin"},
        )
        assert esc.status_code == 403

        # Create scoped API key for Alice -> secret shown once only
        capsys.readouterr()
        created = client.post(
            "/api/v1/auth/api-keys",
            headers=alice_h,
            json={"name": "alice-ci-runner", "role": "operator", "expires_in_days": 30},
        )
        assert created.status_code == 201
        body = created.json()
        key_meta = body["api_key"]
        secret_key = body["secret_key"]
        assert secret_key.startswith(f"tpk_{key_meta['id']}.")
        assert "key_hash" not in key_meta
        # Ensure plaintext secret was never written to structured logs
        assert secret_key not in capsys.readouterr().out

        conn = sqlite3.connect(str(db_file))
        db_row = conn.execute(
            "SELECT key_prefix, key_hash FROM api_keys WHERE id = ?",
            (key_meta["id"],),
        ).fetchone()
        conn.close()
        assert db_row is not None
        assert db_row[0] == f"tpk_{key_meta['id']}"
        assert db_row[1] != secret_key
        assert len(db_row[1]) == 64

        # List own keys never shows secret or key_hash
        listed = client.get("/api/v1/auth/api-keys", headers=alice_h)
        assert listed.status_code == 200
        assert len(listed.json()) == 1
        assert "secret_key" not in listed.json()[0]
        assert "key_hash" not in listed.json()[0]
        assert listed.json()[0]["last_used_at"] is None

        # Authenticate via X-API-Key header and Bearer tpk_... header
        me_x = client.get("/api/v1/auth/me", headers={"X-API-Key": secret_key})
        assert me_x.status_code == 200
        assert me_x.json()["username"] == "alice_op"

        me_b = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {secret_key}"})
        assert me_b.status_code == 200
        assert me_b.json()["id"] == ids["alice_id"]

        # last_used_at updated after authentication
        listed_after = client.get("/api/v1/auth/api-keys", headers=alice_h).json()
        assert listed_after[0]["last_used_at"] is not None

        # Forged secret with valid prefix fails
        forged = f"{secret_key[:-2]}ZZ"
        assert client.get("/api/v1/auth/me", headers={"X-API-Key": forged}).status_code == 401

        # Cross-user revocation denied cleanly with 404
        assert (
            client.delete(f"/api/v1/auth/api-keys/{key_meta['id']}", headers=bob_h).status_code
            == 404
        )
        # Non-admin include_all rejected with 403
        assert client.get("/api/v1/auth/api-keys?include_all=true", headers=bob_h).status_code == 403

        # Revoke key takes effect immediately
        rev = client.delete(f"/api/v1/auth/api-keys/{key_meta['id']}", headers=alice_h)
        assert rev.status_code == 200
        assert rev.json()["revoked_at"] is not None
        assert client.get("/api/v1/auth/me", headers={"X-API-Key": secret_key}).status_code == 401

        # Create a 2nd key, force expiration in SQLite -> rejected immediately
        k2 = client.post(
            "/api/v1/auth/api-keys",
            headers=alice_h,
            json={"name": "alice-expiring", "role": "viewer"},
        ).json()
        k2_id = k2["api_key"]["id"]
        k2_secret = k2["secret_key"]
        # Viewer-scoped key cannot mint operator/admin role
        assert client.get("/api/v1/auth/me", headers={"X-API-Key": k2_secret}).json()["role"] == "viewer"

        past_iso = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
        conn = sqlite3.connect(str(db_file))
        conn.execute("UPDATE api_keys SET expires_at = ? WHERE id = ?", (past_iso, k2_id))
        conn.commit()
        conn.close()
        assert client.get("/api/v1/auth/me", headers={"X-API-Key": k2_secret}).status_code == 401

        # Deactivated user with an active API key is rejected cleanly
        k3 = client.post(
            "/api/v1/auth/api-keys",
            headers=alice_h,
            json={"name": "alice-active-until-disabled"},
        ).json()["secret_key"]
        assert client.get("/api/v1/auth/me", headers={"X-API-Key": k3}).status_code == 200
        client.patch(
            f"/api/v1/auth/users/{ids['alice_id']}",
            headers=admin_h,
            json={"is_active": False},
        )
        assert client.get("/api/v1/auth/me", headers={"X-API-Key": k3}).status_code == 401


def test_legacy_db_online_backup_migration_and_explicit_admin_claim(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    legacy_db = tmp_path / "legacy_pre_day2.db"
    now_iso = datetime.now(timezone.utc).isoformat()
    raw = sqlite3.connect(str(legacy_db))
    raw.executescript(_LEGACY_PRE_DAY2_SCHEMA)
    raw.execute(
        "INSERT INTO profiling_sessions VALUES ('sess-leg-1', 'old-sess', 1234, 'stopped', 500, ?, ?, NULL)",
        (now_iso, now_iso),
    )
    raw.execute(
        "INSERT INTO snapshots VALUES ('snap-leg-1', 'sess-leg-1', 'old-snap', 'manual', ?, 1234, '{}', '{}')",
        (now_iso,),
    )
    raw.execute(
        "INSERT INTO watch_targets (id, name, pid, health_url, check_interval_ms, timeout_ms, cooldown_sec, failure_threshold, check_event_loop, enabled, created_at, updated_at) "
        "VALUES ('wt-leg-1', 'old-target', NULL, 'http://127.0.0.1:9999/health', 2000, 1000, 30.0, 1, 1, 0, ?, ?)",
        (now_iso, now_iso),
    )
    raw.execute(
        "INSERT INTO incidents (id, target_id, target_name, pid, health_url, status, severity, failure_kind, detection_reason, detected_at, last_seen_at, capabilities_json, details_json) "
        "VALUES ('inc-leg-1', 'wt-leg-1', 'old-target', NULL, NULL, 'detected', 'warning', 'network_failure', 'legacy reason', ?, ?, '{}', '{}')",
        (now_iso, now_iso),
    )
    raw.commit()
    raw.close()

    # Copy to isolated migration target and verify online backup + schema migration
    migrated_db = tmp_path / "migrated_copy.db"
    shutil.copy2(legacy_db, migrated_db)

    settings = Settings(
        environment="test",
        db_path=str(migrated_db),
        auth_mode="required",
        auth_secret_key="day2-migration-test-secret-0123456789",
        watchdog_enabled=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        db_obj: SQLiteDatabase = app.state.container.database
        assert db_obj.last_backup_path is not None
        assert db_obj.last_backup_path.exists()
        assert len(db_obj.migrations_applied) == 5

        # Verify backup still preserves pre-migration schema & data cleanly
        bak_conn = sqlite3.connect(str(db_obj.last_backup_path))
        bak_cols = {r[1] for r in bak_conn.execute("PRAGMA table_info(profiling_sessions)").fetchall()}
        bak_cnt = bak_conn.execute("SELECT COUNT(*) FROM profiling_sessions").fetchone()[0]
        bak_conn.close()
        assert "owner_id" not in bak_cols
        assert bak_cnt == 1

        # Verify historical rows were explicitly tagged `legacy_unowned`, NEVER arbitrarily assigned
        cur_conn = sqlite3.connect(str(migrated_db))
        assert (
            cur_conn.execute("SELECT owner_id FROM profiling_sessions WHERE id = 'sess-leg-1'").fetchone()[0]
            == LEGACY_UNOWNED_OWNER_ID
        )
        assert (
            cur_conn.execute("SELECT owner_id FROM snapshots WHERE id = 'snap-leg-1'").fetchone()[0]
            == LEGACY_UNOWNED_OWNER_ID
        )
        assert (
            cur_conn.execute("SELECT owner_id FROM watch_targets WHERE id = 'wt-leg-1'").fetchone()[0]
            == LEGACY_UNOWNED_OWNER_ID
        )
        assert (
            cur_conn.execute("SELECT owner_id FROM incidents WHERE id = 'inc-leg-1'").fetchone()[0]
            == LEGACY_UNOWNED_OWNER_ID
        )
        cur_conn.close()

        admin_h, alice_h, _bob_h, ids = _setup_users(client)

        # Standard operator cannot access or view legacy_unowned records
        assert client.get("/api/v1/sessions", headers=alice_h).json() == []
        assert client.get("/api/v1/sessions/sess-leg-1", headers=alice_h).status_code == 404
        assert client.get("/api/v1/snapshots/snap-leg-1", headers=alice_h).status_code == 404
        assert client.get("/api/v1/incidents/inc-leg-1", headers=alice_h).status_code == 404
        assert client.get("/api/v1/auth/legacy/summary", headers=alice_h).status_code == 403

        # Admin explicitly reviews summary and claims legacy_unowned records for Alice with audit log
        leg_sum = client.get("/api/v1/auth/legacy/summary", headers=admin_h)
        assert leg_sum.status_code == 200
        assert leg_sum.json()["sessions"] == 1
        assert leg_sum.json()["snapshots"] == 1
        assert leg_sum.json()["incidents"] == 1
        assert leg_sum.json()["watch_targets"] == 1

        capsys.readouterr()
        claim = client.post(
            "/api/v1/auth/legacy/claim",
            headers=admin_h,
            json={"target_user_id": ids["alice_id"]},
        )
        assert claim.status_code == 200
        assert claim.json()["claimed_counts"]["sessions"] == 1
        audit_out = capsys.readouterr().out
        assert "admin_legacy_ownership_claimed" in audit_out
        assert "legacy_unowned" in audit_out

        # Now Alice owns the explicitly claimed historical session
        assert client.get("/api/v1/sessions/sess-leg-1", headers=alice_h).status_code == 200

    # Re-initializing already-migrated DB is idempotent (no duplicate backups/errors)
    db2 = SQLiteDatabase(migrated_db)
    db2.initialize()
    assert db2.migrations_applied == []
    assert db2.last_backup_path is None
    db2.close()


def test_cross_user_isolation_and_idor_matrix(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = Settings(
        environment="test",
        db_path=str(tmp_path / "tenant_isolation.db"),
        auth_mode="required",
        auth_secret_key="day2-idor-isolation-test-secret-012345",
        watchdog_enabled=False,
        watchdog_allowed_hosts=["127.0.0.1"],
    )
    app = create_app(settings)
    with TestClient(app) as client:
        admin_h, alice_h, bob_h, _ids = _setup_users(client)

        # Alice creates two sessions, captures cProfile + manual snapshot, creates comparison & watch target + incident
        s_a1 = client.post("/api/v1/sessions", headers=alice_h, json={"name": "alice-s1"}).json()
        s_a2 = client.post("/api/v1/sessions", headers=alice_h, json={"name": "alice-s2"}).json()
        client.post(
            "/api/v1/profiler/cprofile",
            headers=alice_h,
            json={"duration_sec": 0.1, "session_id": s_a1["id"]},
        )
        client.post(
            "/api/v1/profiler/cprofile",
            headers=alice_h,
            json={"duration_sec": 0.1, "session_id": s_a2["id"]},
        )
        snap_a = client.post(
            "/api/v1/snapshots",
            headers=alice_h,
            json={"label": "alice-snap", "session_id": s_a1["id"]},
        ).json()
        cmp_a = client.post(
            "/api/v1/comparisons",
            headers=alice_h,
            json={"baseline_session_id": s_a1["id"], "comparison_session_id": s_a2["id"]},
        ).json()
        with socket.socket() as unused_sock:
            unused_sock.bind(("127.0.0.1", 0))
            closed_port = unused_sock.getsockname()[1]
        wt_a_resp = client.post(
            "/api/v1/incidents/targets",
            headers=alice_h,
            json={
                "name": "alice-wt",
                "pid": os.getpid(),
                "health_url": f"http://127.0.0.1:{closed_port}/health",
                "timeout_ms": 200,
                "failure_threshold": 1,
                "check_event_loop": False,
                "cooldown_sec": 1,
            },
        )
        assert wt_a_resp.status_code == 201, wt_a_resp.text
        wt_a = wt_a_resp.json()
        chk_a = client.post(f"/api/v1/incidents/targets/{wt_a['id']}/check", headers=alice_h).json()
        inc_a_id = chk_a["incident_id"]

        # Bob creates his own session so we can test cross-tenant comparison attempts too
        s_b1 = client.post("/api/v1/sessions", headers=bob_h, json={"name": "bob-s1"}).json()

        # 1. Bob cannot see Alice's resources in any listing endpoint
        assert [x["id"] for x in client.get("/api/v1/sessions", headers=bob_h).json()] == [s_b1["id"]]
        assert client.get("/api/v1/snapshots", headers=bob_h).json() == []
        assert client.get("/api/v1/comparisons", headers=bob_h).json() == []
        assert client.get("/api/v1/incidents/targets", headers=bob_h).json() == []
        assert client.get("/api/v1/incidents", headers=bob_h).json() == []

        # 2. Bob receives consistent 404 across ALL IDOR read, mutate, stop, compare & export probes
        idor_probes = [
            ("GET", f"/api/v1/sessions/{s_a1['id']}", None),
            ("POST", f"/api/v1/sessions/{s_a1['id']}/stop", None),
            ("GET", f"/api/v1/sessions/{s_a1['id']}/metrics", None),
            ("GET", f"/api/v1/sessions/{s_a1['id']}/export?format=json", None),
            ("GET", f"/api/v1/sessions/{s_a1['id']}/export?format=html", None),
            ("POST", "/api/v1/profiler/cprofile", {"duration_sec": 0.1, "session_id": s_a1["id"]}),
            ("POST", "/api/v1/snapshots", {"label": "stolen", "session_id": s_a1["id"]}),
            ("GET", f"/api/v1/snapshots/{snap_a['id']}", None),
            ("GET", f"/api/v1/snapshots/{snap_a['id']}/export?format=json", None),
            ("GET", f"/api/v1/snapshots/{snap_a['id']}/export?format=html", None),
            ("POST", "/api/v1/comparisons", {"baseline_session_id": s_a1["id"], "comparison_session_id": s_b1["id"]}),
            ("GET", f"/api/v1/comparisons/{cmp_a['id']}", None),
            ("GET", f"/api/v1/comparisons/{cmp_a['id']}/report", None),
            ("POST", f"/api/v1/incidents/targets/{wt_a['id']}/check", None),
            ("DELETE", f"/api/v1/incidents/targets/{wt_a['id']}", None),
            ("GET", f"/api/v1/incidents/{inc_a_id}", None),
            ("POST", f"/api/v1/incidents/{inc_a_id}/status", {"status": "recovered"}),
        ]
        for method, path, payload in idor_probes:
            resp = client.request(method, path, headers=bob_h, json=payload)
            assert resp.status_code == 404, f"Expected 404 for {method} {path}, got {resp.status_code}"

        # Confirm Alice's active session was NOT stopped and watch target was NOT deleted by Bob
        assert client.get(f"/api/v1/sessions/{s_a1['id']}", headers=alice_h).json()["session"]["status"] == "active"
        assert len(client.get("/api/v1/incidents/targets", headers=alice_h).json()) == 1

        # 3. Non-admin override attempt is rejected with 403
        assert client.get("/api/v1/sessions?include_all=true", headers=bob_h).status_code == 403
        assert client.get(f"/api/v1/sessions/{s_a1['id']}?include_all=true", headers=bob_h).status_code == 403

        # 4. Admin default view does not leak Alice's session accidentally (404),
        # while deliberate `?include_all=true` succeeds AND emits an audit log.
        assert client.get(f"/api/v1/sessions/{s_a1['id']}", headers=admin_h).status_code == 404
        capsys.readouterr()
        admin_view = client.get(f"/api/v1/sessions/{s_a1['id']}?include_all=true", headers=admin_h)
        assert admin_view.status_code == 200
        assert "admin_cross_tenant_access" in capsys.readouterr().out


def test_migration_failure_raises_storage_error_without_losing_backup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.exceptions import StorageError

    legacy_db = tmp_path / "fail_mig.db"
    raw = sqlite3.connect(str(legacy_db))
    raw.executescript(_LEGACY_PRE_DAY2_SCHEMA)
    raw.commit()
    raw.close()

    db = SQLiteDatabase(legacy_db)

    def _boom(*_args: object, **_kwargs: object) -> None:
        raise sqlite3.OperationalError("simulated ddl lock error")

    monkeypatch.setattr(db, "_ensure_ownership_indexes", _boom)
    with pytest.raises(StorageError, match="Failed to initialize SQLite database"):
        db.initialize()
    db.close()

    # Pre-migration backup file was safely preserved on disk before migration aborted
    backups = list(tmp_path.glob("fail_mig.db.bak-pre-p10-day2-*"))
    assert len(backups) == 1
    assert backups[0].exists()
