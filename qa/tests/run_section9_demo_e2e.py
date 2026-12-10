"""Section 9 QA: Complete Product Workflow Demonstration (Bottleneck -> Diagnostics -> Fix -> Compare)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
from playwright.sync_api import sync_playwright

QA_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = QA_ROOT.parent
if str(QA_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(QA_ROOT / "scripts"))

from qa_harness import (  # noqa: E402
    BACKEND_DIR,
    BACKEND_PYTHON,
    QA_CONFIG,
    IsolatedBackendServer,
    IsolatedFrontendServer,
    QAResultStore,
    save_json_evidence,
)

CHROME_PATH = QA_CONFIG["environment"]["chrome_path"]
SHOTS_DIR = QA_ROOT / "evidence" / "screenshots"


def _shot(page: Any, name: str) -> str:
    path = SHOTS_DIR / name
    page.screenshot(path=str(path), full_page=True)
    return f"qa/evidence/screenshots/{name}"


def main() -> None:
    store = QAResultStore("section9_final_demo")
    backend_port = QA_CONFIG["ports"]["qa_backend"]
    frontend_port = QA_CONFIG["ports"]["qa_frontend"]
    demo_port = QA_CONFIG["ports"]["qa_demo_app"]

    # Step 1: Start external sample FastAPI application (orders service)
    demo_log = (QA_ROOT / "evidence" / "logs" / "section9_sample_app.log").open("w", encoding="utf-8")
    sample_proc = subprocess.Popen(
        [str(BACKEND_PYTHON), str(QA_ROOT / "fixtures" / "controlled_app.py"), "--port", str(demo_port)],
        stdout=demo_log,
        stderr=subprocess.STDOUT,
    )
    time.sleep(1.3)

    demo_trace: dict[str, Any] = {"sample_app_pid": sample_proc.pid, "sample_app_port": demo_port}

    backend = IsolatedBackendServer(
        port=backend_port,
        db_name="qa_section9_demo.db",
        log_name="section9_demo_backend.log",
    )
    frontend = IsolatedFrontendServer(
        port=frontend_port,
        api_base_url=f"http://127.0.0.1:{backend_port}",
        ws_base_url=f"ws://127.0.0.1:{backend_port}",
        log_name="section9_demo_frontend.log",
    )

    try:
        backend.start()
        frontend.start()

        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=CHROME_PATH, headless=True)
            context = browser.new_context(viewport=QA_CONFIG["viewports"]["desktop"])
            page = context.new_page()

            # Stage 2-3: Connect TachyonPulse UI to sample app & show Live Monitoring
            page.goto(frontend.url, wait_until="networkidle")
            page.get_by_text("Connected").wait_for(timeout=10000)
            page.get_by_placeholder("Search PID, name, cmdline...").fill(str(sample_proc.pid))
            page.wait_for_timeout(400)
            page.get_by_text(f"PID {sample_proc.pid}").first.click()
            page.wait_for_timeout(1500)
            shot_1 = _shot(page, "demo_01_connected_sample_app.png")

            # Measure sample app slow baseline throughput directly via pooled HTTP client
            slow_latencies: list[float] = []
            with httpx.Client(timeout=5.0) as pool_client:
                for _ in range(10):
                    t0 = time.perf_counter()
                    r = pool_client.get(f"http://127.0.0.1:{demo_port}/demo/orders?mode=slow")
                    assert r.status_code == 200
                    slow_latencies.append((time.perf_counter() - t0) * 1000.0)
            demo_trace["sample_app_slow_avg_ms"] = round(sum(slow_latencies) / len(slow_latencies), 2)

            # Switch back to local TachyonPulse runtime to capture full stack/async/cProfile diagnostics
            page.get_by_placeholder("Search PID, name, cmdline...").fill("")
            page.get_by_role("button", name="Local Runtime").click()
            page.locator("aside").get_by_text("IN-PROCESS", exact=True).click()
            page.get_by_role("button", name="all", exact=True).click()
            page.wait_for_timeout(1200)
            shot_2 = _shot(page, "demo_02_live_monitoring_healthy.png")

            # Stage 4-7: Start 'before-blocker' session, introduce event-loop blocker, inspect stack & snapshot
            before_sess = httpx.post(
                f"{backend.base_url}/api/v1/sessions",
                json={"name": "demo-before-blocker", "sample_interval_ms": 200},
                timeout=5.0,
            ).json()

            httpx.post(
                f"{backend.base_url}/api/v1/profiler/async/config",
                json={"probe_interval_ms": 50, "lag_threshold_ms": 25.0},
                timeout=5.0,
            )

            page.get_by_role("button", name="Async & Blockers").click()
            page.wait_for_timeout(300)
            page.get_by_role("button", name="Simulate Loop Blocker").click()
            page.wait_for_timeout(1600)
            shot_3 = _shot(page, "demo_03_blocker_detected_alerts.png")

            httpx.post(
                f"{backend.base_url}/api/v1/profiler/cprofile",
                json={"duration_sec": 0.6, "top_n": 25, "session_id": before_sess["id"]},
                timeout=10.0,
            )
            server_pid = httpx.get(f"{backend.base_url}/api/v1/capabilities", timeout=5.0).json()["pid"]
            watch_resp = httpx.post(
                f"{backend.base_url}/api/v1/incidents/targets",
                json={
                    "name": "orders-loop-watchdog",
                    "pid": server_pid,
                    "timeout_ms": 40,
                    "cooldown_sec": 1.0,
                    "check_event_loop": True,
                    "enabled": False,
                },
                timeout=5.0,
            ).json()
            httpx.post(
                f"{backend.base_url}/api/v1/profiler/async/simulate",
                json={"non_blocking_tasks": 1, "blocking_tasks": 1, "blocking_duration_ms": 260},
                timeout=5.0,
            )
            check_hang = httpx.post(
                f"{backend.base_url}/api/v1/incidents/targets/{watch_resp['id']}/check",
                timeout=5.0,
            ).json()
            httpx.post(f"{backend.base_url}/api/v1/sessions/{before_sess['id']}/stop", timeout=5.0)
            demo_trace["incident_check"] = check_hang

            # Inspect detected incident & stack trace in Incidents UI + export diagnostic report
            page.get_by_role("button", name="Incidents").first.click()
            page.wait_for_timeout(800)
            page.get_by_text("orders-loop-watchdog").last.click()
            page.wait_for_timeout(700)
            shot_4 = _shot(page, "demo_04_incident_stack_trace_inspection.png")

            if check_hang.get("snapshot_id"):
                diag_json = httpx.get(f"{backend.base_url}/api/v1/snapshots/{check_hang['snapshot_id']}/export?format=json", timeout=5.0)
                diag_html = httpx.get(f"{backend.base_url}/api/v1/snapshots/{check_hang['snapshot_id']}/export?format=html", timeout=5.0)
                (QA_ROOT / "evidence" / "api" / "demo_diagnostic_snapshot.json").write_bytes(diag_json.content)
                (QA_ROOT / "evidence" / "api" / "demo_diagnostic_snapshot.html").write_bytes(diag_html.content)

            # Stage 8-13: Deploy fast fix on sample app, capture new session, mark/verify recovery, compare & export
            fast_latencies: list[float] = []
            with httpx.Client(timeout=5.0) as pool_client:
                for _ in range(10):
                    t0 = time.perf_counter()
                    r = pool_client.get(f"http://127.0.0.1:{demo_port}/demo/orders?mode=fast")
                    assert r.status_code == 200
                    fast_latencies.append((time.perf_counter() - t0) * 1000.0)
            demo_trace["sample_app_fast_avg_ms"] = round(sum(fast_latencies) / len(fast_latencies), 2)

            after_sess = httpx.post(
                f"{backend.base_url}/api/v1/sessions",
                json={"name": "demo-after-fix", "sample_interval_ms": 200},
                timeout=5.0,
            ).json()
            httpx.post(
                f"{backend.base_url}/api/v1/profiler/cprofile",
                json={"duration_sec": 0.4, "top_n": 25, "session_id": after_sess["id"]},
                timeout=10.0,
            )
            httpx.post(f"{backend.base_url}/api/v1/sessions/{after_sess['id']}/stop", timeout=5.0)

            # Recover watchdog incident after blocker subsides / fix applied
            if check_hang.get("incident_id"):
                rec = httpx.post(
                    f"{backend.base_url}/api/v1/incidents/{check_hang['incident_id']}/status",
                    json={"status": "recovered", "note": "Optimized orders algorithm and unblocked event loop."},
                    timeout=5.0,
                ).json()
                demo_trace["recovered_incident_status"] = rec["status"]

            page.get_by_role("button", name="Refresh", exact=True).click()
            page.wait_for_timeout(600)
            shot_5 = _shot(page, "demo_05_recovered_after_fix.png")

            # Compare Before & After in Differential Profiling view
            page.get_by_role("button", name="Differential Profiling").click()
            page.get_by_role("heading", name="Differential Profiling & Regression Detection").wait_for(timeout=8000)
            page.get_by_role("button", name="Refresh", exact=True).click()
            page.wait_for_timeout(500)
            page.get_by_label("Baseline Session").select_option(before_sess["id"])
            page.get_by_label("Comparison Session").select_option(after_sess["id"])
            page.get_by_role("button", name="Compare", exact=True).click()
            page.get_by_role("link", name="HTML Report").first.wait_for(timeout=10000)
            shot_6 = _shot(page, "demo_06_before_after_comparison.png")

            with page.expect_download() as dl_info:
                page.get_by_role("link", name="HTML Report").first.click()
            demo_cmp_html = QA_ROOT / "evidence" / "api" / "demo_comparison_report.html"
            dl_info.value.save_as(str(demo_cmp_html))
            rep_page = context.new_page()
            rep_page.goto(demo_cmp_html.as_uri(), wait_until="load")
            shot_7 = _shot(rep_page, "demo_07_differential_report_browser.png")
            rep_page.close()
            browser.close()

        # Run quantified bottleneck vs fixed benchmark script directly
        quant_out = QA_ROOT / "evidence" / "api" / "section9_quantified_bottleneck.json"
        subprocess.run(
            [str(BACKEND_PYTHON), "benchmarks/demo_bottleneck_workflow.py", "--requests", "35", "--output", str(quant_out)],
            cwd=str(BACKEND_DIR),
            check=True,
        )
        quant = json.loads(quant_out.read_text(encoding="utf-8"))
        demo_trace["quantified_bottleneck"] = quant
        save_json_evidence("api/section9_demo_trace.json", demo_trace)

        store.add(
            test_id="DEMO-01",
            section="Section 9 - Final Product Demonstration",
            description="Complete customer demo: sample app connect -> event-loop blocker -> diagnostic snapshot/stack -> fix -> differential comparison -> reports -> recovery",
            preconditions="Sample FastAPI app + QA backend + QA frontend running",
            input_data="Execute 13-step demonstration across Playwright UI, APIs, Watchdog, Sessions, and Differential Profiling",
            expected_result="Blocker detected with stack snapshot & exported HTML/JSON; fix yields measurable speedup and recovered incident status",
            actual_result=f"sample slow={demo_trace['sample_app_slow_avg_ms']}ms -> fast={demo_trace['sample_app_fast_avg_ms']}ms; quantified speedup={quant['measured_gain']['throughput_speedup_x']}x ({quant['measured_gain']['avg_latency_reduction_pct']}% latency drop); recovered={demo_trace.get('recovered_incident_status')}",
            status="PASS" if quant["measured_gain"]["throughput_speedup_x"] > 2.0 and demo_trace.get("recovered_incident_status") == "recovered" else "FAIL",
            evidence_path="; ".join([shot_1, shot_2, shot_3, shot_4, shot_5, shot_6, shot_7]),
        )
    finally:
        frontend.stop()
        backend.stop()
        if sample_proc.poll() is None:
            sample_proc.terminate()
            sample_proc.wait(timeout=5)
        demo_log.close()

    out = store.save()
    print(f"Section 9 demo complete: {out}")


if __name__ == "__main__":
    main()
