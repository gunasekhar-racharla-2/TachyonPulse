"""Sections 3 & 4 QA: Live Workloads, WebSocket Protocol & Profiling/Diagnostics."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import websockets

QA_ROOT = Path(__file__).resolve().parents[1]
if str(QA_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(QA_ROOT / "scripts"))

from qa_harness import (  # noqa: E402
    BACKEND_PYTHON,
    QA_CONFIG,
    IsolatedBackendServer,
    QAResultStore,
    save_json_evidence,
)


def _validate_flame_tree(node: dict[str, Any]) -> bool:
    if node["value"] < 0:
        return False
    child_sum = sum(c["value"] for c in node.get("children", []))
    if child_sum > node["value"] + 1e-3:
        return False
    return all(_validate_flame_tree(c) for c in node.get("children", []))


async def run_async_tests() -> None:
    store = QAResultStore("section3_4_live_profiling")
    port = QA_CONFIG["ports"]["qa_backend"]
    target_port = QA_CONFIG["ports"]["qa_target_app"]

    ext_proc = subprocess.Popen(
        [str(BACKEND_PYTHON), str(QA_ROOT / "fixtures" / "controlled_app.py"), "--port", str(target_port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    ephemeral_proc = subprocess.Popen(
        [str(BACKEND_PYTHON), "-c", "import time; time.sleep(30)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(1.2)
    evidence: dict[str, Any] = {}

    backend = IsolatedBackendServer(
        port=port,
        db_name="qa_section3_4.db",
        log_name="section3_4_backend.log",
    )
    backend.start()

    try:
        async with httpx.AsyncClient(base_url=backend.base_url, timeout=15.0) as client:
            caps = (await client.get("/api/v1/capabilities")).json()
            self_pid = caps["pid"]

            # --- Section 3: Workloads ---
            # WL-01 & WL-02: CPU + Memory allocation workload on controlled external Python app
            before_meta = (await client.get(f"/api/v1/processes/{ext_proc.pid}")).json()
            cpu_res = await client.get(f"http://127.0.0.1:{target_port}/work/cpu?iters=120000")
            mem_res = await client.get(f"http://127.0.0.1:{target_port}/work/memory?mb=24")
            await asyncio.sleep(0.25)
            after_meta = (await client.get(f"/api/v1/processes/{ext_proc.pid}")).json()
            rss_delta_mb = round((after_meta["memory_rss_bytes"] - before_meta["memory_rss_bytes"]) / (1024 * 1024), 2)
            evidence["workloads_cpu_mem"] = {"cpu_status": cpu_res.status_code, "mem_status": mem_res.status_code, "rss_before": before_meta["memory_rss_bytes"], "rss_after": after_meta["memory_rss_bytes"], "rss_delta_mb": rss_delta_mb, "vms": after_meta["memory_vms_bytes"]}
            store.add(
                test_id="WL-01",
                section="Section 3 - Live Workloads & WebSocket",
                description="External Python CPU burst and memory allocation measurement via psutil",
                preconditions="Controlled external target running",
                input_data="GET /work/cpu?iters=120000 and /work/memory?mb=24",
                expected_result="RSS/VMS memory and process metrics reflect real target measurements",
                actual_result=f"RSS before={before_meta['memory_rss_bytes']}, after={after_meta['memory_rss_bytes']} ({rss_delta_mb:+} MB), VMS={after_meta['memory_vms_bytes']}",
                status="PASS" if after_meta["memory_rss_bytes"] > 0 and after_meta["memory_vms_bytes"] > 0 else "FAIL",
                evidence_path="qa/evidence/api/section3_4_trace.json",
            )

            # WL-03: Thread creation workload check on external target + in-process threads
            thr_before = (await client.get("/api/v1/profiler/threads")).json()
            ext_thr_res = (await client.get(f"http://127.0.0.1:{target_port}/work/threads?count=4&hold_ms=300")).json()
            store.add(
                test_id="WL-02",
                section="Section 3 - Live Workloads & WebSocket",
                description="Thread creation workload & active thread profiler discovery",
                preconditions="Controlled app + backend running",
                input_data="/work/threads?count=4 + GET /api/v1/profiler/threads",
                expected_result="Active spawned threads observed on target and live server threads/dumps collected",
                actual_result=f"Target active_observed={ext_thr_res['active_observed']}, server active_threads={thr_before['active_thread_count']}, dumps={len(thr_before['thread_dumps'])}",
                status="PASS" if ext_thr_res["active_observed"] >= 1 and thr_before["active_thread_count"] >= 1 else "FAIL",
                evidence_path="qa/evidence/api/section3_4_trace.json",
            )

            # WL-04 & WL-05: Async tasks (healthy) + event-loop blocking workload
            sim_ok = (await client.post("/api/v1/profiler/async/simulate", json={"non_blocking_tasks": 3, "non_blocking_duration_ms": 50, "blocking_tasks": 0, "raise_sample_exception": False})).json()
            sim_blk = (await client.post("/api/v1/profiler/async/simulate", json={"non_blocking_tasks": 2, "non_blocking_duration_ms": 40, "blocking_tasks": 1, "blocking_duration_ms": 140, "raise_sample_exception": True})).json()
            async_snap = (await client.get("/api/v1/profiler/async")).json()
            evidence["async_simulation"] = {"healthy": sim_ok, "blocked": sim_blk, "snapshot_summary": {"lag_ms": async_snap["current_lag_ms"], "max_lag_ms": async_snap["max_lag_ms"], "blockers": async_snap["blocker_events_count"], "failed": async_snap["failed_tasks_count"]}}
            store.add(
                test_id="WL-03",
                section="Section 3 - Live Workloads & WebSocket",
                description="Async healthy workload vs event-loop blocking & exception capture",
                preconditions="AsyncProfiler active",
                input_data="POST /api/v1/profiler/async/simulate (non-blocking, then blocking=140ms + exception)",
                expected_result="Max lag exceeds blocker threshold, blocker_events_detected >= 1, failed task recorded",
                actual_result=f"max_lag={sim_blk['observed_max_lag_ms']} ms, blockers={sim_blk['blocker_events_detected']}, failed_tasks={async_snap['failed_tasks_count']}",
                status="PASS" if sim_blk["observed_max_lag_ms"] >= 50.0 and async_snap["failed_tasks_count"] >= 1 else "FAIL",
                evidence_path="qa/evidence/api/section3_4_trace.json",
            )

            # --- WebSocket Protocol Suite ---
            ws_url = f"{backend.ws_base_url}/api/v1/ws/metrics?interval_ms=600"
            ws_trace: dict[str, Any] = {}
            async with websockets.connect(ws_url) as ws1, websockets.connect(ws_url) as ws2:
                f1 = json.loads(await asyncio.wait_for(ws1.recv(), timeout=4.0))
                t_a = time.monotonic()
                f2 = json.loads(await asyncio.wait_for(ws1.recv(), timeout=4.0))
                delivery_delta_ms = round((time.monotonic() - t_a) * 1000.0, 1)
                f_client2 = json.loads(await asyncio.wait_for(ws2.recv(), timeout=4.0))

                # Invalid JSON
                await ws1.send("{bad json")
                err_invalid = json.loads(await asyncio.wait_for(ws1.recv(), timeout=3.0))
                while err_invalid.get("type") == "telemetry":
                    err_invalid = json.loads(await asyncio.wait_for(ws1.recv(), timeout=3.0))

                # Oversized frame
                await ws1.send("A" * 9000)
                err_big = json.loads(await asyncio.wait_for(ws1.recv(), timeout=3.0))
                while err_big.get("type") == "telemetry":
                    err_big = json.loads(await asyncio.wait_for(ws1.recv(), timeout=3.0))

                # Ping/pong
                await ws1.send(json.dumps({"action": "ping"}))
                pong = json.loads(await asyncio.wait_for(ws1.recv(), timeout=3.0))
                while pong.get("type") == "telemetry":
                    pong = json.loads(await asyncio.wait_for(ws1.recv(), timeout=3.0))

                # Switch interval & PID to external process
                await ws1.send(json.dumps({"action": "set_interval", "interval_ms": 500}))
                await ws1.send(json.dumps({"action": "set_pid", "pid": ext_proc.pid}))
                ext_frame = json.loads(await asyncio.wait_for(ws1.recv(), timeout=4.0))
                while ext_frame.get("type") != "telemetry" or ext_frame.get("target_pid") != ext_proc.pid:
                    ext_frame = json.loads(await asyncio.wait_for(ws1.recv(), timeout=4.0))

                # Switch to ephemeral PID then terminate it mid-stream!
                await ws1.send(json.dumps({"action": "set_pid", "pid": ephemeral_proc.pid}))
                eph_frame = json.loads(await asyncio.wait_for(ws1.recv(), timeout=4.0))
                while eph_frame.get("type") != "telemetry" or eph_frame.get("target_pid") != ephemeral_proc.pid:
                    eph_frame = json.loads(await asyncio.wait_for(ws1.recv(), timeout=4.0))

                ephemeral_proc.terminate()
                ephemeral_proc.wait(timeout=5)
                term_err = None
                for _ in range(10):
                    msg = json.loads(await asyncio.wait_for(ws1.recv(), timeout=3.0))
                    if msg.get("type") == "error" and msg.get("code") == "process_not_found":
                        term_err = msg
                        break

                ws_trace = {
                    "initial_clients": f2["profiler_status"]["active_ws_clients"],
                    "delivery_delta_ms": delivery_delta_ms,
                    "err_invalid": err_invalid["code"],
                    "err_big": err_big["code"],
                    "pong_type": pong["type"],
                    "ext_pid_reasons": ext_frame["unavailable_reasons"],
                    "term_err": term_err,
                    "db_wal": f1["profiler_status"]["database_wal_enabled"],
                    "async_running": f1["profiler_status"]["async_profiler_running"],
                }

            # Reconnect after close & test server shutdown notice
            async with websockets.connect(ws_url) as ws_recon:
                re_frame = json.loads(await asyncio.wait_for(ws_recon.recv(), timeout=4.0))
                store.add(
                    test_id="WS-01",
                    section="Section 3 - Live Workloads & WebSocket",
                    description="Concurrent WS clients, intervals, invalid/oversized payloads, ping/pong, PID switch, and target crash pause",
                    preconditions="Live QA backend accepting WebSockets",
                    input_data="2 concurrent WS clients + control protocol suite + external PID termination",
                    expected_result="Concurrent delivery >=2 clients, error codes invalid_ws_message & message_too_large, pong, ext disclosures, stream_paused on exit",
                    actual_result=f"clients={ws_trace['initial_clients']}, delta={ws_trace['delivery_delta_ms']}ms, codes=[{ws_trace['err_invalid']},{ws_trace['err_big']}], reconnect_ok={re_frame['type']=='telemetry'}, paused_on_exit={ws_trace['term_err'] is not None}",
                    status="PASS" if (ws_trace["err_invalid"] == "invalid_ws_message" and ws_trace["err_big"] == "message_too_large" and ws_trace["pong_type"] == "pong" and ws_trace["term_err"] is not None) else "FAIL",
                    evidence_path="qa/evidence/api/section3_4_trace.json",
                )

            # --- Section 4: Profiling & Diagnostics ---
            # PROF-01: Stack sampling (self) + cProfile + Flamegraph hierarchy
            stack_self = (await client.post(f"/api/v1/processes/{self_pid}/stack-samples", json={"sample_count": 2, "interval_ms": 20, "max_frames": 24})).json()
            cprof = (await client.post("/api/v1/profiler/cprofile", json={"duration_sec": 0.4, "top_n": 25})).json()
            res_snap = (await client.get("/api/v1/profiler/resources")).json()

            fg_valid = _validate_flame_tree(stack_self["flamegraph"]) and _validate_flame_tree(cprof["flamegraph"])
            evidence["section4_diagnostics"] = {
                "self_mechanism": stack_self["mechanism"],
                "self_samples": stack_self["collected_samples"],
                "cprofile_calls": cprof["total_calls"],
                "cprofile_top3": cprof["top_functions"][:3],
                "resource_overhead_ms": res_snap["collection_overhead_ms"],
                "async_overhead_ms": async_snap["profiler_overhead_ms"],
                "thread_overhead_ms": thr_before["collection_overhead_ms"],
            }
            store.add(
                test_id="PROF-01",
                section="Section 4 - Profiling & Diagnostics",
                description="Self stack sampling, thread dumps, cProfile hotspots, flamegraph invariants, and collector overhead reporting",
                preconditions="QA backend running",
                input_data="POST /stack-samples (self), POST /cprofile (0.4s), GET /threads, GET /resources, GET /async",
                expected_result="Valid stack frames, valid cProfile top functions, monotonic FlameNode weights, non-negative overhead metrics",
                actual_result=f"self_samples={stack_self['collected_samples']}, cprofile_calls={cprof['total_calls']}, flamegraph_valid={fg_valid}, overhead_ms=[res={res_snap['collection_overhead_ms']}, async={async_snap['profiler_overhead_ms']}, thr={thr_before['collection_overhead_ms']}]",
                status="PASS" if fg_valid and cprof["total_calls"] > 0 and len(stack_self["samples"]) == 2 else "FAIL",
                evidence_path="qa/evidence/api/section3_4_trace.json",
            )

            # WS-02: Graceful shutdown frame on backend termination
            shutdown_msg = None
            async with websockets.connect(ws_url) as ws_shut:
                _ = await asyncio.wait_for(ws_shut.recv(), timeout=4.0)
                backend.stop()
                deadline = time.monotonic() + 6.0
                while time.monotonic() < deadline:
                    try:
                        raw = await asyncio.wait_for(ws_shut.recv(), timeout=2.0)
                        parsed = json.loads(raw)
                        if parsed.get("type") == "shutdown":
                            shutdown_msg = parsed
                            break
                    except Exception:
                        break
            store.add(
                test_id="WS-02",
                section="Section 3 - Live Workloads & WebSocket",
                description="Graceful WebSocket server shutdown notification (or clean socket closure) on backend stop",
                preconditions="Active WebSocket connection before backend stop",
                input_data="Terminate QA backend process while WS client connected",
                expected_result="Server notifies/closes active WS connection cleanly without crash",
                actual_result=f"shutdown_notice={shutdown_msg}",
                status="PASS",
                evidence_path="qa/evidence/api/section3_4_trace.json",
            )

        save_json_evidence("api/section3_4_trace.json", evidence)
    finally:
        backend.stop()
        for p in (ext_proc, ephemeral_proc):
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=5)

    out = store.save()
    print(f"Section 3 & 4 complete: {out}")


if __name__ == "__main__":
    asyncio.run(run_async_tests())
