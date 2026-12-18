"""Phase 10 Day 4: Structured security audit logging, correlation IDs, and secret redaction tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def _extract_security_events(raw_stdout: str) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    for line in raw_stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("logger") == "app.security" and "event" in obj:
            events.append(obj)
    return events


def test_security_audit_log_coverage_correlation_ids_and_zero_secret_leakage(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = tmp_path / "audit_events.db"
    settings = Settings(
        environment="test",
        db_path=str(db_file),
        auth_mode="required",
        auth_secret_key="day4-security-audit-secret-0123456789",
        watchdog_enabled=False,
        watchdog_ssrf_protection=True,
        rate_limit_enabled=True,
        rate_limit_watchdog_max=2,
        rate_limit_watchdog_window_sec=60,
    )
    app = create_app(settings)
    admin_pw = "AuditAdminPass!2026"
    op_pw = "AuditOperatorPass!2026"

    with TestClient(app) as client:
        capsys.readouterr()

        # 1. Missing auth failure with X-Request-ID correlation header
        r_unauth = client.get("/api/v1/sessions", headers={"X-Request-ID": "corr-unauth-001"})
        assert r_unauth.status_code == 401
        assert r_unauth.headers.get("X-Request-ID") == "corr-unauth-001"

        # 2. Bootstrap, failed login, and successful login
        assert (
            client.post(
                "/api/v1/auth/bootstrap",
                json={"username": "aud_adm", "password": admin_pw},
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"username": "aud_adm", "password": "WrongAuditPassword!"},
            ).status_code
            == 401
        )
        adm_tok = client.post(
            "/api/v1/auth/login",
            json={"username": "aud_adm", "password": admin_pw},
        ).json()["access_token"]
        adm_h = {"Authorization": f"Bearer {adm_tok}"}

        # 3. Create operator, create + revoke API key
        client.post(
            "/api/v1/auth/users",
            headers=adm_h,
            json={"username": "aud_op", "password": op_pw, "role": "operator"},
        )
        op_tok = client.post(
            "/api/v1/auth/login",
            json={"username": "aud_op", "password": op_pw},
        ).json()["access_token"]
        op_h = {"Authorization": f"Bearer {op_tok}"}

        key_created = client.post(
            "/api/v1/auth/api-keys",
            headers=op_h,
            json={"name": "audit-key"},
        ).json()
        raw_api_key = key_created["secret_key"]
        client.delete(f"/api/v1/auth/api-keys/{key_created['api_key']['id']}", headers=op_h)

        # 4. Suspicious PID access (missing external PID by operator)
        assert client.get("/api/v1/processes/99999991", headers=op_h).status_code == 403

        # 5. Cross-tenant override denial (operator) & deliberate admin cross-tenant access
        assert client.get("/api/v1/sessions?include_all=true", headers=op_h).status_code == 403
        assert client.get("/api/v1/sessions?include_all=true", headers=adm_h).status_code == 200

        # 6. SSRF rejection & rate-limit exceedance on watchdog target registration
        assert (
            client.post(
                "/api/v1/incidents/targets",
                headers=op_h,
                json={"name": "ssrf-target", "health_url": "http://169.254.169.254/latest/meta-data/"},
            ).status_code
            == 422
        )
        client.post(
            "/api/v1/incidents/targets",
            headers=op_h,
            json={"name": "ssrf-target-2", "health_url": "http://10.0.0.1/health"},
        )
        # 3rd call hits watchdog_manage limit=2 -> 429
        assert (
            client.post(
                "/api/v1/incidents/targets",
                headers=op_h,
                json={"name": "rl-target", "pid": 1},
            ).status_code
            == 429
        )

        # 7. WS ticket issue & untrusted origin / invalid ticket WS auth failure
        ws_ticket = client.post("/api/v1/auth/ws-ticket", headers=adm_h).json()["ticket"]
        with pytest.raises(Exception):
            with client.websocket_connect("/api/v1/ws/metrics?ticket=ws1_bad_ticket_audit_0001"):
                pass

        # 8. Token revocation on logout
        assert client.post("/api/v1/auth/logout", headers=op_h).status_code == 200

        raw_out = capsys.readouterr().out
        # Strict secret zero-leakage assertions across entire JSON log stream
        for forbidden_secret in (
            admin_pw,
            op_pw,
            "WrongAuditPassword!",
            adm_tok,
            op_tok,
            raw_api_key,
            ws_ticket,
        ):
            assert forbidden_secret not in raw_out

        events = _extract_security_events(raw_out)
        observed_names = {str(e["event"]) for e in events}
        expected_events = {
            "auth_failure",
            "bootstrap_admin_api",
            "auth_login_failure",
            "auth_login_success",
            "api_key_created",
            "api_key_revoked_by_owner",
            "suspicious_process_access",
            "cross_tenant_override_denied",
            "admin_cross_tenant_access",
            "ssrf_rejected",
            "rate_limit_exceeded",
            "ws_ticket_issued",
            "ws_auth_failure",
            "auth_logout_revoked",
        }
        assert expected_events.issubset(observed_names), (
            f"Missing security events: {expected_events - observed_names}"
        )

        unauth_logs = [e for e in events if e.get("request_id") == "corr-unauth-001"]
        assert len(unauth_logs) >= 1
        assert unauth_logs[0]["outcome"] == "denied"
