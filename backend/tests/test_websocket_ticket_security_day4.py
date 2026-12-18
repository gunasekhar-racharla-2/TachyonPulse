"""Phase 10 Day 4: Single-use WebSocket ticket security, control authorization, and tenant isolation."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth.security import hash_ws_ticket
from app.core.config import Settings
from app.main import create_app


def _setup_ws_team(client: TestClient) -> dict[str, tuple[dict[str, str], str]]:
    assert (
        client.post(
            "/api/v1/auth/bootstrap",
            json={"username": "ws_adm", "password": "AdminPassword!2026"},
        )
    ).status_code == 201
    adm_login = client.post(
        "/api/v1/auth/login",
        json={"username": "ws_adm", "password": "AdminPassword!2026"},
    ).json()
    adm_h = {"Authorization": f"Bearer {adm_login['access_token']}"}

    for uname, role in [("ws_op_a", "operator"), ("ws_op_b", "operator"), ("ws_view", "viewer")]:
        assert (
            client.post(
                "/api/v1/auth/users",
                headers=adm_h,
                json={"username": uname, "password": "TeamPassword!2026", "role": role},
            )
        ).status_code == 201

    out: dict[str, tuple[dict[str, str], str]] = {"admin": (adm_h, adm_login["user"]["id"])}
    for key, uname in [("alice", "ws_op_a"), ("bob", "ws_op_b"), ("viewer", "ws_view")]:
        res = client.post(
            "/api/v1/auth/login",
            json={"username": uname, "password": "TeamPassword!2026"},
        ).json()
        out[key] = ({"Authorization": f"Bearer {res['access_token']}"}, res["user"]["id"])
    return out


def test_ws_ticket_lifecycle_single_use_expiration_revocation_and_url_rejection(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = tmp_path / "ws_tickets.db"
    settings = Settings(
        environment="test",
        db_path=str(db_file),
        auth_mode="required",
        auth_secret_key="day4-ws-ticket-security-secret-012345",
        rate_limit_enabled=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        team = _setup_ws_team(client)
        alice_h, _alice_id = team["alice"]

        # 1. Missing ticket -> rejected before accept
        with pytest.raises(Exception):
            with client.websocket_connect("/api/v1/ws/metrics"):
                pass

        # 2. Invalid ticket -> rejected before accept
        with pytest.raises(Exception):
            with client.websocket_connect("/api/v1/ws/metrics?ticket=ws1_invalid_fake_ticket_value"):
                pass

        # 3. Long-lived bearer token or API key in URL query string -> strictly rejected
        raw_tok = alice_h["Authorization"].split(" ", 1)[1]
        with pytest.raises(Exception):
            with client.websocket_connect(f"/api/v1/ws/metrics?token={raw_tok}"):
                pass
        with pytest.raises(Exception):
            with client.websocket_connect("/api/v1/ws/metrics?api_key=tpk_1234567890ab.secret"):
                pass

        # 4. Issue valid ticket -> raw secret NOT stored in SQLite and NOT leaked in logs
        capsys.readouterr()
        t_resp = client.post("/api/v1/auth/ws-ticket", headers=alice_h)
        assert t_resp.status_code == 201
        raw_ticket = t_resp.json()["ticket"]
        audit_logs = capsys.readouterr().out
        assert raw_ticket not in audit_logs

        conn = sqlite3.connect(str(db_file))
        stored_hashes = [r[0] for r in conn.execute("SELECT ticket_hash FROM ws_tickets").fetchall()]
        conn.close()
        assert raw_ticket not in stored_hashes
        assert hash_ws_ticket(raw_ticket) in stored_hashes

        # 5. Untrusted origin rejected even with valid ticket (and consumes or protects cleanly)
        t_evil = client.post("/api/v1/auth/ws-ticket", headers=alice_h).json()["ticket"]
        with pytest.raises(Exception):
            with client.websocket_connect(
                f"/api/v1/ws/metrics?ticket={t_evil}",
                headers={"Origin": "https://attacker.example"},
            ):
                pass

        # 6. Authorized single-use ticket connects and receives telemetry cleanly
        with client.websocket_connect(f"/api/v1/ws/metrics?ticket={raw_ticket}") as ws:
            frame = ws.receive_json()
            assert frame["type"] == "telemetry"
            assert frame["target_pid"] == os.getpid()

        # 7. Reusing consumed ticket is rejected before accept!
        with pytest.raises(Exception):
            with client.websocket_connect(f"/api/v1/ws/metrics?ticket={raw_ticket}"):
                pass

        # 8. Expired ticket is rejected before accept
        t_exp = client.post("/api/v1/auth/ws-ticket", headers=alice_h).json()["ticket"]
        past_iso = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
        conn = sqlite3.connect(str(db_file))
        conn.execute(
            "UPDATE ws_tickets SET expires_at = ? WHERE ticket_hash = ?",
            (past_iso, hash_ws_ticket(t_exp)),
        )
        conn.commit()
        conn.close()
        with pytest.raises(Exception):
            with client.websocket_connect(f"/api/v1/ws/metrics?ticket={t_exp}"):
                pass

        # 9. Revoking parent session bearer token immediately invalidates unconsumed WS tickets!
        t_rev = client.post("/api/v1/auth/ws-ticket", headers=alice_h).json()["ticket"]
        assert client.post("/api/v1/auth/logout", headers=alice_h).status_code == 200
        with pytest.raises(Exception):
            with client.websocket_connect(f"/api/v1/ws/metrics?ticket={t_rev}"):
                pass


def test_ws_tenant_isolation_control_authorization_message_rate_limit_and_cleanup(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "ws_isolation.db"
    settings = Settings(
        environment="test",
        db_path=str(db_file),
        auth_mode="required",
        auth_secret_key="day4-ws-isolation-control-secret-0123",
        ws_max_connections_per_user=1,
        ws_message_rate_limit_count=5,
        ws_message_rate_limit_window_sec=60,
        rate_limit_enabled=False,
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(15)", "--token=secret-ws-arg"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        app = create_app(settings)
        with TestClient(app) as client:
            team = _setup_ws_team(client)
            alice_h, alice_id = team["alice"]
            bob_h, bob_id = team["bob"]
            viewer_h, _viewer_id = team["viewer"]

            # Seed an incident owned by Alice ONLY; Bob must never receive Alice's incident over WS.
            repo = app.state.container.repository
            alice_inc = repo.create_incident(
                target_id="wt-a",
                target_name="alice-private-service",
                pid=os.getpid(),
                health_url=None,
                status="investigating",
                severity="critical",
                failure_kind="unresponsive_timeout",
                detection_reason="Alice private outage",
                owner_id=alice_id,
            )

            t_alice = client.post("/api/v1/auth/ws-ticket", headers=alice_h).json()["ticket"]
            t_bob = client.post("/api/v1/auth/ws-ticket", headers=bob_h).json()["ticket"]

            with client.websocket_connect(f"/api/v1/ws/metrics?ticket={t_alice}") as ws_a:
                msg_a = ws_a.receive_json()
                assert any(i["id"] == alice_inc.id for i in msg_a["active_incidents"])

                # Per-user connection cap=1 rejects Alice's 2nd simultaneous connection cleanly
                t_alice2 = client.post("/api/v1/auth/ws-ticket", headers=alice_h).json()["ticket"]
                with client.websocket_connect(f"/api/v1/ws/metrics?ticket={t_alice2}") as ws_a2:
                    err_limit = ws_a2.receive_json()
                    assert err_limit["code"] == "too_many_connections"

                # Bob connects cleanly and sees zero incidents from Alice!
                with client.websocket_connect(f"/api/v1/ws/metrics?ticket={t_bob}") as ws_b:
                    msg_b = ws_b.receive_json()
                    assert msg_b["active_incidents"] == []
                    assert bob_id != alice_id

            # Disconnect cleanup check: Alice's connection count dropped to 0, so new ticket succeeds
            assert app.state.container.ws_manager.active_user_connections_count(alice_id) == 0
            t_alice3 = client.post("/api/v1/auth/ws-ticket", headers=alice_h).json()["ticket"]
            with client.websocket_connect(f"/api/v1/ws/metrics?ticket={t_alice3}") as ws_a3:
                assert ws_a3.receive_json()["type"] == "telemetry"

            # Viewer cannot inspect external PID on connect or switch via set_pid, sees redacted metadata,
            # and hits per-socket message rate limit cleanly.
            t_view_ext = client.post("/api/v1/auth/ws-ticket", headers=viewer_h).json()["ticket"]
            with client.websocket_connect(
                f"/api/v1/ws/metrics?ticket={t_view_ext}&pid={proc.pid}"
            ) as ws_v_bad:
                err = ws_v_bad.receive_json()
                assert err["code"] == "authorization_denied"

            t_view = client.post("/api/v1/auth/ws-ticket", headers=viewer_h).json()["ticket"]
            with client.websocket_connect(f"/api/v1/ws/metrics?ticket={t_view}") as ws_v:
                v_telemetry = ws_v.receive_json()
                assert v_telemetry["process_metadata"]["username"] == "<redacted>"

                # Unauthorized set_pid control action for viewer
                ws_v.send_json({"action": "set_pid", "pid": proc.pid})
                ctrl_err = ws_v.receive_json()
                while ctrl_err["type"] == "telemetry":
                    ctrl_err = ws_v.receive_json()
                assert ctrl_err["type"] == "error"
                assert ctrl_err["code"] == "authorization_denied"

                # Flood control pings beyond limit=5 to trigger ws_rate_limit_exceeded
                got_rl = False
                for _ in range(7):
                    ws_v.send_json({"action": "ping"})
                    resp = ws_v.receive_json()
                    while resp["type"] == "telemetry":
                        resp = ws_v.receive_json()
                    if resp.get("code") == "rate_limit_exceeded":
                        got_rl = True
                        break
                assert got_rl
    finally:
        proc.terminate()
        proc.wait(timeout=5)
