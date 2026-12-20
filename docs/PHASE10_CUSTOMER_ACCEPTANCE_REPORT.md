# TachyonPulse — Phase 10 Customer Acceptance Report

**Date:** 2026-12-20
**Browser:** Google Chrome (headless via Playwright)
**Viewports Tested:** Desktop `1440×900` and Mobile `390×844`
**Stack:** Live Uvicorn backend (`127.0.0.1:18792`, isolated temp SQLite WAL DB, `TACHYON_ALLOW_WORKLOAD_SIMULATOR=false`) + live Vite server (`127.0.0.1:15176`)
**Evidence:** `qa/phase10/reports/stage6_customer_acceptance.json` and 8 screenshots under `qa/phase10/evidence/screenshots/`.

## 1. Customer Workflow Results

| # | Workflow | Result | Evidence / Notes |
| :---: | :--- | :---: | :--- |
| 1 | Sign in as administrator (bootstrap → logout → login) | **PASS** | `01_login_gate.png`; role pill confirmed `ADMIN` |
| 2 | Create a `viewer` account (`qa_viewer`) | **PASS** | Table cell verified via User Account Management |
| 3 | Create and revoke an API key (`qa-day6-key`) | **PASS** | `04_api_key_one_time_secret.png`; `tpk_...` shown once, copied, dismissed, two-step confirmed revoke |
| 4 | Start, monitor, snapshot & stop a profiling session | **PASS** | `05_sessions_and_snapshots.png`; session summary KPIs + manual snapshot captured & stopped |
| 5 | View live telemetry via single-use WS ticket | **PASS** | `02_live_monitoring_admin.png`; `Live Stream Connected`, `?ticket=ws1_...`, zero tokens in Web Storage |
| 6 | Review incidents & watchdog target | **PASS** | `03_incidents_watchdog.png`; process event-loop target registered cleanly with SSRF protection active |
| 7 | Compare two profiling sessions (`cProfile`) | **PASS** | `06_differential_comparison.png`; recorded `diff-base-qa` & `diff-comp-qa`, compared, HTML report ready |
| 8 | Export JSON & HTML reports (authenticated Blob) | **PASS** | Downloaded valid `tachyonpulse-session-2911719e5328450d80f2a7b4741b0d37.{json,html}` |
| 9 | Verify `viewer` read-only restrictions | **PASS** | `07_viewer_api_keys_no_admin.png`, `08_mobile_viewer_sessions.png`; mutations disabled, admin panels hidden |
| 10 | Sign out & verify protected access denied | **PASS** | Returned to login screen; unauthenticated `GET /api/v1/sessions` returned `401` |

## 2. Responsive Layout & Browser Health

- **Desktop (`1440×900`) Horizontal Overflow:** `0px` (**PASS**)
- **Mobile (`390×844`) Horizontal Overflow:** `0px` (**PASS**)
- **Console Errors (solo run):** `0`
- **Page / Uncaught Exceptions:** `0`

## 3. Customer Acceptance Decision

**ACCEPTED WITH LIMITATIONS.** All 10 primary customer workflows pass end-to-end with zero functional blockers. Customers should be informed upfront of the three documented boundaries: memory-only browser login resets on full reload, external PID stack-frame sampling requires Python 3.15 or `py-spy`, and active `cProfile` capture adds substantial tracing overhead.
