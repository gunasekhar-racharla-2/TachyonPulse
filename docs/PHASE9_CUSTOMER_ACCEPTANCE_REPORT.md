# TachyonPulse — Phase 9 Customer Acceptance Demonstration Report

- **Date:** `2026-12-14`
- **Runner:** [`qa/phase9/scripts/run_stage11_customer_demo.py`](../qa/phase9/scripts/run_stage11_customer_demo.py)
- **Result:** **4/4 Scenarios PASSED** ([`qa/phase9/reports/stage11_customer_demo.json`](../qa/phase9/reports/stage11_customer_demo.json))

---

## 1. Real Customer End-to-End Scenario

**Objective:** Launch an independent customer FastAPI microservice (`qa/phase9/fixtures/workload_app.py` on port `19060`, launcher PID `25548` / child worker PID `11292`), monitor it live in Chrome through TachyonPulse, diagnose an injected performance hang & async blocker, verify code optimization and incident recovery, and export standalone reports.

---

## 2. Step-by-Step Execution & Verified Artifacts

| Step | Customer Workflow Stage | Observed Output & Metrics | Evidence |
| :---: | :--- | :--- | :--- |
| **1–3** | Open TachyonPulse Live Dashboard, run unoptimized `O(n²)` workload (`/work?n=2000`), refresh & select external PID `25548` (`P9-S11-01`). | Unoptimized endpoint took `10.972 ms` (`slow` mode); launcher/worker `ppid` metadata rendered and attached cleanly via WebSocket target switching. | [`p9_demo_step1_live.png`](../qa/phase9/evidence/screenshots/p9_demo_step1_live.png), [`p9_demo_step3_selected_pid.png`](../qa/phase9/evidence/screenshots/p9_demo_step3_selected_pid.png) |
| **4–6** | Register `Customer-Checkout-Service` in Watchdog (`600ms` timeout, `2s` cooldown), inject `1.5s` event-loop hang, inspect incident + snapshot + in-process async/thread stacks (`P9-S11-02`). | Immediate probe timed out cleanly, creating Incident `cc8f48c8bcd6418a8996416df6ee9f04` (`investigating` / `critical`) and Diagnostic Snapshot `e5bb335fa1fc4cc49f6c9f69ee2c210f`. Live UI banner surfaced active incident and async/thread traces inspected on local runtime. | [`p9_demo_step5_incident_detected.png`](../qa/phase9/evidence/screenshots/p9_demo_step5_incident_detected.png), [`p9_demo_step6_threads_tasks.png`](../qa/phase9/evidence/screenshots/p9_demo_step6_threads_tasks.png) |
| **7–8** | Record baseline profiling session (`demo-before-optimization` + `0.8s` `cProfile`), switch workload to `O(1)` set lookup (`workload_mode=fast`) & disable hang, probe recovery (`P9-S11-03`). | Endpoint latency dropped from `10.972 ms` (`slow`) to `0.545 ms` (`fast`). Watchdog health check passed and automatically transitioned incident `cc8f48c8bcd6418a8996416df6ee9f04` to **`recovered`**. | [`p9_demo_step8_recovered.png`](../qa/phase9/evidence/screenshots/p9_demo_step8_recovered.png), [`stage11_demo_summary.json`](../qa/phase9/evidence/api/stage11_demo_summary.json) |
| **9–10** | Capture comparison session (`demo-after-optimization`), generate comparison `4ca588ae842d4ae9ab91119f81fe9a95`, and export standalone JSON/HTML reports (`P9-S11-04`). | All 4 exports returned HTTP `200`: Snapshot JSON (`16,281 B` equiv / saved), Snapshot HTML, Session HTML, and Differential HTML Report saved directly to disk. | [`p9_demo_step9_differential.png`](../qa/phase9/evidence/screenshots/p9_demo_step9_differential.png), [`demo_differential_report.html`](../qa/phase9/evidence/api/demo_differential_report.html), [`demo_snapshot_export.html`](../qa/phase9/evidence/api/demo_snapshot_export.html), [`demo_snapshot_export.json`](../qa/phase9/evidence/api/demo_snapshot_export.json), [`demo_session_export.html`](../qa/phase9/evidence/api/demo_session_export.html) |

---

## 3. Customer Acceptance Conclusion

All 10 customer acceptance workflow stages passed in an isolated end-to-end run using real processes, real Chrome browser automation, real SQLite persistence, and real diagnostic exports.
