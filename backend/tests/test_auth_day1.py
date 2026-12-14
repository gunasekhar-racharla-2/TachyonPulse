"""Phase 10 Day 1: Authentication foundation, password hashing, token lifecycle, and revocation tests."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.core.config import Settings
from app.core.exceptions import AuthenticationError
from app.main import create_app


def test_scrypt_password_hashing_salts_and_verification() -> None:
    secret = "CorrectHorseBattery!99"
    h1 = hash_password(secret)
    h2 = hash_password(secret)

    assert h1 != h2
    assert h1.startswith("scrypt$16384$8$1$")
    assert verify_password(secret, h1) is True
    assert verify_password(secret, h2) is True
    assert verify_password("WrongPassword!99", h1) is False
    assert verify_password(secret, "malformed-hash") is False


def test_access_token_signing_tampering_and_expiration() -> None:
    secret = "unit-test-hmac-secret-key-0123456789"
    token, jti, expires_at = create_access_token(
        user_id="user-123",
        username="alice",
        role="operator",
        secret_key=secret,
        ttl_seconds=120,
        now_ts=1_700_000_000,
    )
    assert jti
    assert int(expires_at.timestamp()) == 1_700_000_120

    claims = decode_access_token(token, secret_key=secret, now_ts=1_700_000_060)
    assert claims.user_id == "user-123"
    assert claims.username == "alice"
    assert claims.role == "operator"
    assert claims.jti == jti

    # Flip one character in signature -> rejected
    tampered = f"{token[:-1]}{'A' if token[-1] != 'A' else 'B'}"
    with pytest.raises(AuthenticationError):
        decode_access_token(tampered, secret_key=secret, now_ts=1_700_000_060)

    # Wrong secret -> rejected
    with pytest.raises(AuthenticationError):
        decode_access_token(token, secret_key="different-secret-key-0123456789", now_ts=1_700_000_060)

    # Expired token -> rejected
    with pytest.raises(AuthenticationError, match="expired"):
        decode_access_token(token, secret_key=secret, now_ts=1_700_000_120)


def test_fail_closed_security_configuration_guards(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="TACHYON_AUTH_MODE"):
        create_app(
            Settings(
                environment="production",
                auth_mode="local_dev_bypass",
                auth_secret_key="prod-secret-key-12345678",
                db_path=str(tmp_path / "p1.db"),
            )
        )

    with pytest.raises(RuntimeError, match="non-loopback"):
        create_app(
            Settings(
                environment="development",
                host="0.0.0.0",
                auth_mode="local_dev_bypass",
                db_path=str(tmp_path / "p2.db"),
            )
        )

    with pytest.raises(RuntimeError, match="TACHYON_AUTH_SECRET_KEY"):
        create_app(
            Settings(
                environment="production",
                auth_mode="required",
                auth_secret_key=None,
                db_path=str(tmp_path / "p3.db"),
            )
        )


def test_auth_bootstrap_login_roles_revocation_and_deactivation(tmp_path: Path) -> None:
    settings = Settings(
        environment="test",
        db_path=str(tmp_path / "auth_flow.db"),
        auth_mode="required",
        auth_secret_key="test-phase10-day1-signing-secret-key",
        auth_token_ttl_seconds=600,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        # Unauthenticated /me returns 401 + WWW-Authenticate
        unauth_me = client.get("/api/v1/auth/me")
        assert unauth_me.status_code == 401
        assert unauth_me.headers.get("www-authenticate") == "Bearer"

        # Bootstrap initial admin succeeds once
        boot = client.post(
            "/api/v1/auth/bootstrap",
            json={"username": "  AdminUser  ", "password": "StrongPassword!123"},
        )
        assert boot.status_code == 201
        assert boot.json()["username"] == "adminuser"
        assert boot.json()["role"] == "admin"
        assert "password_hash" not in boot.json()

        # Second bootstrap attempt returns 409 Conflict
        boot2 = client.post(
            "/api/v1/auth/bootstrap",
            json={"username": "admin2", "password": "StrongPassword!123"},
        )
        assert boot2.status_code == 409

        # Wrong password rejected without timing/info leak
        bad_login = client.post(
            "/api/v1/auth/login",
            json={"username": "adminuser", "password": "WrongPassword!123"},
        )
        assert bad_login.status_code == 401

        # Valid admin login returns bearer token + /me passes
        login_res = client.post(
            "/api/v1/auth/login",
            json={"username": "AdminUser", "password": "StrongPassword!123"},
        )
        assert login_res.status_code == 200
        admin_token = login_res.json()["access_token"]
        admin_headers = {"Authorization": f"Bearer {admin_token}"}

        me_res = client.get("/api/v1/auth/me", headers=admin_headers)
        assert me_res.status_code == 200
        assert me_res.json()["username"] == "adminuser"

        # Admin provisions an operator and checks duplicate conflict (409) & weak password (422)
        op_create = client.post(
            "/api/v1/auth/users",
            headers=admin_headers,
            json={"username": "alice_dev", "password": "AlicePassword!99", "role": "operator"},
        )
        assert op_create.status_code == 201
        op_id = op_create.json()["id"]

        dup_user = client.post(
            "/api/v1/auth/users",
            headers=admin_headers,
            json={"username": "ALICE_DEV", "password": "AlicePassword!99", "role": "operator"},
        )
        assert dup_user.status_code == 409

        weak_pw = client.post(
            "/api/v1/auth/users",
            headers=admin_headers,
            json={"username": "bob", "password": "short", "role": "viewer"},
        )
        assert weak_pw.status_code == 422

        # Operator logs in, cannot access admin /users routes (403)
        op_login = client.post(
            "/api/v1/auth/login",
            json={"username": "alice_dev", "password": "AlicePassword!99"},
        )
        assert op_login.status_code == 200
        op_token = op_login.json()["access_token"]
        op_headers = {"Authorization": f"Bearer {op_token}"}

        assert client.get("/api/v1/auth/users", headers=op_headers).status_code == 403
        assert (
            client.post(
                "/api/v1/auth/users",
                headers=op_headers,
                json={"username": "charlie", "password": "StrongPassword!99", "role": "viewer"},
            ).status_code
            == 403
        )

        # Operator logs out -> immediate token revocation (subsequent /me -> 401)
        logout_res = client.post("/api/v1/auth/logout", headers=op_headers)
        assert logout_res.status_code == 200
        assert logout_res.json()["revoked"] is True
        assert client.get("/api/v1/auth/me", headers=op_headers).status_code == 401

        # Re-login works cleanly, then admin disables operator -> active token immediately blocked
        op_token2 = client.post(
            "/api/v1/auth/login",
            json={"username": "alice_dev", "password": "AlicePassword!99"},
        ).json()["access_token"]
        op_headers2 = {"Authorization": f"Bearer {op_token2}"}
        assert client.get("/api/v1/auth/me", headers=op_headers2).status_code == 200

        deact = client.patch(
            f"/api/v1/auth/users/{op_id}",
            headers=admin_headers,
            json={"is_active": False},
        )
        assert deact.status_code == 200
        assert deact.json()["is_active"] is False
        assert client.get("/api/v1/auth/me", headers=op_headers2).status_code == 401


def test_env_bootstrap_admin_and_token_revocation_persist_across_restart(tmp_path: Path) -> None:
    db_file = tmp_path / "persist_auth.db"
    settings = Settings(
        environment="test",
        db_path=str(db_file),
        auth_mode="required",
        auth_secret_key="persistent-secret-key-for-restart-test",
        auth_bootstrap_admin_username="root_ops",
        auth_bootstrap_admin_password="RootOpsPassword!2026",
    )
    app1 = create_app(settings)
    with TestClient(app1) as c1:
        login = c1.post(
            "/api/v1/auth/login",
            json={"username": "root_ops", "password": "RootOpsPassword!2026"},
        )
        assert login.status_code == 200
        tok = login.json()["access_token"]
        assert c1.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {tok}"}).status_code == 200

    # New app instance backed by the same SQLite DB & signing secret must still reject the revoked token
    app2 = create_app(settings)
    with TestClient(app2) as c2:
        assert c2.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401
        login2 = c2.post(
            "/api/v1/auth/login",
            json={"username": "root_ops", "password": "RootOpsPassword!2026"},
        )
        assert login2.status_code == 200
        assert c2.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {login2.json()['access_token']}"}).status_code == 200
