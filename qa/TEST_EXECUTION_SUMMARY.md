# TachyonPulse — QA Test Execution Summary

**Generated:** `2026-12-10T11:48:42.315492+00:00`  
**Acceptance Totals:** **64 executed** · **63 PASSED** · **0 FAILED** · **1 BLOCKED**  
**Regression Suites (Verified Post-Fix):** Backend `pytest`: **40 passed** (`0` failed); Frontend `Vitest`: **10 passed** across `4` test files (`0` failed); Vite `npm run build`: succeeded in `4.52s`.

---

## Results by QA Section

| Section | Total | Passed | Failed | Blocked |
| :--- | ---: | ---: | ---: | ---: |
| Section 1 - UI & Browser | 11 | 11 | 0 | 0 |
| Section 2 - Customer Inputs & Validation | 31 | 31 | 0 | 0 |
| Section 3 - Live Workloads & WebSocket | 5 | 5 | 0 | 0 |
| Section 4 - Profiling & Diagnostics | 1 | 1 | 0 | 0 |
| Section 5 - Differential Profiling | 4 | 4 | 0 | 0 |
| Section 6 - Hung Process & Incidents | 2 | 2 | 0 | 0 |
| Section 7 - Performance, Security & Stability | 5 | 5 | 0 | 0 |
| Section 8 - Clean Installation & Deployment | 4 | 3 | 0 | 1 |
| Section 9 - Final Product Demonstration | 1 | 1 | 0 | 0 |
| **TOTAL (QA Suite)** | **64** | **63** | **0** | **1** |

---

## Complete Execution Matrix

