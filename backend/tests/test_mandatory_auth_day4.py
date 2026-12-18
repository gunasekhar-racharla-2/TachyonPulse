"""Phase 10 Day 4: Mandatory REST authentication, route inventory, and production fail-closed checks."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi.routing import APIRoute, APIWebSocketRoute

from app.core.config import Settings
from app.main import create_app


def _walk_routes(routes, prefix: str = "") -> tuple[list[tuple[str, str, list[str]]], list[str]]:
    rest_routes: list[tuple[str, str, list[str]]] = []
    ws_routes: list[str] = []
    for route in routes:
        if isinstance(route, APIWebSocketRoute):
            ws_routes.append(prefix + route.path)
        elif isinstance(route, APIRoute):
            deps = [
                getattr(dep.call, "__name__", str(dep.call))
                for dep in route.dependant.dependencies
            ]
            for method in sorted(route.methods or []):
                if method in ("HEAD", "OPTIONS"):
                    continue
                rest_routes.append((method, prefix + route.path, deps))
        elif hasattr(route, "original_router"):
            inc_pfx = getattr(getattr(route, "include_context", None), "prefix", "")
            sub_router = route.original_router
            sub_pfx = prefix + inc_pfx
            sub_rest, sub_ws = _walk_routes(sub_router.routes, sub_pfx)
            rest_routes.extend(sub_rest)
            ws_routes.extend(sub_ws)
        elif hasattr(route, "routes"):
            sub_pfx = prefix + getattr(route, "prefix", "")
            sub_rest, sub_ws = _walk_routes(route.routes, sub_pfx)
            rest_routes.extend(sub_rest)
            ws_routes.extend(sub_ws)
    return rest_routes, ws_routes


def test_route_inventory_only_health_and_auth_entry_are_unauthenticated(tmp_path: Path) -> None:
    """Prove mechanically via FastAPI routing table that no operational endpoint uses get_optional_user or skips auth."""
    settings = Settings(environment="test", db_path=str(tmp_path / "inventory.db"))
    app = create_app(settings)
    rest_routes, ws_routes = _walk_routes(app.router.routes)
    assert "/api/v1/ws/metrics" in ws_routes
    assert len(rest_routes) >= 43

    expected_unauthenticated = {
        ("GET", "/health"),
        ("GET", "/api/v1/health"),
        ("POST", "/api/v1/auth/bootstrap"),
        ("POST", "/api/v1/auth/login"),
    }
    auth_deps = {"get_current_user", "get_current_auth", "_dependency"}

    for method, path, deps in rest_routes:
        assert "get_optional_user" not in deps, f"{method} {path} still uses get_optional_user"
        if (method, path) in expected_unauthenticated:
            continue
        assert any(d in auth_deps for d in deps), (
            f"Operational endpoint {method} {path} is missing mandatory auth dependency: {deps}"
        )


async def test_all_operational_rest_endpoints_require_authentication(tmp_path: Path) -> None:
    """Probe every operational endpoint without credentials and assert HTTP 401 while health stays public."""
    settings = Settings(
        environment="test",
        db_path=str(tmp_path / "mandatory_auth.db"),
        auth_secret_key="day4-mandatory-auth-secret-0123456789",
        allow_workload_simulator=True,
        rate_limit_enabled=False,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Public health endpoints succeed cleanly without credentials.
            assert (await client.get("/health")).status_code == 200
            assert (await client.get("/api/v1/health")).status_code == 200

            operational_probes: list[tuple[str, str, dict | None]] = [
                ("GET", "/api/v1/capabilities", None),
                ("GET", "/api/v1/processes", None),
                ("GET", "/api/v1/processes/1", None),
                ("POST", "/api/v1/processes/1/stack-samples", {}),
                ("GET", "/api/v1/profiler/async", None),
                ("POST", "/api/v1/profiler/async/config", {"lag_threshold_ms": 50.0}),
                ("POST", "/api/v1/profiler/async/simulate", {}),
                ("GET", "/api/v1/profiler/threads", None),
                ("GET", "/api/v1/profiler/resources", None),
                ("POST", "/api/v1/profiler/cprofile", {"duration_sec": 0.1}),
                ("POST", "/api/v1/sessions", {"name": "unauth-session"}),
                ("GET", "/api/v1/sessions", None),
                ("GET", "/api/v1/sessions/sess-1", None),
                ("GET", "/api/v1/sessions/sess-1/export", None),
                ("POST", "/api/v1/sessions/sess-1/stop", None),
                ("GET", "/api/v1/sessions/sess-1/metrics", None),
                ("POST", "/api/v1/snapshots", {"label": "unauth"}),
                ("GET", "/api/v1/snapshots", None),
                ("GET", "/api/v1/snapshots/snap-1", None),
                ("GET", "/api/v1/snapshots/snap-1/export", None),
                ("POST", "/api/v1/comparisons", {"baseline_session_id": "a", "comparison_session_id": "b"}),
                ("GET", "/api/v1/comparisons", None),
                ("GET", "/api/v1/comparisons/cmp-1", None),
                ("GET", "/api/v1/comparisons/cmp-1/report", None),
                ("GET", "/api/v1/incidents/targets", None),
                ("POST", "/api/v1/incidents/targets", {"name": "t1", "pid": 1}),
                ("DELETE", "/api/v1/incidents/targets/wt-1", None),
                ("POST", "/api/v1/incidents/targets/wt-1/check", None),
                ("GET", "/api/v1/incidents", None),
                ("GET", "/api/v1/incidents/inc-1", None),
                ("POST", "/api/v1/incidents/inc-1/status", {"status": "recovered"}),
                ("POST", "/api/v1/auth/logout", None),
                ("POST", "/api/v1/auth/ws-ticket", None),
                ("GET", "/api/v1/auth/me", None),
                ("GET", "/api/v1/auth/users", None),
                ("POST", "/api/v1/auth/users", {"username": "x", "password": "Password!1234", "role": "viewer"}),
                ("PATCH", "/api/v1/auth/users/u-1", {"is_active": False}),
                ("POST", "/api/v1/auth/api-keys", {"name": "unauth-k"}),
                ("GET", "/api/v1/auth/api-keys", None),
                ("DELETE", "/api/v1/auth/api-keys/k-1", None),
                ("GET", "/api/v1/auth/legacy/summary", None),
                ("POST", "/api/v1/auth/legacy/claim", {"target_user_id": "u-1"}),
            ]
            for method, path, payload in operational_probes:
                resp = await client.request(method, path, json=payload)
                assert resp.status_code == 401, f"Expected 401 for unauth {method} {path}, got {resp.status_code}"

            # Bootstrap admin and verify valid bearer token, API key, role guard, and revocation.
            assert (
                await client.post(
                    "/api/v1/auth/bootstrap",
                    json={"username": "adm", "password": "AdminPassword!2026"},
                )
            ).status_code == 201
            adm_tok = (
                await client.post(
                    "/api/v1/auth/login",
                    json={"username": "adm", "password": "AdminPassword!2026"},
                )
            ).json()["access_token"]
            adm_h = {"Authorization": f"Bearer {adm_tok}"}

            assert (await client.get("/api/v1/capabilities", headers=adm_h)).status_code == 200
            assert (await client.get("/api/v1/profiler/async", headers=adm_h)).status_code == 200
            assert (await client.get("/api/v1/profiler/threads", headers=adm_h)).status_code == 200

            # Provision a viewer user and test API key + role boundary
            await client.post(
                "/api/v1/auth/users",
                headers=adm_h,
                json={"username": "view_only", "password": "ViewerPassword!2026", "role": "viewer"},
            )
            v_tok = (
                await client.post(
                    "/api/v1/auth/login",
                    json={"username": "view_only", "password": "ViewerPassword!2026"},
                )
            ).json()["access_token"]
            v_key = (
                await client.post(
                    "/api/v1/auth/api-keys",
                    headers={"Authorization": f"Bearer {v_tok}"},
                    json={"name": "viewer-read-key"},
                )
            ).json()["secret_key"]

            assert (
                await client.get("/api/v1/capabilities", headers={"X-API-Key": v_key})
            ).status_code == 200
            assert (
                await client.post(
                    "/api/v1/sessions",
                    headers={"X-API-Key": v_key},
                    json={"name": "denied"},
                )
            ).status_code == 403

            # Revoke bearer token -> operational endpoints reject with 401
            assert (await client.post("/api/v1/auth/logout", headers=adm_h)).status_code == 200
            assert (await client.get("/api/v1/profiler/async", headers=adm_h)).status_code == 401


def test_production_fail_closed_configuration_validation(tmp_path: Path) -> None:
    db = str(tmp_path / "prod_cfg.db")
    base_kwargs = {
        "environment": "production",
        "db_path": db,
        "auth_mode": "required",
        "auth_secret_key": "StrongProductionSigningKey-2026-XyZ!",
        "cors_origins": ["https://profiler.example.com"],
        "debug": False,
        "allow_workload_simulator": False,
        "rate_limit_enabled": True,
        "watchdog_ssrf_protection": True,
    }
    # Baseline valid production configuration passes cleanly.
    create_app(Settings(**base_kwargs))

    bad_overrides = [
        {"auth_mode": "local_dev_bypass"},
        {"auth_secret_key": None},
        {"auth_secret_key": "aaaaaaaaaaaaaaaaaa"},
        {"debug": True},
        {"allow_workload_simulator": True},
        {"rate_limit_enabled": False},
        {"watchdog_ssrf_protection": False},
        {"cors_origins": ["*"]},
        {"cors_origins": []},
    ]
    for override in bad_overrides:
        with pytest.raises(RuntimeError, match="Unsafe configuration"):
            create_app(Settings(**{**base_kwargs, **override}))
