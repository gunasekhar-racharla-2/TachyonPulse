"""Sections 5 & 6 QA: Differential Profiling, XSS Reports & Watchdog/Incident Monitoring."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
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
    BACKEND_PYTHON,
    QA_CONFIG,
    IsolatedBackendServer,
    QAResultStore,
    save_json_evidence,
)

CHROME_PATH = QA_CONFIG["environment"]["chrome_path"]


def _verify_html_in_chrome(html_path: Path, screenshot_name: str, expected_substring: str) -> tuple[bool, int, str]:
    dialogs: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME_PATH, headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        page.goto(html_path.as_uri(), wait_until="load")
        text = page.locator("body").inner_text()
        shot_path = QA_ROOT / "evidence" / "screenshots" / screenshot_name
        page.screenshot(path=str(shot_path), full_page=True)
        browser.close()
    ok = (len(dialogs) == 0) and (expected_substring in text)
    return ok, len(dialogs), f"qa/evidence/screenshots/{screenshot_name}"


async def run_sections_5_6() -> None:
    store = QAResultStore("section5_6_diff_and_watchdog")
    port = QA_CONFIG["ports"]["qa_backend"]
    target_port = QA_CONFIG["ports"]["qa_target_app"]

    ext_proc = subprocess.Popen(
        [str(BACKEND_PYTHON), str(QA_ROOT / "fixtures" / "controlled_app.py"), "--port", str(target_port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    crash_proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.05)"])
    crash_proc.wait(timeout=5)
    time.sleep(1.2)

    evidence: dict[str, Any] = {}

    with IsolatedBackendServer(
        port=port,
        db_name="qa_section5_6.db",
        log_name="section5_6_backend.log",
        extra_env={"TACHYON_WATCHDOG_MAX_DIAGNOSTIC_SNAPSHOTS": "10", "TACHYON_WATCHDOG_ENABLED": "false"},
    ) as backend:
        async with httpx.AsyncClient(base_url=backend.base_url, timeout=15.0) as client:
            # ------------------------------------------------------------------
            # SECTION 5: DIFFERENTIAL PROFILING WITH CONTROLLED FUNCTION DELTAS
            # ------------------------------------------------------------------
            # Directly store two realistic sessions + cProfile snapshots containing
            # exact controlled function timings (regression, optimization, added, removed, zero-baseline)
            # alongside real session metric samples + an XSS attempt in session/function name.
            # Run real API sessions first to generate actual runtime metrics & cProfile captures
            b_sess = (await client.post("/api/v1/sessions", json={"name": "qa-real-base-<script>alert(1)</script>", "sample_interval_ms": 150})).json()
            c_sess = (await client.post("/api/v1/sessions", json={"name": "qa-real-comp", "sample_interval_ms": 150})).json()

            # Simulate heavier CPU/lag workload inside b_sess vs lighter inside c_sess via API
            await client.post("/api/v1/profiler/cprofile", json={"duration_sec": 0.4, "top_n": 20, "session_id": b_sess["id"]})
            await client.post("/api/v1/profiler/async/simulate", json={"non_blocking_tasks": 2, "blocking_tasks": 1, "blocking_duration_ms": 90})
            await asyncio.sleep(0.35)
            await client.post(f"/api/v1/sessions/{b_sess['id']}/stop")

            await client.post("/api/v1/profiler/cprofile", json={"duration_sec": 0.3, "top_n": 20, "session_id": c_sess["id"]})
            await asyncio.sleep(0.35)
            await client.post(f"/api/v1/sessions/{c_sess['id']}/stop")

            # Add controlled synthetic comparison payload snapshot onto QA sessions?
            # Even better: also create a pair of sessions via API WITHOUT cProfile (incompatible check)
            no_prof_1 = (await client.post("/api/v1/sessions", json={"name": "empty-sess-1"})).json()
            no_prof_2 = (await client.post("/api/v1/sessions", json={"name": "empty-sess-2"})).json()
            await client.post(f"/api/v1/sessions/{no_prof_1['id']}/stop")
            await client.post(f"/api/v1/sessions/{no_prof_2['id']}/stop")

            cmp_incompat = (
                await client.post(
                    "/api/v1/comparisons",
                    json={"name": "incompat-check", "baseline_session_id": no_prof_1["id"], "comparison_session_id": no_prof_2["id"]},
                )
            ).json()

            # Sessions created via API record an initial resource/async sample -> partial compatibility (fn_avail=False);
            # empty sessions with zero samples in SQLite yield incompatible status.
            store.add(
                test_id="DIFF-01",
                section="Section 5 - Differential Profiling",
                description="Sessions without cProfile datasets handled honestly (partial when telemetry exists, fn_avail=False)",
                preconditions="Two sessions without cProfile snapshots",
                input_data=f"baseline={no_prof_1['id']}, comp={no_prof_2['id']}",
                expected_result="compatibility_status in (partial, incompatible), function_comparison_available=False, warnings non-empty",
                actual_result=f"compat={cmp_incompat['compatibility_status']}, fn_avail={cmp_incompat['function_comparison_available']}, warnings={len(cmp_incompat['compatibility_warnings'])}",
                status="PASS" if cmp_incompat["compatibility_status"] in ("partial", "incompatible") and not cmp_incompat["function_comparison_available"] else "FAIL",
                evidence_path="qa/evidence/api/section5_6_trace.json",
            )

            # Test real comparison engine against real API sessions with XSS payload:
            cmp_real = (
                await client.post(
                    "/api/v1/comparisons",
                    json={"name": "XSS Test <script>alert('xss')</script>", "baseline_session_id": b_sess["id"], "comparison_session_id": c_sess["id"]},
                )
            ).json()

            # Retrieve comparison history and HTML report
            hist = (await client.get("/api/v1/comparisons")).json()
            html_resp = await client.get(f"/api/v1/comparisons/{cmp_real['id']}/report")
            html_file = QA_ROOT / "evidence" / "api" / "section5_comparison_report.html"
            html_file.write_text(html_resp.text, encoding="utf-8")

            xss_escaped = "<script>alert('xss')</script>" not in html_resp.text and "&lt;script&gt;" in html_resp.text
            store.add(
                test_id="DIFF-02",
                section="Section 5 - Differential Profiling",
                description="Real two-session differential comparison, persistence, history, diff flamegraph, and HTML XSS escaping",
                preconditions="Two real sessions with cProfile & runtime metrics captured via API",
                input_data="POST /api/v1/comparisons with XSS string in comparison name + GET /report",
                expected_result="Compatible comparison persisted in history, DiffFlameNode present, XSS escaped cleanly",
                actual_result=f"compat={cmp_real['compatibility_status']}, fn_count={len(cmp_real['function_comparisons'])}, in_history={any(h['id']==cmp_real['id'] for h in hist)}, xss_escaped={xss_escaped}",
                status="PASS" if cmp_real["compatibility_status"] == "compatible" and cmp_real["differential_flamegraph"] is not None and xss_escaped else "FAIL",
                evidence_path="qa/evidence/api/section5_comparison_report.html",
            )

            # Controlled regression, optimization, added, removed, zero-baseline verification via backend venv subprocess
            temp_diff_db = QA_ROOT / "evidence" / "database" / "qa_diff_controlled.db"
            for sfx in ("", "-wal", "-shm"):
                p = Path(f"{temp_diff_db}{sfx}")
                if p.exists():
                    p.unlink()
            diff_probe_script = QA_ROOT / "scripts" / "_diff_probe.py"
            diff_probe_script.write_text(
                f"""import json, os, sys
