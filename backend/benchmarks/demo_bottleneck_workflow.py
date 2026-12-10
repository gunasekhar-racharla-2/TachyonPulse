"""Reproducible end-to-end demonstration of bottleneck detection, diagnostics, fix, and comparison."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


# Sample catalog + orders dataset used by both slow and fast implementations
_CATALOG_IDS = [f"sku-{i:04d}" for i in range(600)]
_CATALOG_LIST = [(sku, (idx % 97) + 1.5) for idx, sku in enumerate(_CATALOG_IDS)]
_CATALOG_MAP = dict(_CATALOG_LIST)
_ORDERS = [f"sku-{(i * 7) % 600:04d}" for i in range(250)]


def compute_order_analytics_slow() -> float:
    """Bottleneck: O(N*M) linear catalog scan + redundant string formatting per order line."""
    total = 0.0
    tags: list[str] = []
    for order_sku in _ORDERS:
        # Linear scan through list instead of dict lookup (O(N*M))
        for catalog_sku, price in _CATALOG_LIST:
            if catalog_sku == order_sku:
                total += price * 1.05
                tags.append(f"{catalog_sku}:{price:.2f}")
                break
    return round(total + (len(tags) * 0.001), 2)


def compute_order_analytics_fast() -> float:
    """Optimized: O(N) hash-map lookup without redundant list/string allocations."""
    total = 0.0
    for order_sku in _ORDERS:
        price = _CATALOG_MAP.get(order_sku)
        if price is not None:
            total += price * 1.05
    return round(total + (len(_ORDERS) * 0.001), 2)


def _attach_demo_routes(app) -> None:  # type: ignore[no-untyped-def]
    @app.get("/demo/orders/slow")
    async def demo_slow_endpoint() -> dict[str, float | str]:
        # Intentionally repeats quadratic sync work in an async handler to block the event loop
        val = 0.0
        for _ in range(18):
            val = compute_order_analytics_slow()
        return {"mode": "slow", "total": val}

    @app.get("/demo/orders/fast")
    async def demo_fast_endpoint() -> dict[str, float | str]:
        val = 0.0
        for _ in range(18):
            val = compute_order_analytics_fast()
        return {"mode": "fast", "total": val}


async def _drive_workload(
    client: httpx.AsyncClient,
    path: str,
    *,
    requests_count: int,
) -> dict[str, float]:
    latencies_ms: list[float] = []
    t_start = time.perf_counter()
    for _ in range(requests_count):
        t0 = time.perf_counter()
        resp = await client.get(path)
        resp.raise_for_status()
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
    wall_sec = max(0.001, time.perf_counter() - t_start)
    ordered = sorted(latencies_ms)
    p95_idx = min(len(ordered) - 1, int(len(ordered) * 0.95))
    return {
        "requests": requests_count,
        "wall_sec": round(wall_sec, 4),
        "rps": round(requests_count / wall_sec, 2),
        "avg_ms": round(statistics.mean(latencies_ms), 3),
        "p95_ms": round(ordered[p95_idx], 3),
    }


def _redact_home_paths(value: object) -> object:
    home = str(Path.home())
    if isinstance(value, str):
        return value.replace(home, "<HOME>")
    if isinstance(value, list):
        return [_redact_home_paths(v) for v in value]
    if isinstance(value, dict):
        return {k: _redact_home_paths(v) for k, v in value.items()}
    return value


async def run_demo(requests_per_stage: int = 35) -> dict[str, object]:
    """Execute the 4-stage bottleneck -> diagnostic -> fix -> comparison demonstration."""
    with tempfile.TemporaryDirectory(prefix="tachyon_demo_") as tmpdir:
        settings = Settings(
            environment="test",
            log_level="WARNING",
            db_path=str(Path(tmpdir) / "demo.db"),
            async_probe_interval_ms=30,
            event_loop_lag_threshold_ms=10.0,
            watchdog_enabled=False,
        )
        app = create_app(settings)
        _attach_demo_routes(app)

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://demo") as client:
                # Configure tight async probe interval & lag threshold for clear bottleneck detection
                await client.post(
                    "/api/v1/profiler/async/config",
                    json={"probe_interval_ms": 30, "lag_threshold_ms": 10.0},
                )

                # Watch target monitors event-loop stalls on this service PID
                target = (
                    await client.post(
                        "/api/v1/incidents/targets",
                        json={
                            "name": "orders-service",
                            "pid": os.getpid(),
                            "timeout_ms": 25,
                            "cooldown_sec": 0.5,
                            "failure_threshold": 1,
                            "check_event_loop": True,
                            "enabled": False,
                        },
                    )
                ).json()
                target_id = target["id"]

                # --- Stage 1: Slow Implementation + cProfile + Lag/Incident Detection ---
                base_sess = (
                    await client.post(
                        "/api/v1/sessions",
                        json={"name": "orders-v1-slow", "sample_interval_ms": 150},
                    )
                ).json()
                base_id = base_sess["id"]

                cprof_task = asyncio.create_task(
                    client.post(
                        "/api/v1/profiler/cprofile",
                        json={"duration_sec": 1.6, "top_n": 30, "session_id": base_id},
                    )
                )
                await asyncio.sleep(0.02)
                slow_stats = await _drive_workload(
                    client, "/demo/orders/slow", requests_count=requests_per_stage
                )
                slow_cprof = (await cprof_task).json()
                slow_async = (await client.get("/api/v1/profiler/async")).json()

                # Trigger watchdog health probe to capture an automated diagnostic snapshot
                hang_check = (
                    await client.post(f"/api/v1/incidents/targets/{target_id}/check")
                ).json()
                incident_id = hang_check.get("incident_id")
                snapshot_id = hang_check.get("snapshot_id")
                if snapshot_id is None:
                    manual_snap = (
                        await client.post(
                            "/api/v1/snapshots",
                            json={"session_id": base_id, "label": "slow-bottleneck-diag"},
                        )
                    ).json()
                    snapshot_id = manual_snap["id"]

                snap_json_bytes = len(
                    (
                        await client.get(
                            f"/api/v1/snapshots/{snapshot_id}/export",
                            params={"format": "json"},
                        )
                    ).content
                )
                snap_html_bytes = len(
                    (
                        await client.get(
                            f"/api/v1/snapshots/{snapshot_id}/export",
                            params={"format": "html"},
                        )
                    ).content
                )
                await client.post(f"/api/v1/sessions/{base_id}/stop")

                # --- Stage 2/3: Optimized Implementation + Recovery ---
                # Let async loop settle before fast run
                await asyncio.sleep(0.1)
                comp_sess = (
                    await client.post(
                        "/api/v1/sessions",
                        json={"name": "orders-v2-fast", "sample_interval_ms": 150},
                    )
                ).json()
                comp_id = comp_sess["id"]

                cprof_fast_task = asyncio.create_task(
                    client.post(
                        "/api/v1/profiler/cprofile",
                        json={"duration_sec": 0.25, "top_n": 30, "session_id": comp_id},
                    )
                )
                await asyncio.sleep(0.01)
                fast_stats = await _drive_workload(
                    client, "/demo/orders/fast", requests_count=requests_per_stage
                )
                fast_cprof = (await cprof_fast_task).json()
                fast_async = (await client.get("/api/v1/profiler/async")).json()
                await client.post(f"/api/v1/sessions/{comp_id}/stop")

                recovery_check = (
                    await client.post(f"/api/v1/incidents/targets/{target_id}/check")
                ).json()

                # --- Stage 4: Differential Comparison & Report ---
                comparison = (
                    await client.post(
                        "/api/v1/comparisons",
                        json={
                            "name": "orders-v1-slow vs orders-v2-fast",
                            "baseline_session_id": base_id,
                            "comparison_session_id": comp_id,
                        },
                    )
                ).json()
                html_report = await client.get(
                    f"/api/v1/comparisons/{comparison['id']}/report"
                )

                speedup = round(fast_stats["rps"] / max(0.01, slow_stats["rps"]), 2)
                latency_reduction_pct = round(
                    ((slow_stats["avg_ms"] - fast_stats["avg_ms"]) / max(0.001, slow_stats["avg_ms"]))
                    * 100.0,
                    2,
                )

                top_slow_hotspot = next(
                    (
                        fn
                        for fn in slow_cprof["top_functions"]
                        if "compute_order_analytics" in fn["function_name"]
                    ),
                    slow_cprof["top_functions"][0] if slow_cprof["top_functions"] else None,
                )

                return {
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "requests_per_stage": requests_per_stage,
                    "baseline_slow": {
                        "workload": slow_stats,
                        "cprofile_total_calls": slow_cprof["total_calls"],
                        "top_hotspot": top_slow_hotspot,
                        "observed_max_lag_ms": slow_async["max_lag_ms"],
                        "blocker_events_count": slow_async["blocker_events_count"],
                    },
                    "diagnostics": {
                        "watchdog_failure_kind": hang_check.get("failure_kind"),
                        "incident_id": incident_id,
                        "snapshot_id": snapshot_id,
                        "snapshot_export_json_bytes": snap_json_bytes,
                        "snapshot_export_html_bytes": snap_html_bytes,
                        "recovery_healthy": recovery_check.get("healthy"),
                    },
                    "optimized_fast": {
                        "workload": fast_stats,
                        "cprofile_total_calls": fast_cprof["total_calls"],
                        "observed_max_lag_ms": fast_async["max_lag_ms"],
                    },
                    "comparison": {
                        "overall_status": comparison["overall_status"],
                        "compatibility_status": comparison["compatibility_status"],
                        "improvement_count": comparison["improvement_count"],
                        "regression_count": comparison["regression_count"],
                        "top_findings": comparison["findings"][:5],
                        "html_report_bytes": len(html_report.content),
                    },
                    "measured_gain": {
                        "throughput_speedup_x": speedup,
                        "avg_latency_reduction_pct": latency_reduction_pct,
                    },
                }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run TachyonPulse bottleneck demo & comparison")
    parser.add_argument("--requests", type=int, default=35)
    parser.add_argument(
        "--output",
        type=Path,
        default=BACKEND_DIR / "benchmarks" / "demo_results.json",
    )
    args = parser.parse_args()

    result = _redact_home_paths(asyncio.run(run_demo(requests_per_stage=args.requests)))
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Saved demo results to {args.output}")
    print(
        f"Slow: {result['baseline_slow']['workload']['rps']} RPS ({result['baseline_slow']['workload']['avg_ms']} ms avg) -> "
        f"Fast: {result['optimized_fast']['workload']['rps']} RPS ({result['optimized_fast']['workload']['avg_ms']} ms avg) "
        f"[{result['measured_gain']['throughput_speedup_x']}x speedup, "
        f"{result['measured_gain']['avg_latency_reduction_pct']}% latency reduction]"
    )


if __name__ == "__main__":
    main()
