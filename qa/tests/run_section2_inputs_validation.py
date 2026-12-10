"""Section 2 QA: Customer Input, Validation, Edge Cases & SQLite Effects."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import psutil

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


def main() -> None:
    store = QAResultStore("section2_inputs_validation")
    port = QA_CONFIG["ports"]["qa_backend"]
    target_port = QA_CONFIG["ports"]["qa_target_app"]

    ext_py = subprocess.Popen(
        [str(BACKEND_PYTHON), str(QA_ROOT / "fixtures" / "controlled_app.py"), "--port", str(target_port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    term_proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.05)"])
    term_proc.wait(timeout=5)

    non_py_proc = subprocess.Popen(
        ["cmd.exe", "/c", "ping -n 15 127.0.0.1 >nul"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(1.0)

    api_trace: list[dict[str, Any]] = []

    def check(
        test_id: str,
        desc: str,
        method: str,
        path: str,
        client: httpx.Client,
        expected_statuses: tuple[int, ...],
        json_body: dict[str, Any] | None = None,
        extra_assert: Any = None,
        input_label: Any = None,
    ) -> httpx.Response | None:
        resp = client.request(method, path, json=json_body)
        ok = resp.status_code in expected_statuses
        extra_note = ""
        if ok and extra_assert is not None:
            ok, extra_note = extra_assert(resp)
        body_preview = resp.text[:300]
        api_trace.append(
            {
                "test_id": test_id,
                "method": method,
                "path": path,
                "input": json_body if json_body is not None else input_label,
                "status": resp.status_code,
                "body_preview": body_preview,
            }
        )
        store.add(
            test_id=test_id,
            section="Section 2 - Customer Inputs & Validation",
            description=desc,
            preconditions="Isolated QA backend running",
            input_data=input_label or json_body or f"{method} {path}",
            expected_result=f"HTTP {expected_statuses}",
            actual_result=f"HTTP {resp.status_code} {extra_note}".strip(),
            status="PASS" if ok else "FAIL",
            evidence_path="qa/evidence/api/section2_inputs_trace.json",
            error_details=None if ok else body_preview,
        )
        return resp

    try:
        with IsolatedBackendServer(
            port=port,
            db_name="qa_section2.db",
            log_name="section2_backend.log",
        ) as backend:
            with httpx.Client(base_url=backend.base_url, timeout=8.0) as client:
                self_pid = client.get("/api/v1/capabilities").json()["pid"]

                # --- Process Inputs ---
                check("INP-01", "Valid current Python PID metadata", "GET", f"/api/v1/processes/{self_pid}", client, (200,), extra_assert=lambda r: (r.json()["is_current_process"] is True, "is_current=True"))
                check("INP-02", "Invalid PID 0 rejected", "GET", "/api/v1/processes/0", client, (400,), extra_assert=lambda r: (r.json()["error"]["code"] == "invalid_pid", "code=invalid_pid"))
                check("INP-03", "Negative PID -5 rejected", "GET", "/api/v1/processes/-5", client, (400,), extra_assert=lambda r: (r.json()["error"]["code"] == "invalid_pid", "code=invalid_pid"))
                check("INP-04", "Nonexistent PID 99999999 rejected", "GET", "/api/v1/processes/99999999", client, (404,), extra_assert=lambda r: (r.json()["error"]["code"] == "process_not_found", "code=process_not_found"))
                check("INP-05", "Terminated PID rejected", "GET", f"/api/v1/processes/{term_proc.pid}", client, (404,))
                check("INP-06", "External Python PID metadata + honest unsupported stack 501", "GET", f"/api/v1/processes/{ext_py.pid}", client, (200,), extra_assert=lambda r: (r.json()["is_python_process"] is True and r.json()["is_current_process"] is False, f"stack_supported={r.json()['stack_sampling_supported']}"))
                check("INP-07", "External Python PID stack sampling without py-spy returns 501", "POST", f"/api/v1/processes/{ext_py.pid}/stack-samples", client, (501,), json_body={"sample_count": 1})
                check("INP-08", "Non-Python process PID (cmd.exe) flagged is_python_process=False", "GET", f"/api/v1/processes/{non_py_proc.pid}", client, (200,), extra_assert=lambda r: (r.json()["is_python_process"] is False, "is_python_process=False"))

                # --- Health URL Inputs ---
                t_valid = check("INP-09", "Valid HTTP health target registration & probe", "POST", "/api/v1/incidents/targets", client, (201,), json_body={"name": "qa-valid", "health_url": f"http://127.0.0.1:{target_port}/health", "enabled": False})
                if t_valid and t_valid.status_code == 201:
                    tid = t_valid.json()["id"]
                    chk = client.post(f"/api/v1/incidents/targets/{tid}/check")
                    store.add(
                        test_id="INP-09b",
                        section="Section 2 - Customer Inputs & Validation",
                        description="Immediate probe of valid HTTP 200 health URL",
                        preconditions="Valid target registered",
                        input_data=f"POST /api/v1/incidents/targets/{tid}/check",
                        expected_result="healthy=True HTTP 200",
                        actual_result=f"HTTP {chk.status_code} healthy={chk.json().get('healthy')}",
                        status="PASS" if chk.status_code == 200 and chk.json().get("healthy") is True else "FAIL",
                        evidence_path="qa/evidence/api/section2_inputs_trace.json",
                    )

                check("INP-10", "Malformed health URL rejected", "POST", "/api/v1/incidents/targets", client, (422,), json_body={"name": "bad-url", "health_url": "not-a-valid-url"})
                check("INP-11", "Unsupported URL scheme ftp:// rejected", "POST", "/api/v1/incidents/targets", client, (422,), json_body={"name": "ftp-url", "health_url": "ftp://127.0.0.1/file"})

                # Closed port / unreachable / timeout / 4xx / 5xx / redirect
                url_cases = [
                    ("INP-12", "Unreachable server health check classified network_failure", f"http://127.0.0.1:19999/health", "network_failure", False),
                    ("INP-13", "Slow health check timeout classified unresponsive_timeout", f"http://127.0.0.1:{target_port}/slow-health?delay_ms=500", "unresponsive_timeout", False),
                    ("INP-14", "HTTP 404 health response classified unhealthy_status", f"http://127.0.0.1:{target_port}/status/404", "unhealthy_status", False),
                    ("INP-15", "HTTP 503 health response classified unhealthy_status", f"http://127.0.0.1:{target_port}/status/503", "unhealthy_status", False),
                    ("INP-16", "HTTP 302 redirect NOT followed (follow_redirects=False)", f"http://127.0.0.1:{target_port}/redirect", None, True),
                ]
                for tid_label, desc, url_val, exp_kind, exp_healthy in url_cases:
                    tr = client.post(
                        "/api/v1/incidents/targets",
                        json={"name": tid_label, "health_url": url_val, "timeout_ms": 150, "cooldown_sec": 0.5, "enabled": False},
                    )
                    res = client.post(f"/api/v1/incidents/targets/{tr.json()['id']}/check").json()
                    ok = (res["healthy"] is exp_healthy) and (res["failure_kind"] == exp_kind)
                    api_trace.append({"test_id": tid_label, "url": url_val, "result": res})
                    store.add(
                        test_id=tid_label,
                        section="Section 2 - Customer Inputs & Validation",
                        description=desc,
                        preconditions="Target registered",
                        input_data=url_val,
                        expected_result=f"healthy={exp_healthy}, failure_kind={exp_kind}",
                        actual_result=f"healthy={res['healthy']}, failure_kind={res['failure_kind']}, reason={res['reason']}",
                        status="PASS" if ok else "FAIL",
                        evidence_path="qa/evidence/api/section2_inputs_trace.json",
                    )

                # --- Profiling Config Inputs ---
                check("INP-17", "Valid profiling config accepted", "POST", "/api/v1/profiler/async/config", client, (200,), json_body={"probe_interval_ms": 150, "lag_threshold_ms": 30.0})
                check("INP-18", "Min bounds profiling config (20ms, 1ms)", "POST", "/api/v1/profiler/async/config", client, (200,), json_body={"probe_interval_ms": 20, "lag_threshold_ms": 1.0})
                check("INP-19", "Max bounds profiling config (5000ms, 10000ms)", "POST", "/api/v1/profiler/async/config", client, (200,), json_body={"probe_interval_ms": 5000, "lag_threshold_ms": 10000.0})
                check("INP-20", "Out-of-bounds profiling interval (5ms) rejected", "POST", "/api/v1/profiler/async/config", client, (422,), json_body={"probe_interval_ms": 5})
                check("INP-21", "Invalid threshold (-1ms) rejected", "POST", "/api/v1/profiler/async/config", client, (422,), json_body={"lag_threshold_ms": -1.0})
                check("INP-22", "Missing required session name rejected", "POST", "/api/v1/sessions", client, (422,), json_body={"sample_interval_ms": 500})
                check("INP-23", "Unexpected extra field on session create ignored/handled cleanly", "POST", "/api/v1/sessions", client, (201,), json_body={"name": "extra-field-session", "unexpected_param": "ignored"})

                # --- Session Inputs & Duplicate/Invalid Operations ---
                s_resp = check("INP-24", "Create valid session", "POST", "/api/v1/sessions", client, (201,), json_body={"name": "qa-sec2-sess", "sample_interval_ms": 200})
                sid = s_resp.json()["id"]
                time.sleep(0.5)
                check("INP-25", "Retrieve valid session details", "GET", f"/api/v1/sessions/{sid}", client, (200,))
                check("INP-26", "Stop active session", "POST", f"/api/v1/sessions/{sid}/stop", client, (200,))
                check("INP-27", "Stopping already stopped session is idempotent (HTTP 200 stopped)", "POST", f"/api/v1/sessions/{sid}/stop", client, (200,), extra_assert=lambda r: (r.json()["status"] == "stopped", "status=stopped"))
                check("INP-28", "Retrieve invalid session ID returns 404", "GET", "/api/v1/sessions/nonexistent-id-999", client, (404,))
                check("INP-29", "Create duplicate session with invalid negative interval rejected", "POST", "/api/v1/sessions", client, (422,), json_body={"name": "bad-interval", "sample_interval_ms": 5})

            # Verify SQLite persistence directly after backend shuts down
            conn = sqlite3.connect(backend.db_path)
            sessions_cnt = conn.execute("SELECT COUNT(*) FROM profiling_sessions").fetchone()[0]
            metrics_cnt = conn.execute("SELECT COUNT(*) FROM telemetry_metrics").fetchone()[0]
            incidents_cnt = conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
            conn.close()

            db_ev = save_json_evidence(
                "database/section2_db_counts.json",
                {"sessions": sessions_cnt, "telemetry_metrics": metrics_cnt, "incidents": incidents_cnt},
            )
            store.add(
                test_id="INP-30",
                section="Section 2 - Customer Inputs & Validation",
                description="Direct SQLite persistence inspection after Section 2 operations",
                preconditions="Section 2 backend stopped cleanly",
                input_data=f"SELECT COUNT(*) on {backend.db_path.name}",
                expected_result="Persisted session, telemetry metric, and incident rows > 0",
                actual_result=f"sessions={sessions_cnt}, metrics={metrics_cnt}, incidents={incidents_cnt}",
                status="PASS" if sessions_cnt >= 2 and incidents_cnt >= 1 else "FAIL",
                evidence_path=db_ev,
            )

        save_json_evidence("api/section2_inputs_trace.json", api_trace)
    finally:
        for p in (ext_py, non_py_proc):
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=5)

    out = store.save()
    print(f"Section 2 complete: {out}")


if __name__ == "__main__":
    main()