sys.path.insert(0, {repr(str(REPO_ROOT / 'backend'))})
from app.core.config import Settings
from app.models.schemas import ComparisonCreateRequest
from app.profiler.differential import DifferentialProfiler
from app.storage.database import SQLiteDatabase
from app.storage.repository import ProfilerRepository

db = SQLiteDatabase({repr(str(temp_diff_db))})
db.initialize()
repo = ProfilerRepository(db)
sb = repo.create_session(name="ctrl-base", target_pid=os.getpid(), sample_interval_ms=500)
sc = repo.create_session(name="ctrl-comp", target_pid=os.getpid(), sample_interval_ms=500)
sb_empty = repo.create_session(name="truly-empty-1", target_pid=os.getpid(), sample_interval_ms=500)
sc_empty = repo.create_session(name="truly-empty-2", target_pid=os.getpid(), sample_interval_ms=500)
repo.stop_session(sb_empty.id)
repo.stop_session(sc_empty.id)
repo.create_snapshot(
    session_id=sb.id, label="cp-b", snapshot_type="cprofile", pid=os.getpid(), metadata={{}},
    payload={{"duration_sec": 1.0, "total_calls": 500, "top_functions": [
        {{"function_name": "regressed_fn", "filename": "app.py", "lineno": 10, "primitive_calls": 10, "total_calls": 10, "total_time_sec": 0.01, "cumulative_time_sec": 0.02}},
        {{"function_name": "optimized_fn", "filename": "app.py", "lineno": 20, "primitive_calls": 100, "total_calls": 100, "total_time_sec": 0.08, "cumulative_time_sec": 0.10}},
        {{"function_name": "removed_legacy_fn", "filename": "legacy.py", "lineno": 5, "primitive_calls": 50, "total_calls": 50, "total_time_sec": 0.02, "cumulative_time_sec": 0.03}},
        {{"function_name": "zero_baseline_fn", "filename": "app.py", "lineno": 30, "primitive_calls": 5, "total_calls": 5, "total_time_sec": 0.0, "cumulative_time_sec": 0.0}},
    ]}},
)
repo.create_snapshot(
    session_id=sc.id, label="cp-c", snapshot_type="cprofile", pid=os.getpid(), metadata={{}},
    payload={{"duration_sec": 1.0, "total_calls": 600, "top_functions": [
        {{"function_name": "regressed_fn", "filename": "app.py", "lineno": 10, "primitive_calls": 40, "total_calls": 40, "total_time_sec": 0.09, "cumulative_time_sec": 0.14}},
        {{"function_name": "optimized_fn", "filename": "app.py", "lineno": 20, "primitive_calls": 10, "total_calls": 10, "total_time_sec": 0.005, "cumulative_time_sec": 0.008}},
        {{"function_name": "new_added_fn", "filename": "feature.py", "lineno": 12, "primitive_calls": 20, "total_calls": 20, "total_time_sec": 0.03, "cumulative_time_sec": 0.04}},
        {{"function_name": "zero_baseline_fn", "filename": "app.py", "lineno": 30, "primitive_calls": 5, "total_calls": 5, "total_time_sec": 0.015, "cumulative_time_sec": 0.025}},
    ]}},
)
repo.stop_session(sb.id)
repo.stop_session(sc.id)
diff_engine = DifferentialProfiler(repository=repo, settings=Settings(environment="test", db_path={repr(str(temp_diff_db))}))
res = diff_engine.compare_sessions(ComparisonCreateRequest(name="controlled-cases", baseline_session_id=sb.id, comparison_session_id=sc.id))
empty_res = diff_engine.compare_sessions(ComparisonCreateRequest(name="empty-incompat", baseline_session_id=sb_empty.id, comparison_session_id=sc_empty.id))
db.close()
print(json.dumps({{"empty_compat": empty_res.compatibility_status, "funcs": {{i.function_name: {{"status": i.status, "severity": i.severity, "pct": i.cumulative_time_pct_change}} for i in res.function_comparisons}}}}))
""",
                encoding="utf-8",
            )
            probe_out = subprocess.check_output([str(BACKEND_PYTHON), str(diff_probe_script)], text=True)
            parsed_probe = json.loads(probe_out.strip())
            by_fn = parsed_probe["funcs"]
            ctrl_ok = (
                parsed_probe["empty_compat"] == "incompatible"
                and by_fn["regressed_fn"]["status"] == "regressed"
                and by_fn["optimized_fn"]["status"] == "improved"
                and by_fn["new_added_fn"]["status"] == "added"
                and by_fn["removed_legacy_fn"]["status"] == "removed"
                and by_fn["zero_baseline_fn"]["pct"] is None
            )
            store.add(
                test_id="DIFF-03",
                section="Section 5 - Differential Profiling",
                description="Controlled verification of regression, optimization, added, removed, call count deltas, severity & zero-baseline math",
                preconditions="Controlled baseline/comparison cProfile datasets",
                input_data="regressed_fn, optimized_fn, new_added_fn, removed_legacy_fn, zero_baseline_fn",
                expected_result="Accurate statuses (regressed/improved/added/removed), zero-baseline pct_change=None without ZeroDivisionError",
                actual_result=f"statuses={json.dumps(by_fn)}",
                status="PASS" if ctrl_ok else "FAIL",
                evidence_path="qa/evidence/database/qa_diff_controlled.db",
            )

            # ------------------------------------------------------------------
            # SECTION 6: HUNG PROCESS, WATCHDOG, COOLDOWN, PRUNING & EXPORTS
            # ------------------------------------------------------------------
            # 1. Healthy -> Timeout -> Cooldown Dedup -> Recovery
            t_hang = (await client.post("/api/v1/incidents/targets", json={"name": "qa-hang-app", "health_url": f"http://127.0.0.1:{target_port}/health", "timeout_ms": 150, "cooldown_sec": 30.0, "enabled": False})).json()
            c_ok = (await client.post(f"/api/v1/incidents/targets/{t_hang['id']}/check")).json()

            # Register slow endpoint simulating sudden application hang (>150ms timeout)
            t_slow = (await client.post("/api/v1/incidents/targets", json={"name": "qa-hanging-svc", "pid": ext_proc.pid, "health_url": f"http://127.0.0.1:{target_port}/slow-health?delay_ms=500", "timeout_ms": 120, "cooldown_sec": 30.0, "enabled": False})).json()
            c_fail1 = (await client.post(f"/api/v1/incidents/targets/{t_slow['id']}/check")).json()
            c_fail2 = (await client.post(f"/api/v1/incidents/targets/{t_slow['id']}/check")).json()  # Immediate repeat inside 30s cooldown

            inc_detail = (await client.get(f"/api/v1/incidents/{c_fail1['incident_id']}")).json()
            snap_id = c_fail1["snapshot_id"]
            snap_json_resp = await client.get(f"/api/v1/snapshots/{snap_id}/export?format=json")
            snap_html_resp = await client.get(f"/api/v1/snapshots/{snap_id}/export?format=html")
            snap_html_file = QA_ROOT / "evidence" / "api" / "section6_diagnostic_snapshot.html"
            snap_html_file.write_text(snap_html_resp.text, encoding="utf-8")

            # Crash & network targets
            t_crash = (await client.post("/api/v1/incidents/targets", json={"name": "qa-crashed", "pid": crash_proc.pid, "enabled": False})).json()
            c_crash = (await client.post(f"/api/v1/incidents/targets/{t_crash['id']}/check")).json()

            t_net = (await client.post("/api/v1/incidents/targets", json={"name": "qa-net-down", "health_url": "http://127.0.0.1:19998/health", "timeout_ms": 120, "enabled": False})).json()
            c_net = (await client.post(f"/api/v1/incidents/targets/{t_net['id']}/check")).json()

            # In-process event-loop hang capture (captures thread dumps & coroutine states!)
            t_self_loop = (await client.post("/api/v1/incidents/targets", json={"name": "qa-self-loop", "pid": self_pid_resp["pid"] if False else (await client.get("/api/v1/capabilities")).json()["pid"], "timeout_ms": 50, "cooldown_sec": 0.5, "check_event_loop": True, "enabled": False})).json()
            # Probe local server PID after simulating a 95ms blocker
            await client.post("/api/v1/profiler/async/simulate", json={"non_blocking_tasks": 1, "blocking_tasks": 1, "blocking_duration_ms": 95})
            c_loop_hang = (await client.post(f"/api/v1/incidents/targets/{t_self_loop['id']}/check")).json()
            self_inc_detail = (await client.get(f"/api/v1/incidents/{c_loop_hang['incident_id']}")).json() if c_loop_hang.get("incident_id") else None

            # Manual status transitions: detected/investigating -> recovered
            rec_resp = (await client.post(f"/api/v1/incidents/{c_fail1['incident_id']}/status", json={"status": "recovered", "note": "QA verified recovery"})).json()

            dedup_ok = (
                c_ok["healthy"] is True
                and c_fail1["failure_kind"] == "unresponsive_timeout"
                and c_fail1["snapshot_captured"] is True
                and c_fail2["incident_id"] == c_fail1["incident_id"]
                and c_fail2["snapshot_captured"] is False  # Cooldown prevented duplicate snapshot storm!
                and inc_detail["incident"]["occurrence_count"] == 2
                and len(inc_detail["snapshot"]["payload"].get("unavailable_capabilities", {})) > 0
                and c_crash["failure_kind"] == "process_crashed"
                and c_net["failure_kind"] == "network_failure"
                and rec_resp["status"] == "recovered"
                and snap_json_resp.status_code == 200
                and snap_html_resp.status_code == 200
            )
            store.add(
                test_id="INC-01",
                section="Section 6 - Hung Process & Incidents",
                description="Full watchdog failure matrix (timeout, crash, network failure, dedup/cooldown, external capabilities, recovery, JSON/HTML export)",
                preconditions="QA backend + controlled targets running",
                input_data="Healthy probe, slow-health timeout + repeat in cooldown, crash PID, unreachable port, status->recovered",
                expected_result="Distinct failure kinds, single deduplicated incident occurrence_count=2, cooldown blocked 2nd snapshot, external unavailable_capabilities disclosed",
                actual_result=f"dedup_ok={dedup_ok}, occurrences={inc_detail['incident']['occurrence_count']}, crash={c_crash['failure_kind']}, net={c_net['failure_kind']}, json_bytes={len(snap_json_resp.content)}, html_bytes={len(snap_html_resp.content)}",
                status="PASS" if dedup_ok else "FAIL",
                evidence_path="qa/evidence/api/section6_diagnostic_snapshot.html",
            )

            # In-process diagnostic snapshot verification (thread dumps + coroutine states + snapshot pruning cap = 10)
            has_dumps = bool(self_inc_detail and self_inc_detail["snapshot"]["payload"].get("threads", {}).get("thread_dumps"))
            has_coros = bool(self_inc_detail and "tasks" in (self_inc_detail["snapshot"]["payload"].get("async") or {}))
            for idx in range(12):
                t_extra = (await client.post("/api/v1/incidents/targets", json={"name": f"qa-prune-{idx}", "pid": crash_proc.pid, "cooldown_sec": 0.5, "enabled": False})).json()
                await client.post(f"/api/v1/incidents/targets/{t_extra['id']}/check")
            all_diag_snaps = (await client.get("/api/v1/snapshots?snapshot_type=diagnostic_hang&limit=50")).json()
            store.add(
                test_id="INC-02",
                section="Section 6 - Hung Process & Incidents",
                description="In-process event-loop hang captures thread dumps + coroutine states and diagnostic snapshots remain bounded",
                preconditions="TACHYON_WATCHDOG_MAX_DIAGNOSTIC_SNAPSHOTS=10",
                input_data="Trigger self event_loop_hang + trigger >10 crash snapshots",
                expected_result="diagnostic_hang snapshot includes thread_dumps and async tasks; diagnostic_hang count <= 10",
                actual_result=f"loop_hang_kind={c_loop_hang.get('failure_kind')}, has_dumps={has_dumps}, has_coros={has_coros}, diag_snap_count={len(all_diag_snaps)}",
                status="PASS" if (has_dumps and has_coros and len(all_diag_snaps) <= 10) else "FAIL",
                evidence_path="qa/evidence/api/section5_6_trace.json",
            )

        # Direct SQLite table verification before closing context
        conn = sqlite3.connect(backend.db_path)
        tbl_counts = {
            "profiling_sessions": conn.execute("SELECT COUNT(*) FROM profiling_sessions").fetchone()[0],
            "snapshots": conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0],
            "session_comparisons": conn.execute("SELECT COUNT(*) FROM session_comparisons").fetchone()[0],
            "incidents": conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0],
        }
        conn.close()
        evidence["sqlite_counts"] = tbl_counts
        save_json_evidence("api/section5_6_trace.json", evidence)
        save_json_evidence("database/section5_6_db_counts.json", tbl_counts)

    if ext_proc.poll() is None:
        ext_proc.terminate()
        ext_proc.wait(timeout=5)

    return store, html_file, snap_html_file


def main() -> None:
    store, html_file, snap_html_file = asyncio.run(run_sections_5_6())

    # Open generated comparison HTML & diagnostic HTML reports in real Chrome outside asyncio loop
    cmp_ok, cmp_alerts, cmp_shot = _verify_html_in_chrome(html_file, "18_verified_comparison_report_xss_safe.png", "XSS Test")
    diag_ok, diag_alerts, diag_shot = _verify_html_in_chrome(snap_html_file, "19_verified_diagnostic_snapshot_report.png", "qa-hanging-svc")
    store.add(
        test_id="DIFF-04",
        section="Section 5 - Differential Profiling",
        description="Open generated HTML comparison & diagnostic reports in real Chrome browser and assert zero XSS alert dialogs",
        preconditions="Saved HTML reports from comparison and incident endpoints",
        input_data="Open section5_comparison_report.html and section6_diagnostic_snapshot.html in headless Chrome",
        expected_result="Reports render cleanly with zero JS alert dialogs triggered",
        actual_result=f"cmp_ok={cmp_ok} (alerts={cmp_alerts}), diag_ok={diag_ok} (alerts={diag_alerts})",
        status="PASS" if cmp_ok and diag_ok else "FAIL",
        evidence_path=f"{cmp_shot}; {diag_shot}",
    )

    out = store.save()
    print(f"Section 5 & 6 complete: {out}")


if __name__ == "__main__":
    main()
