"""Phase 10 Day 4: Atomic SQLite rate limiting, concurrency, header/credential isolation, and health carveout."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import httpx
import pytest

from app.core.config import Settings
from app.main import create_app


async def test_rate_limits_atomic_concurrency_headers_isolation_and_secret_hygiene(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = tmp_path / "rate_limits.db"
    settings = Settings(
        environment="test",
        db_path=str(db_file),
        auth_mode="required",
        auth_secret_key="day4-rate-limit-test-secret-0123456789",
        rate_limit_enabled=True,
        rate_limit_login_max=3,
        rate_limit_login_window_sec=60,
        rate_limit_bootstrap_max=2,
        rate_limit_bootstrap_window_sec=300,
        rate_limit_api_key_max=3,
        rate_limit_api_key_window_sec=60,
        rate_limit_session_max=2,
        rate_limit_session_window_sec=60,
        rate_limit_export_max=2,
        rate_limit_export_window_sec=60,
        rate_limit_profiling_max=2,
        rate_limit_profiling_window_sec=60,
        rate_limit_watchdog_max=2,
        rate_limit_watchdog_window_sec=60,
        max_active_sessions_per_user=10,
        max_active_sessions_global=20,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            assert (
                await client.post(
                    "/api/v1/auth/bootstrap",
                    json={"username": "rl_adm", "password": "AdminPassword!2026"},
                )
            ).status_code == 201

            # Subsequent bootstrap attempt also counts toward bootstrap rate limit -> 3rd hits 429
            assert (
                await client.post(
                    "/api/v1/auth/bootstrap",
                    json={"username": "rl_adm2", "password": "AdminPassword!2026"},
                )
            ).status_code == 409
            r_boot_429 = await client.post(
                "/api/v1/auth/bootstrap",
                json={"username": "rl_adm3", "password": "AdminPassword!2026"},
            )
            assert r_boot_429.status_code == 429
            assert int(r_boot_429.headers["Retry-After"]) >= 1

            # Login once legitimately to get admin token
            adm_tok = (
                await client.post(
                    "/api/v1/auth/login",
                    json={"username": "rl_adm", "password": "AdminPassword!2026"},
                )
            ).json()["access_token"]
            adm_h = {"Authorization": f"Bearer {adm_tok}"}

            # Provision Alice & Bob for isolated user bucket testing
            for uname in ("rl_alice", "rl_bob"):
                await client.post(
                    "/api/v1/auth/users",
                    headers=adm_h,
                    json={"username": uname, "password": "UserSecretPass!2026", "role": "operator"},
                )

            # Fire concurrent bad logins with rotating usernames and spoofed X-Forwarded-For -> cannot bypass IP limit=3!
            capsys.readouterr()
            login_results = await asyncio.gather(
                *(
                    client.post(
                        "/api/v1/auth/login",
                        headers={"X-Forwarded-For": f"10.1.1.{i + 10}"},
                        json={"username": f"attacker_{i}", "password": f"WrongPassSecret!{i}"},
                    )
                    for i in range(5)
                )
            )
            # 1 prior valid login + 2 bad logins allowed under max=3, remaining 3 must hit 429!
            statuses = sorted(r.status_code for r in login_results)
            assert statuses == [401, 401, 429, 429, 429]
            for r in login_results:
                if r.status_code == 429:
                    assert r.json()["error"]["code"] == "rate_limit_exceeded"
                    assert int(r.headers["Retry-After"]) >= 1

            # Health endpoints stay completely unthrottled regardless of login/API exhaustion!
            for _ in range(10):
                assert (await client.get("/health")).status_code == 200
                assert (await client.get("/api/v1/health")).status_code == 200

            # Log in Alice & Bob via a fresh IP transport (or reset login bucket) and check per-user isolation on sessions
            app.state.container.database.run_in_tx(
                lambda conn: conn.execute("DELETE FROM rate_limit_buckets")
            )
            alice_tok = (
                await client.post(
                    "/api/v1/auth/login",
                    json={"username": "rl_alice", "password": "UserSecretPass!2026"},
                )
            ).json()["access_token"]
            bob_tok = (
                await client.post(
                    "/api/v1/auth/login",
                    json={"username": "rl_bob", "password": "UserSecretPass!2026"},
                )
            ).json()["access_token"]
            alice_h = {"Authorization": f"Bearer {alice_tok}"}
            bob_h = {"Authorization": f"Bearer {bob_tok}"}

            # Alice exhausts her session creation quota (limit=2) -> concurrent storm of 4 yields [201, 201, 429, 429]
            alice_storm = await asyncio.gather(
                *(
                    client.post("/api/v1/sessions", headers=alice_h, json={"name": f"a-rl-{i}"})
                    for i in range(4)
                )
            )
            assert sorted(r.status_code for r in alice_storm) == [201, 201, 429, 429]

            # Bob's session bucket is isolated and unaffected by Alice's 429!
            bob_sess = await client.post("/api/v1/sessions", headers=bob_h, json={"name": "bob-ok"})
            assert bob_sess.status_code == 201
            alice_sid = next(r.json()["id"] for r in alice_storm if r.status_code == 201)

            # Export rate limit (limit=2)
            assert (await client.get(f"/api/v1/sessions/{alice_sid}/export", headers=alice_h)).status_code == 200
            assert (await client.get(f"/api/v1/sessions/{alice_sid}/export", headers=alice_h)).status_code == 200
            exp_429 = await client.get(f"/api/v1/sessions/{alice_sid}/export", headers=alice_h)
            assert exp_429.status_code == 429
            assert int(exp_429.headers["Retry-After"]) >= 1

            # Verify neither raw passwords/tokens nor raw IP addresses exist in SQLite rate_limit_buckets or logs
            log_text = capsys.readouterr().out
            assert "WrongPassSecret" not in log_text
            assert alice_tok not in log_text

            conn = sqlite3.connect(str(db_file))
            keys = [r[0] for r in conn.execute("SELECT bucket_key FROM rate_limit_buckets").fetchall()]
            conn.close()
            assert len(keys) >= 3
            for k in keys:
                assert "127.0.0.1" not in k
                assert "WrongPassSecret" not in k
                assert alice_tok not in k
