"""Reproducible benchmark suite for TachyonPulse profiling overhead."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import os
import platform
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import psutil
import websockets

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.profiler.async_profiler import AsyncProfiler  # noqa: E402
from app.profiler.external_pid import ExternalPidProfiler  # noqa: E402
from app.profiler.thread_profiler import ThreadProfiler  # noqa: E402
from benchmarks.bench_app import _bench_work_payload  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return sorted_vals[lo]
    frac = idx - lo
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac


async def _drive_http_load(
    base_url: str,
    *,
    total_requests: int,
    concurrency: int,
    warmup_requests: int = 300,
) -> dict[str, float]:
    limits = httpx.Limits(max_connections=concurrency * 2, max_keepalive_connections=concurrency * 2)
    async with httpx.AsyncClient(base_url=base_url, limits=limits, timeout=10.0) as client:
        # Warmup phase
        warm_sem = asyncio.Semaphore(concurrency)

        async def _warm_one() -> None:
            async with warm_sem:
                r = await client.get("/bench/work")
                r.raise_for_status()

        await asyncio.gather(*(_warm_one() for _ in range(warmup_requests)))

        latencies_ms: list[float] = []
        sem = asyncio.Semaphore(concurrency)
        t_start = time.perf_counter()

        async def _req_one() -> None:
            async with sem:
                t0 = time.perf_counter()
                r = await client.get("/bench/work")
                r.raise_for_status()
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        await asyncio.gather(*(_req_one() for _ in range(total_requests)))
        elapsed_sec = time.perf_counter() - t_start

    latencies_ms.sort()
    return {
        "requests": float(total_requests),
        "elapsed_sec": round(elapsed_sec, 4),
        "rps": round(total_requests / elapsed_sec, 2),
        "avg_latency_ms": round(statistics.mean(latencies_ms), 3),
        "p50_latency_ms": round(_percentile(latencies_ms, 50), 3),
        "p95_latency_ms": round(_percentile(latencies_ms, 95), 3),
        "p99_latency_ms": round(_percentile(latencies_ms, 99), 3),
    }


def _process_tree_stats(root_proc: psutil.Process) -> tuple[float, int]:
    """Sum CPU seconds (user+system) and RSS bytes across root and child worker processes."""
    procs = [root_proc]
    try:
        procs.extend(root_proc.children(recursive=True))
    except psutil.Error:
        pass
    total_cpu = 0.0
    total_rss = 0
    for p in procs:
        try:
            ct = p.cpu_times()
            total_cpu += ct.user + ct.system
            total_rss += p.memory_info().rss
        except psutil.Error:
            continue
    return total_cpu, total_rss


async def _run_single_server_scenario(
    *,
    mode: str,
    rounds: int,
    requests_per_round: int,
    concurrency: int,
    with_ws: bool = False,
    with_session: bool = False,
    with_cprofile: bool = False,
    ws_interval_ms: int = 2000,
    sample_ms: int = 500,
) -> dict[str, Any]:
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    ws_url = f"ws://127.0.0.1:{port}/api/v1/ws/metrics?interval_ms={ws_interval_ms}"

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        env = os.environ.copy()
        env["TACHYON_BENCH_MODE"] = mode
        env["TACHYON_BENCH_DIR"] = td
        env["TACHYON_BENCH_SAMPLE_MS"] = str(sample_ms)
        env["PYTHONPATH"] = str(BACKEND_ROOT)

        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "benchmarks.bench_app:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            cwd=str(BACKEND_ROOT),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            ps_proc = psutil.Process(proc.pid)
            async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as probe:
                for _ in range(50):
                    try:
                        resp = await probe.get("/health")
                        if resp.status_code == 200:
                            break
                    except Exception:
                        await asyncio.sleep(0.15)
                else:
                    raise RuntimeError(f"Benchmark server ({mode}) failed to start.")

                session_id: str | None = None
                if mode == "tachyon" and with_session:
                    s_resp = await probe.post(
                        "/api/v1/sessions",
                        json={"name": "bench-session", "sample_interval_ms": sample_ms},
                    )
                    session_id = s_resp.json()["id"]

            ws_stop = asyncio.Event()
            ws_frames = 0
            ws_task: asyncio.Task[None] | None = None

            async def _ws_consumer() -> None:
                nonlocal ws_frames
                async with websockets.connect(ws_url) as ws:
                    while not ws_stop.is_set():
                        try:
                            await asyncio.wait_for(ws.recv(), timeout=0.5)
                            ws_frames += 1
                        except asyncio.TimeoutError:
                            continue

            if mode == "tachyon" and with_ws:
                ws_task = asyncio.create_task(_ws_consumer())
                await asyncio.sleep(0.2)

            round_results: list[dict[str, float]] = []
            for _ in range(rounds):
                cpu_before_sec, _ = _process_tree_stats(ps_proc)
                t0 = time.perf_counter()

                cp_task: asyncio.Task[Any] | None = None
                if mode == "tachyon" and with_cprofile:
                    async def _trigger_cp() -> None:
                        async with httpx.AsyncClient(base_url=base_url, timeout=15.0) as cp_client:
                            await cp_client.post(
                                "/api/v1/profiler/cprofile",
                                json={"duration_sec": 3.0, "top_n": 25},
                            )
                    cp_task = asyncio.create_task(_trigger_cp())

                metrics = await _drive_http_load(
                    base_url,
                    total_requests=requests_per_round,
                    concurrency=concurrency,
                )
                if cp_task is not None:
                    await cp_task

                wall_sec = time.perf_counter() - t0
                cpu_after_sec, rss_bytes = _process_tree_stats(ps_proc)
                cpu_delta = max(0.0, cpu_after_sec - cpu_before_sec)
                rss_mb = rss_bytes / (1024 * 1024)
                metrics["server_cpu_percent"] = round((cpu_delta / wall_sec) * 100.0, 2)
                metrics["server_rss_mb"] = round(rss_mb, 2)
                round_results.append(metrics)

            if ws_task is not None:
                ws_stop.set()
                await ws_task

            if session_id is not None:
                async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as closer:
                    await closer.post(f"/api/v1/sessions/{session_id}/stop")

            rps_vals = [r["rps"] for r in round_results]
            avg_lat_vals = [r["avg_latency_ms"] for r in round_results]
            p50_vals = [r["p50_latency_ms"] for r in round_results]
            p95_vals = [r["p95_latency_ms"] for r in round_results]
            p99_vals = [r["p99_latency_ms"] for r in round_results]
            cpu_vals = [r["server_cpu_percent"] for r in round_results]
            rss_vals = [r["server_rss_mb"] for r in round_results]

            return {
                "rounds": round_results,
                "ws_frames_received": ws_frames,
                "summary": {
                    "mean_rps": round(statistics.mean(rps_vals), 2),
                    "stdev_rps": round(statistics.stdev(rps_vals), 2) if len(rps_vals) > 1 else 0.0,
                    "cv_rps_pct": round(
                        (statistics.stdev(rps_vals) / statistics.mean(rps_vals)) * 100.0, 2
                    )
                    if len(rps_vals) > 1 and statistics.mean(rps_vals) > 0
                    else 0.0,
                    "min_rps": round(min(rps_vals), 2),
                    "max_rps": round(max(rps_vals), 2),
                    "mean_avg_latency_ms": round(statistics.mean(avg_lat_vals), 3),
                    "mean_p50_ms": round(statistics.mean(p50_vals), 3),
                    "mean_p95_ms": round(statistics.mean(p95_vals), 3),
                    "mean_p99_ms": round(statistics.mean(p99_vals), 3),
                    "mean_cpu_percent": round(statistics.mean(cpu_vals), 2),
                    "mean_rss_mb": round(statistics.mean(rss_vals), 2),
                },
            }
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


async def _run_microbenchmarks() -> dict[str, Any]:
    # 1. AsyncProfiler scan_tasks microbenchmark
    async_prof = AsyncProfiler(probe_interval_ms=200, lag_threshold_ms=50.0)
    async_prof.start()
    dummy_tasks = [
        asyncio.create_task(asyncio.sleep(0.5), name=f"micro-task-{i}")
        for i in range(25)
    ]
    await asyncio.sleep(0)
    t0 = time.perf_counter()
    for _ in range(100):
        async_prof.scan_tasks()
    async_scan_avg_ms = ((time.perf_counter() - t0) * 1000.0) / 100.0
    for t in dummy_tasks:
        t.cancel()
    await asyncio.gather(*dummy_tasks, return_exceptions=True)
    await async_prof.stop()

    # 2. ThreadProfiler snapshot microbenchmark (with 4 worker threads)
    stop_evt = threading.Event()
    workers = [
        threading.Thread(target=lambda: stop_evt.wait(5.0), name=f"bench-thread-{i}", daemon=True)
        for i in range(4)
    ]
    for w in workers:
        w.start()
    thread_prof = ThreadProfiler()
    t0 = time.perf_counter()
    for _ in range(100):
        thread_prof.collect_snapshot(include_dumps=True, max_frames=32)
    thread_dumps_avg_ms = ((time.perf_counter() - t0) * 1000.0) / 100.0

    t0 = time.perf_counter()
    for _ in range(100):
        thread_prof.collect_snapshot(include_dumps=False)
    thread_meta_avg_ms = ((time.perf_counter() - t0) * 1000.0) / 100.0
    stop_evt.set()
    for w in workers:
        w.join(timeout=2.0)

    # 3. ExternalPidProfiler list_python_processes & get_process_metadata microbenchmark
    ext_prof = ExternalPidProfiler()
    t0 = time.perf_counter()
    for _ in range(10):
        ext_prof.list_python_processes(limit=100)
    list_procs_avg_ms = ((time.perf_counter() - t0) * 1000.0) / 10.0

    my_pid = os.getpid()
    t0 = time.perf_counter()
    for _ in range(50):
        ext_prof.get_process_metadata(my_pid)
    proc_meta_avg_ms = ((time.perf_counter() - t0) * 1000.0) / 50.0

    return {
        "async_scan_25_tasks_avg_ms": round(async_scan_avg_ms, 4),
        "thread_snapshot_with_dumps_avg_ms": round(thread_dumps_avg_ms, 4),
        "thread_snapshot_no_dumps_avg_ms": round(thread_meta_avg_ms, 4),
        "list_python_processes_avg_ms": round(list_procs_avg_ms, 4),
        "get_process_metadata_avg_ms": round(proc_meta_avg_ms, 4),
    }


async def _run_deterministic_asgi_benchmarks(*, rounds: int = 5, requests_per_round: int = 1200) -> dict[str, Any]:
    """Measure pure in-process ASGI throughput with minimal TCP/process-startup noise."""
    from fastapi import FastAPI
    import cProfile

    def _build_plain() -> FastAPI:
        plain = FastAPI()

        @plain.get("/bench/work")
        async def _w() -> dict[str, int]:
            await asyncio.sleep(0)
            return _bench_work_payload(8000)

        return plain

    async def _measure_app(app: FastAPI, *, enable_session: bool = False, enable_cprofile: bool = False) -> dict[str, Any]:
        rps_list: list[float] = []
        lat_list: list[float] = []
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://asgi") as client:
            # Warmup
            for _ in range(150):
                await client.get("/bench/work")

            session_id: str | None = None
            if enable_session:
                r = await client.post("/api/v1/sessions", json={"name": "asgi-bench", "sample_interval_ms": 500})
                session_id = r.json()["id"]

            for _ in range(rounds):
                cp: cProfile.Profile | None = None
                if enable_cprofile:
                    cp = cProfile.Profile()
                    cp.enable()
                t0 = time.perf_counter()
                sem = asyncio.Semaphore(8)

                async def _one() -> float:
                    async with sem:
                        rt0 = time.perf_counter()
                        resp = await client.get("/bench/work")
                        resp.raise_for_status()
                        return (time.perf_counter() - rt0) * 1000.0

                lats = await asyncio.gather(*(_one() for _ in range(requests_per_round)))
                elapsed = time.perf_counter() - t0
                if cp is not None:
                    cp.disable()
                rps_list.append(requests_per_round / elapsed)
                lat_list.append(statistics.mean(lats))

            if session_id is not None:
                await client.post(f"/api/v1/sessions/{session_id}/stop")

        mean_rps = statistics.mean(rps_list)
        stdev_rps = statistics.stdev(rps_list) if len(rps_list) > 1 else 0.0
        return {
            "mean_rps": round(mean_rps, 2),
            "stdev_rps": round(stdev_rps, 2),
            "cv_rps_pct": round((stdev_rps / mean_rps) * 100.0, 2) if mean_rps > 0 else 0.0,
            "mean_latency_ms": round(statistics.mean(lat_list), 3),
        }

    plain_app = _build_plain()
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    base_res = await _measure_app(plain_app)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        settings = Settings(
            environment="production",
            log_level="WARNING",
            db_path=str(Path(td) / "asgi_bench.db"),
            default_sample_interval_ms=500,
            async_probe_interval_ms=200,
            watchdog_enabled=True,
        )
        tp_app = create_app(settings)
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)

        @tp_app.get("/bench/work")
        async def _tp_w() -> dict[str, int]:
            await asyncio.sleep(0)
            return _bench_work_payload(8000)

        async with tp_app.router.lifespan_context(tp_app):
            attached_res = await _measure_app(tp_app, enable_session=True, enable_cprofile=False)
            cprof_res = await _measure_app(tp_app, enable_session=False, enable_cprofile=True)

    att_deg = round(((base_res["mean_rps"] - attached_res["mean_rps"]) / base_res["mean_rps"]) * 100.0, 2)
    cp_deg = round(((base_res["mean_rps"] - cprof_res["mean_rps"]) / base_res["mean_rps"]) * 100.0, 2)
    return {
        "baseline": base_res,
        "tachyon_attached_with_session": attached_res,
        "tachyon_active_cprofile": cprof_res,
        "attached_throughput_degradation_pct": att_deg,
        "attached_within_2pct_target": att_deg < 2.0,
        "cprofile_throughput_degradation_pct": cp_deg,
    }


def _pct_diff(base: float, val: float) -> float:
    if base == 0:
        return 0.0
    return round(((val - base) / base) * 100.0, 2)


async def run_all(args: argparse.Namespace) -> dict[str, Any]:
    micro = await _run_microbenchmarks()
    deterministic_asgi = await _run_deterministic_asgi_benchmarks(rounds=5, requests_per_round=1000)

    baseline = await _run_single_server_scenario(
        mode="baseline",
        rounds=args.rounds,
        requests_per_round=args.requests,
        concurrency=args.concurrency,
    )
    attached = await _run_single_server_scenario(
        mode="tachyon",
        rounds=args.rounds,
        requests_per_round=args.requests,
        concurrency=args.concurrency,
        with_ws=False,
        with_session=True,
        sample_ms=args.sample_ms,
    )
    with_ws = await _run_single_server_scenario(
        mode="tachyon",
        rounds=args.rounds,
        requests_per_round=args.requests,
        concurrency=args.concurrency,
        with_ws=True,
        with_session=True,
        ws_interval_ms=args.ws_interval_ms,
        sample_ms=args.sample_ms,
    )
    with_cprofile = await _run_single_server_scenario(
        mode="tachyon",
        rounds=args.rounds,
        requests_per_round=args.requests,
        concurrency=args.concurrency,
        with_ws=False,
        with_session=False,
        with_cprofile=True,
        sample_ms=args.sample_ms,
    )

    base_rps = baseline["summary"]["mean_rps"]
    attached_deg = round(((base_rps - attached["summary"]["mean_rps"]) / base_rps) * 100.0, 2)
    ws_deg = round(((base_rps - with_ws["summary"]["mean_rps"]) / base_rps) * 100.0, 2)
    cp_deg = round(((base_rps - with_cprofile["summary"]["mean_rps"]) / base_rps) * 100.0, 2)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "label": args.label,
        "environment": {
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "cpu_count_logical": psutil.cpu_count(logical=True),
            "cpu_count_physical": psutil.cpu_count(logical=False),
            "memory_total_gb": round(psutil.virtual_memory().total / (1024 ** 3), 2),
        },
        "workload_parameters": {
            "rounds": args.rounds,
            "requests_per_round": args.requests,
            "concurrency": args.concurrency,
            "session_sample_interval_ms": args.sample_ms,
            "ws_interval_ms": args.ws_interval_ms,
        },
        "microbenchmarks": micro,
        "deterministic_asgi": deterministic_asgi,
        "scenarios": {
            "baseline": baseline,
            "tachyon_monitoring_attached": attached,
            "tachyon_with_websocket_stream": with_ws,
            "tachyon_active_cprofile_capture": with_cprofile,
        },
        "comparisons": {
            "attached_throughput_degradation_pct": attached_deg,
            "attached_within_2pct_target": attached_deg < 2.0,
            "attached_exceeds_noise_floor": abs(attached_deg) > max(
                baseline["summary"]["cv_rps_pct"],
                attached["summary"]["cv_rps_pct"],
            ),
            "attached_latency_delta_pct": _pct_diff(
                baseline["summary"]["mean_avg_latency_ms"],
                attached["summary"]["mean_avg_latency_ms"],
            ),
            "ws_throughput_degradation_pct": ws_deg,
            "ws_within_2pct_target": ws_deg < 2.0,
            "ws_exceeds_noise_floor": abs(ws_deg) > max(
                baseline["summary"]["cv_rps_pct"],
                with_ws["summary"]["cv_rps_pct"],
            ),
            "cprofile_throughput_degradation_pct": cp_deg,
        },
    }

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run TachyonPulse overhead benchmarks.")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--requests", type=int, default=800)
    parser.add_argument("--concurrency", type=int, default=12)
    parser.add_argument("--sample-ms", type=int, default=1000)
    parser.add_argument("--ws-interval-ms", type=int, default=2000)
    parser.add_argument("--label", type=str, default="benchmark")
    parser.add_argument("--output", type=str, default="")
    args = parser.parse_args()

    result = asyncio.run(run_all(args))
    print(json.dumps(
        {
            "label": result["label"],
            "microbenchmarks": result["microbenchmarks"],
            "deterministic_asgi": result["deterministic_asgi"],
            "baseline": result["scenarios"]["baseline"]["summary"],
            "attached": result["scenarios"]["tachyon_monitoring_attached"]["summary"],
            "with_ws": result["scenarios"]["tachyon_with_websocket_stream"]["summary"],
            "with_cprofile": result["scenarios"]["tachyon_active_cprofile_capture"]["summary"],
            "comparisons": result["comparisons"],
        },
        indent=2,
    ))


if __name__ == "__main__":
    main()