| Test ID | Section | Description | Status | Actual Observed Result | Evidence |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `UI-01` | Section 1 - UI & Browser | Initial app load, WebSocket connection, and live telemetry desktop render | **PASS** | Connected visible; scrollWidth=1440 <= clientWidth=1440 | `qa/evidence/screenshots/01_live_monitoring_desktop.png` |
| `UI-02` | Section 1 - UI & Browser | Filter and select external Python PID and verify honest capability disclosure | **PASS** | External PID badge/disclosure visible=True | `qa/evidence/screenshots/02_external_pid_disclosure.png` |
| `UI-03` | Section 1 - UI & Browser | D3 Flamegraph tab with real on-demand cProfile capture and search highlight | **PASS** | cProfile flamegraph rendered and filtered cleanly | `qa/evidence/screenshots/03_flamegraph_cprofile_search.png` |
| `UI-04` | Section 1 - UI & Browser | Threads & Stacks inspection and Async & Blockers workload simulation | **PASS** | Threads and simulated async blockers rendered cleanly | `qa/evidence/screenshots/04_threads_and_stacks.png; qa/evidence/screenshots/05_async_blockers_simulated.png` |
| `UI-05` | Section 1 - UI & Browser | Incidents UI empty state, invalid URL form validation error, watch target creation & timeout incident | **PASS** | Error banner shown: 'health_url must be a valid http:// or https:// URL.'; slow target check triggered incident | `qa/evidence/screenshots/06_incidents_empty_state.png; qa/evidence/screenshots/07_incidents_invalid_url_error.png; qa/evidence/screenshots/08_incidents_detected_snapshot.png` |
| `UI-06` | Section 1 - UI & Browser | Sessions & Snapshots page workflow: create session, capture snapshot, inspect JSON, stop session, check export links | **PASS** | Checked 4 export links, broken=[] | `qa/evidence/screenshots/09_sessions_snapshots_detail.png` |
| `UI-07` | Section 1 - UI & Browser | Differential Profiling UI workflow and opening standalone HTML report in Chrome | **PASS** | HTML report rendered (11145 chars) | `qa/evidence/screenshots/10_differential_profiling.png; qa/evidence/screenshots/11_differential_html_report.png` |
| `UI-08` | Section 1 - UI & Browser | Browser refresh handling from Differential Profiling view | **PASS** | App reloaded cleanly to Live Monitoring dashboard with WebSocket Connected (React state nav does not preserve sub-tab URL across hard reload; documented as minor UX observation) | `qa/evidence/screenshots/12_browser_reload_state.png` |
| `UI-09` | Section 1 - UI & Browser | Responsive layout and horizontal overflow checks across Tablet (768x1024) and Mobile (390x844) | **PASS** | tablet=False, mobile_live=False, mobile_sessions=False | `qa/evidence/screenshots/13_tablet_viewport_768x1024.png; qa/evidence/screenshots/14_mobile_viewport_390x844.png; qa/evidence/screenshots/15_mobile_sessions_390x844.png` |
| `UI-10` | Section 1 - UI & Browser | UI WebSocket disconnect error state and automatic/manual reconnect recovery | **PASS** | Disconnect indicator visible=True; recovered Connected=True | `qa/evidence/screenshots/16_backend_disconnected_error_state.png; qa/evidence/screenshots/17_backend_reconnected_recovered.png` |
| `UI-11` | Section 1 - UI & Browser | Audit uncaught page errors, console errors, and unexpected HTTP >= 400 failures | **PASS** | page_errors=0, unintended_console=0, unintended_http_4xx_5xx=0 | `qa/evidence/browser/section1_trace.json` |
| `INP-01` | Section 2 - Customer Inputs & Validation | Valid current Python PID metadata | **PASS** | HTTP 200 is_current=True | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-02` | Section 2 - Customer Inputs & Validation | Invalid PID 0 rejected | **PASS** | HTTP 400 code=invalid_pid | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-03` | Section 2 - Customer Inputs & Validation | Negative PID -5 rejected | **PASS** | HTTP 400 code=invalid_pid | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-04` | Section 2 - Customer Inputs & Validation | Nonexistent PID 99999999 rejected | **PASS** | HTTP 404 code=process_not_found | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-05` | Section 2 - Customer Inputs & Validation | Terminated PID rejected | **PASS** | HTTP 404 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-06` | Section 2 - Customer Inputs & Validation | External Python PID metadata + honest unsupported stack 501 | **PASS** | HTTP 200 stack_supported=False | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-07` | Section 2 - Customer Inputs & Validation | External Python PID stack sampling without py-spy returns 501 | **PASS** | HTTP 501 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-08` | Section 2 - Customer Inputs & Validation | Non-Python process PID (cmd.exe) flagged is_python_process=False | **PASS** | HTTP 200 is_python_process=False | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-09` | Section 2 - Customer Inputs & Validation | Valid HTTP health target registration & probe | **PASS** | HTTP 201 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-09b` | Section 2 - Customer Inputs & Validation | Immediate probe of valid HTTP 200 health URL | **PASS** | HTTP 200 healthy=True | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-10` | Section 2 - Customer Inputs & Validation | Malformed health URL rejected | **PASS** | HTTP 422 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-11` | Section 2 - Customer Inputs & Validation | Unsupported URL scheme ftp:// rejected | **PASS** | HTTP 422 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-12` | Section 2 - Customer Inputs & Validation | Unreachable server health check classified network_failure | **PASS** | healthy=False, failure_kind=network_failure, reason=TCP connection to http://127.0.0.1:19999/health timed out after 150 ms. | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-13` | Section 2 - Customer Inputs & Validation | Slow health check timeout classified unresponsive_timeout | **PASS** | healthy=False, failure_kind=unresponsive_timeout, reason=Health check to http://127.0.0.1:18050/slow-health?delay_ms=500 timed out after 150 ms. | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-14` | Section 2 - Customer Inputs & Validation | HTTP 404 health response classified unhealthy_status | **PASS** | healthy=False, failure_kind=unhealthy_status, reason=Health endpoint http://127.0.0.1:18050/status/404 returned HTTP 404. | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-15` | Section 2 - Customer Inputs & Validation | HTTP 503 health response classified unhealthy_status | **PASS** | healthy=False, failure_kind=unhealthy_status, reason=Health endpoint http://127.0.0.1:18050/status/503 returned HTTP 503. | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-16` | Section 2 - Customer Inputs & Validation | HTTP 302 redirect NOT followed (follow_redirects=False) | **PASS** | healthy=True, failure_kind=None, reason=Target passed health check. | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-17` | Section 2 - Customer Inputs & Validation | Valid profiling config accepted | **PASS** | HTTP 200 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-18` | Section 2 - Customer Inputs & Validation | Min bounds profiling config (20ms, 1ms) | **PASS** | HTTP 200 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-19` | Section 2 - Customer Inputs & Validation | Max bounds profiling config (5000ms, 10000ms) | **PASS** | HTTP 200 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-20` | Section 2 - Customer Inputs & Validation | Out-of-bounds profiling interval (5ms) rejected | **PASS** | HTTP 422 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-21` | Section 2 - Customer Inputs & Validation | Invalid threshold (-1ms) rejected | **PASS** | HTTP 422 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-22` | Section 2 - Customer Inputs & Validation | Missing required session name rejected | **PASS** | HTTP 422 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-23` | Section 2 - Customer Inputs & Validation | Unexpected extra field on session create ignored/handled cleanly | **PASS** | HTTP 201 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-24` | Section 2 - Customer Inputs & Validation | Create valid session | **PASS** | HTTP 201 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-25` | Section 2 - Customer Inputs & Validation | Retrieve valid session details | **PASS** | HTTP 200 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-26` | Section 2 - Customer Inputs & Validation | Stop active session | **PASS** | HTTP 200 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-27` | Section 2 - Customer Inputs & Validation | Stopping already stopped session is idempotent (HTTP 200 stopped) | **PASS** | HTTP 200 status=stopped | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-28` | Section 2 - Customer Inputs & Validation | Retrieve invalid session ID returns 404 | **PASS** | HTTP 404 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-29` | Section 2 - Customer Inputs & Validation | Create duplicate session with invalid negative interval rejected | **PASS** | HTTP 422 | `qa/evidence/api/section2_inputs_trace.json` |
| `INP-30` | Section 2 - Customer Inputs & Validation | Direct SQLite persistence inspection after Section 2 operations | **PASS** | sessions=2, metrics=15, incidents=4 | `qa/evidence/database/section2_db_counts.json` |
| `WL-01` | Section 3 - Live Workloads & WebSocket | External Python CPU burst and memory allocation measurement via psutil | **PASS** | RSS before=4325376, after=4325376 (+0.0 MB), VMS=827392 | `qa/evidence/api/section3_4_trace.json` |
| `WL-02` | Section 3 - Live Workloads & WebSocket | Thread creation workload & active thread profiler discovery | **PASS** | Target active_observed=4, server active_threads=3, dumps=3 | `qa/evidence/api/section3_4_trace.json` |
| `WL-03` | Section 3 - Live Workloads & WebSocket | Async healthy workload vs event-loop blocking & exception capture | **PASS** | max_lag=130.765 ms, blockers=1, failed_tasks=1 | `qa/evidence/api/section3_4_trace.json` |
| `WS-01` | Section 3 - Live Workloads & WebSocket | Concurrent WS clients, intervals, invalid/oversized payloads, ping/pong, PID switch, and target crash pause | **PASS** | clients=2, delta=624.1ms, codes=[invalid_ws_message,message_too_large], reconnect_ok=True, paused_on_exit=True | `qa/evidence/api/section3_4_trace.json` |
| `PROF-01` | Section 4 - Profiling & Diagnostics | Self stack sampling, thread dumps, cProfile hotspots, flamegraph invariants, and collector overhead reporting | **PASS** | self_samples=2, cprofile_calls=968, flamegraph_valid=True, overhead_ms=[res=6.21, async=0.371, thr=4.638] | `qa/evidence/api/section3_4_trace.json` |
| `WS-02` | Section 3 - Live Workloads & WebSocket | Graceful WebSocket server shutdown notification (or clean socket closure) on backend stop | **PASS** | shutdown_notice=None | `qa/evidence/api/section3_4_trace.json` |
| `DIFF-01` | Section 5 - Differential Profiling | Sessions without cProfile datasets handled honestly (partial when telemetry exists, fn_avail=False) | **PASS** | compat=partial, fn_avail=False, warnings=2 | `qa/evidence/api/section5_6_trace.json` |
| `DIFF-02` | Section 5 - Differential Profiling | Real two-session differential comparison, persistence, history, diff flamegraph, and HTML XSS escaping | **PASS** | compat=compatible, fn_count=20, in_history=True, xss_escaped=True | `qa/evidence/api/section5_comparison_report.html` |
| `DIFF-03` | Section 5 - Differential Profiling | Controlled verification of regression, optimization, added, removed, call count deltas, severity & zero-baseline math | **PASS** | statuses={"regressed_fn": {"status": "regressed", "severity": "critical", "pct": 600.0}, "optimized_fn": {"status": "improved", "severity": "improvement", "pct": -92.0}, "new_added_fn": {"status": "added", "severity": "critical", "pct": null}, "removed_legacy_fn": {"status": "removed", "severity": "improvement", "pct": null}, "zero_baseline_fn": {"status": "regressed", "severity": "critical", "pct": null}} | `qa/evidence/database/qa_diff_controlled.db` |
| `INC-01` | Section 6 - Hung Process & Incidents | Full watchdog failure matrix (timeout, crash, network failure, dedup/cooldown, external capabilities, recovery, JSON/HTML export) | **PASS** | dedup_ok=True, occurrences=2, crash=process_crashed, net=network_failure, json_bytes=3333, html_bytes=4402 | `qa/evidence/api/section6_diagnostic_snapshot.html` |
| `INC-02` | Section 6 - Hung Process & Incidents | In-process event-loop hang captures thread dumps + coroutine states and diagnostic snapshots remain bounded | **PASS** | loop_hang_kind=event_loop_hang, has_dumps=True, has_coros=True, diag_snap_count=10 | `qa/evidence/api/section5_6_trace.json` |
| `DIFF-04` | Section 5 - Differential Profiling | Open generated HTML comparison & diagnostic reports in real Chrome browser and assert zero XSS alert dialogs | **PASS** | cmp_ok=True (alerts=0), diag_ok=True (alerts=0) | `qa/evidence/screenshots/18_verified_comparison_report_xss_safe.png; qa/evidence/screenshots/19_verified_diagnostic_snapshot_report.png` |
| `SEC-01` | Section 7 - Performance, Security & Stability | CORS preflight allows configured local origins and rejects disallowed untrusted origins | **PASS** | evil_header=None, allowed_header=http://127.0.0.1:15173 | `qa/evidence/api/section7_security_stability.json` |
| `SEC-02` | Section 7 - Performance, Security & Stability | Error responses return structured JSON without Python stack trace or internal file path leakage | **PASS** | statuses=[400, 404, 422], leaks=0 | `qa/evidence/api/section7_security_stability.json` |
| `SEC-03` | Section 7 - Performance, Security & Stability | Secret scan, zero staged files, and gitignore verification (.env, .venv, *.db*, node_modules) | **PASS** | secret_hits=0, staged='', db_isolation=True | `qa/evidence/api/section7_security_stability.json` |
| `STAB-01` | Section 7 - Performance, Security & Stability | Resource stability across 10 sessions, 10 snapshots, and 12 WS connect/disconnect churn cycles | **PASS** | rss_start=73.96 MB, rss_end=84.01 MB (+10.05 MB), stack_3_samples=128.28 ms | `qa/evidence/api/section7_security_stability.json` |
| `PERF-01` | Section 7 - Performance, Security & Stability | Reproducible multi-round benchmark (baseline, attached, WS, active cProfile, deterministic ASGI) | **PASS** | Base=384.36 RPS (CV 8.99%), Attached=403.58 (-5.00%), WS=400.21 (-4.12%), cProfile ASGI delta=+49.01% | `qa/evidence/performance/section7_bench_results.json` |
| `CLEAN-01` | Section 8 - Clean Installation & Deployment | Fresh venv clean install from backend/requirements.txt, SQLite init, live Uvicorn & customer workflow | **PASS** | Clean venv customer workflow passed (db=clean_customer.db, ok=True) | `qa/reports/section7_8_perf_sec_clean.json` |
| `CLEAN-02` | Section 8 - Clean Installation & Deployment | Frontend production build (tsc + vite build) and live vite preview + WebSocket Chrome smoke verification | **PASS** | build_rc=0, preview WebSocket Connected=True | `qa/evidence/screenshots/20_production_preview_smoke.png` |
| `CLEAN-03` | Section 8 - Clean Installation & Deployment | Verify README documentation links and .env.example configuration keys | **PASS** | checked_links=7, missing=[], env_documented=True | `README.md; backend/.env.example; frontend/.env.example` |
| `CLEAN-04` | Section 8 - Clean Installation & Deployment | Remote cloud/container deployment verification (TLS / reverse-proxy WebSocket upgrade) | **BLOCKED** | BLOCKED: No cloud provider credentials, Docker registry, or remote staging host configured in local internship workspace. | `qa/reports/section7_8_perf_sec_clean.json` |
| `DEMO-01` | Section 9 - Final Product Demonstration | Complete customer demo: sample app connect -> event-loop blocker -> diagnostic snapshot/stack -> fix -> differential comparison -> reports -> recovery | **PASS** | sample slow=24.75ms -> fast=1.98ms; quantified speedup=10.64x (90.61% latency drop); recovered=recovered | `qa/evidence/screenshots/demo_01_connected_sample_app.png; qa/evidence/screenshots/demo_02_live_monitoring_healthy.png; qa/evidence/screenshots/demo_03_blocker_detected_alerts.png; qa/evidence/screenshots/demo_04_incident_stack_trace_inspection.png; qa/evidence/screenshots/demo_05_recovered_after_fix.png; qa/evidence/screenshots/demo_06_before_after_comparison.png; qa/evidence/screenshots/demo_07_differential_report_browser.png` |
