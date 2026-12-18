"""Tests for differential profiling, regression thresholds, SQLite persistence, and HTML reports."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import httpx

from app.core.config import Settings
from app.main import create_app
from app.profiler.differential import safe_pct_change


async def test_two_real_sessions_with_cprofile_end_to_end(
    async_client: httpx.AsyncClient,
) -> None:
    # Create baseline session + capture real cProfile snapshot + stop.
    base_resp = await async_client.post(
        "/api/v1/sessions",
        json={"name": "baseline-real-run", "sample_interval_ms": 80},
    )
    assert base_resp.status_code == 201
    base_id = base_resp.json()["id"]

    cp_base = await async_client.post(
        "/api/v1/profiler/cprofile",
        json={"duration_sec": 0.1, "top_n": 20, "session_id": base_id},
    )
    assert cp_base.status_code == 200
    assert cp_base.json()["snapshot_id"] is not None
    await async_client.post(f"/api/v1/sessions/{base_id}/stop")

    # Create comparison session + capture real cProfile snapshot + stop.
    comp_resp = await async_client.post(
        "/api/v1/sessions",
        json={"name": "comparison-real-run", "sample_interval_ms": 80},
    )
    assert comp_resp.status_code == 201
    comp_id = comp_resp.json()["id"]

    cp_comp = await async_client.post(
        "/api/v1/profiler/cprofile",
        json={"duration_sec": 0.15, "top_n": 20, "session_id": comp_id},
    )
    assert cp_comp.status_code == 200
    await async_client.post(f"/api/v1/sessions/{comp_id}/stop")

    # Run comparison endpoint.
    diff_resp = await async_client.post(
        "/api/v1/comparisons",
        json={
            "name": "Real Session Comparison",
            "baseline_session_id": base_id,
            "comparison_session_id": comp_id,
        },
    )
    assert diff_resp.status_code == 201
    diff = diff_resp.json()
    assert diff["name"] == "Real Session Comparison"
    assert diff["compatibility_status"] == "compatible"
    assert diff["function_comparison_available"] is True
    assert diff["flamegraph_source"] == "cprofile"
    assert diff["differential_flamegraph"] is not None
    assert len(diff["function_comparisons"]) >= 1
    assert len(diff["session_metric_deltas"]) >= 3

    comp_lookup = await async_client.get(f"/api/v1/comparisons/{diff['id']}")
    assert comp_lookup.status_code == 200
    assert comp_lookup.json()["id"] == diff["id"]

    history_resp = await async_client.get("/api/v1/comparisons")
    assert history_resp.status_code == 200
    assert any(item["id"] == diff["id"] for item in history_resp.json())

    report_resp = await async_client.get(f"/api/v1/comparisons/{diff['id']}/report")
    assert report_resp.status_code == 200
    assert "text/html" in report_resp.headers["content-type"]
    assert "attachment;" in report_resp.headers["content-disposition"]
    assert "TachyonPulse Differential Profiling Report" in report_resp.text
    assert "Real Session Comparison" in report_resp.text

    # Findings for function regressions should include likely root-cause attribution.
    fn_findings = [
        f for f in diff["findings"] if f["id"].startswith(("fn-time-", "fn-added-", "fn-calls-"))
    ]
    if fn_findings:
        assert any("Likely cause:" in f["description"] for f in fn_findings)


async def _auth_client(client: httpx.AsyncClient) -> str:
    await client.post(
        "/api/v1/auth/bootstrap",
        json={"username": "diff_admin", "password": "AdminPassword!2026"},
    )
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": "diff_admin", "password": "AdminPassword!2026"},
    )
    assert login.status_code == 200
    body = login.json()
    client.headers["Authorization"] = f"Bearer {body['access_token']}"
    return str(body["user"]["id"])


async def test_regression_detection_thresholds_and_zero_baseline_safety(
    test_settings: Settings,
) -> None:
    app = create_app(test_settings)
    async with app.router.lifespan_context(app):
        container = app.state.container
        repo = container.repository
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            owner_id = await _auth_client(client)

            base_sess = repo.create_session(
                name="base-<script>alert(1)</script>",
                target_pid=111,
                sample_interval_ms=500,
                owner_id=owner_id,
            )
            comp_sess = repo.create_session(
                name="comp-regression",
                target_pid=111,
                sample_interval_ms=500,
                owner_id=owner_id,
            )

            now = datetime.now(timezone.utc)
            # Record real-shaped resource and async metrics showing CPU, memory, and lag regressions.
            repo.record_metric(
                session_id=base_sess.id,
                metric_type="resource",
                recorded_at=now,
                cpu_percent=10.0,
                memory_rss_bytes=50 * 1024 * 1024,
                active_threads=4,
                payload={},
            )
            repo.record_metric(
                session_id=comp_sess.id,
                metric_type="resource",
                recorded_at=now,
                cpu_percent=25.0,
                memory_rss_bytes=90 * 1024 * 1024,
                active_threads=6,
                payload={},
            )
            repo.record_metric(
                session_id=base_sess.id,
                metric_type="async",
                recorded_at=now,
                event_loop_lag_ms=5.0,
                active_async_tasks=2,
                payload={},
            )
            repo.record_metric(
                session_id=comp_sess.id,
                metric_type="async",
                recorded_at=now,
                event_loop_lag_ms=65.0,
                active_async_tasks=5,
                payload={},
            )

            # Store cprofile snapshots with regressed, improved, zero-baseline, added, and removed functions.
            repo.create_snapshot(
                session_id=base_sess.id,
                label="cp-base",
                snapshot_type="cprofile",
                pid=111,
                metadata={},
                owner_id=owner_id,
                payload={
                "total_calls": 150,
                "top_functions": [
                    {
                        "function_name": "parse_payload",
                        "filename": "/app/parser.py",
                        "lineno": 12,
                        "primitive_calls": 50,
                        "total_calls": 50,
                        "total_time_sec": 0.010,
                        "cumulative_time_sec": 0.020,
                    },
                    {
                        "function_name": "serialize_fast",
                        "filename": "/app/serializer.py",
                        "lineno": 30,
                        "primitive_calls": 40,
                        "total_calls": 40,
                        "total_time_sec": 0.020,
                        "cumulative_time_sec": 0.040,
                    },
                    {
                        "function_name": "zero_baseline_fn",
                        "filename": "/app/edge.py",
                        "lineno": 5,
                        "primitive_calls": 10,
                        "total_calls": 10,
                        "total_time_sec": 0.0,
                        "cumulative_time_sec": 0.0,
                    },
                    {
                        "function_name": "old_helper",
                        "filename": "/app/legacy.py",
                        "lineno": 8,
                        "primitive_calls": 20,
                        "total_calls": 20,
                        "total_time_sec": 0.010,
                        "cumulative_time_sec": 0.012,
                    },
                ],
            },
        )
            repo.create_snapshot(
                session_id=comp_sess.id,
                label="cp-comp",
                snapshot_type="cprofile",
                pid=111,
                metadata={},
                owner_id=owner_id,
                payload={
                "total_calls": 260,
                "top_functions": [
                    {
                        "function_name": "parse_payload",
                        "filename": "/app/parser.py",
                        "lineno": 12,
                        "primitive_calls": 100,
                        "total_calls": 100,
                        "total_time_sec": 0.035,
                        "cumulative_time_sec": 0.055,
                    },
                    {
                        "function_name": "serialize_fast",
                        "filename": "/app/serializer.py",
                        "lineno": 30,
                        "primitive_calls": 40,
                        "total_calls": 40,
                        "total_time_sec": 0.005,
                        "cumulative_time_sec": 0.010,
                    },
                    {
                        "function_name": "zero_baseline_fn",
                        "filename": "/app/edge.py",
                        "lineno": 5,
                        "primitive_calls": 10,
                        "total_calls": 10,
                        "total_time_sec": 0.008,
                        "cumulative_time_sec": 0.008,
                    },
                    {
                        "function_name": "new_blocking_io",
                        "filename": "/app/io.py",
                        "lineno": 99,
                        "primitive_calls": 15,
                        "total_calls": 15,
                        "total_time_sec": 0.025,
                        "cumulative_time_sec": 0.030,
                    },
                ],
            },
        )
            repo.stop_session(base_sess.id)
            repo.stop_session(comp_sess.id)

            resp = await client.post(
                "/api/v1/comparisons",
                json={
                    "baseline_session_id": base_sess.id,
                    "comparison_session_id": comp_sess.id,
                },
            )
            assert resp.status_code == 201
            data = resp.json()
            assert data["overall_status"] == "regressed"
            assert data["regression_count"] >= 4
            assert data["improvement_count"] >= 2

            by_fn = {item["function_name"]: item for item in data["function_comparisons"]}
            assert by_fn["parse_payload"]["status"] == "regressed"
            assert by_fn["parse_payload"]["severity"] == "critical"
            assert by_fn["serialize_fast"]["status"] == "improved"
            assert by_fn["zero_baseline_fn"]["cumulative_time_pct_change"] is None
            assert by_fn["zero_baseline_fn"]["status"] == "regressed"
            assert by_fn["new_blocking_io"]["status"] == "added"
            assert by_fn["old_helper"]["status"] == "removed"

            # Verify threshold overrides suppress minor regressions when raised high.
            relaxed_resp = await client.post(
                "/api/v1/comparisons",
                json={
                    "baseline_session_id": base_sess.id,
                    "comparison_session_id": comp_sess.id,
                    "thresholds": {
                        "exec_time_pct_warning": 500.0,
                        "exec_time_pct_critical": 900.0,
                        "min_time_delta_ms": 500.0,
                        "call_count_pct_warning": 500.0,
                        "call_count_pct_critical": 900.0,
                        "cpu_pct_warning": 500.0,
                        "cpu_pct_critical": 900.0,
                        "memory_pct_warning": 500.0,
                        "memory_pct_critical": 900.0,
                        "lag_ms_warning": 500.0,
                        "lag_ms_critical": 900.0,
                    },
                },
            )
            assert relaxed_resp.status_code == 201
            assert relaxed_resp.json()["regression_count"] == 0

            # Verify HTML report escapes <script> tags safely.
            html_resp = await client.get(f"/api/v1/comparisons/{data['id']}/report")
            assert html_resp.status_code == 200
            assert "<script>alert(1)</script>" not in html_resp.text
            assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_resp.text


async def test_incomplete_incompatible_and_validation_cases(
    async_client: httpx.AsyncClient,
) -> None:
    # Session 1: active session with resource metrics only (no cProfile).
    s1 = (
        await async_client.post(
            "/api/v1/sessions",
            json={"name": "resource-only-session", "sample_interval_ms": 100},
        )
    ).json()["id"]
    await asyncio.sleep(0.05)

    # Session 2: stopped session with cProfile snapshot.
    s2 = (
        await async_client.post(
            "/api/v1/sessions",
            json={"name": "cprofile-session", "sample_interval_ms": 100},
        )
    ).json()["id"]
    await async_client.post(
        "/api/v1/profiler/cprofile",
        json={"duration_sec": 0.08, "top_n": 10, "session_id": s2},
    )
    await async_client.post(f"/api/v1/sessions/{s2}/stop")

    # Partial compatibility: s1 is active & lacks cProfile, s2 has cProfile.
    partial_resp = await async_client.post(
        "/api/v1/comparisons",
        json={"baseline_session_id": s1, "comparison_session_id": s2},
    )
    assert partial_resp.status_code == 201
    partial = partial_resp.json()
    assert partial["compatibility_status"] == "partial"
    assert partial["function_comparison_available"] is False
    assert partial["flamegraph_source"] == "unavailable"
    assert len(partial["compatibility_warnings"]) >= 2

    # Same-session comparison -> 422 validation error.
    same_resp = await async_client.post(
        "/api/v1/comparisons",
        json={"baseline_session_id": s1, "comparison_session_id": s1},
    )
    assert same_resp.status_code == 422

    # Missing session -> 404.
    missing_sess = await async_client.post(
        "/api/v1/comparisons",
        json={"baseline_session_id": s1, "comparison_session_id": "does-not-exist"},
    )
    assert missing_sess.status_code == 404

    # Missing comparison -> 404.
    missing_comp = await async_client.get("/api/v1/comparisons/does-not-exist")
    assert missing_comp.status_code == 404

    await async_client.post(f"/api/v1/sessions/{s1}/stop")


async def test_thread_dump_differential_fallback_and_empty_incompatible(
    test_settings: Settings,
) -> None:
    app = create_app(test_settings)
    async with app.router.lifespan_context(app):
        repo = app.state.container.repository
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            owner_id = await _auth_client(client)
            empty1 = repo.create_session(
                name="empty-1", target_pid=1, sample_interval_ms=500, owner_id=owner_id
            )
            empty2 = repo.create_session(
                name="empty-2", target_pid=1, sample_interval_ms=500, owner_id=owner_id
            )
            repo.stop_session(empty1.id)
            repo.stop_session(empty2.id)

            incomp = await client.post(
                "/api/v1/comparisons",
                json={"baseline_session_id": empty1.id, "comparison_session_id": empty2.id},
            )
            assert incomp.status_code == 201
            assert incomp.json()["compatibility_status"] == "incompatible"
            assert incomp.json()["overall_status"] == "insufficient_data"

            # Now create two sessions with manual snapshots containing thread_dumps (no cProfile).
            m1 = (
                await client.post("/api/v1/sessions", json={"name": "manual-1"})
            ).json()["id"]
            m2 = (
                await client.post("/api/v1/sessions", json={"name": "manual-2"})
            ).json()["id"]
            await client.post(
                "/api/v1/snapshots",
                json={"session_id": m1, "label": "snap-1", "include_thread_dumps": True},
            )
            await client.post(
                "/api/v1/snapshots",
                json={"session_id": m2, "label": "snap-2", "include_thread_dumps": True},
            )
            await client.post(f"/api/v1/sessions/{m1}/stop")
            await client.post(f"/api/v1/sessions/{m2}/stop")

            td_comp = await client.post(
                "/api/v1/comparisons",
                json={"baseline_session_id": m1, "comparison_session_id": m2},
            )
            assert td_comp.status_code == 201
            body = td_comp.json()
            assert body["function_comparison_available"] is False
            assert body["flamegraph_source"] == "thread_dumps"
            assert body["differential_flamegraph"] is not None


def test_differential_root_cause_attribution() -> None:
    from app.profiler.differential import _classify_regression_cause

    cpu_key, cpu_desc = _classify_regression_cause(
        self_delta_ms=90.0, cum_delta_ms=100.0, calls_pct=5.0
    )
    assert cpu_key == "cpu_self_time"
    assert "CPU self-time" in cpu_desc

    call_key, call_desc = _classify_regression_cause(
        self_delta_ms=10.0, cum_delta_ms=50.0, calls_pct=120.0
    )
    assert call_key == "call_amplification"
    assert "Call-count amplification" in call_desc

    wait_key, wait_desc = _classify_regression_cause(
        self_delta_ms=5.0, cum_delta_ms=150.0, calls_pct=0.0
    )
    assert wait_key == "downstream_wait"
    assert "Downstream" in wait_desc


def test_safe_pct_change_edge_cases() -> None:
    assert safe_pct_change(None, 10.0) is None
    assert safe_pct_change(10.0, None) is None
    assert safe_pct_change(0.0, 25.0) is None
    assert safe_pct_change(10.0, 15.0) == 50.0
    assert safe_pct_change(20.0, 10.0) == -50.0
