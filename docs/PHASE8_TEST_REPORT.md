# TachyonPulse — Phase 8 Test & Verification Report

**Date:** `2026-12-13`  
**Environment:** Windows 11 (`10.0.26300`), Python `3.14.2` (64-bit), SQLite `3.50.4`, Node.js `v24.16.0`, npm `11.18.0`, Google Chrome headless via Playwright `1.65.3`  
**All checks reported below were executed after final application edits.**

---

## 1. Automated Suite Verification (Post-Final Edit)

| Suite | Command | Outcome | Notes |
| :--- | :--- | :--- | :--- |
| **Backend (`pytest`)** | `.\backend\.venv\Scripts\python.exe -m pytest backend\tests -v` | **46 passed, 0 failed** (`1` Starlette deprecation warning) in `14.98s` | Covers all `40` Task 1–7 tests + `6` new Phase 8 regression tests (`test_watch_targets_persist_and_restore_across_restart`, `test_request_whitespace_trimming_and_blank_rejection`, `test_session_export_html_escapes_script_payloads`, `test_resource_monitor_bounded_primed_cache_and_external_cpu_warmup`, `test_external_subprocess_cpu_warmup_then_real_sample`, `test_differential_root_cause_attribution`, plus `ppid`/coro-name/summary assertions). |
| **Frontend (`Vitest`)** | `cd frontend; npm test -- --run` | **15 passed across 4 test files** in `12.14s` | Covers all `10` baseline tests + `5` new Phase 8 UI tests (launcher/worker & CPU warmup, OnboardingBanner dismiss/restore, Quick-Pick Watchdog pre-fill, Session Summary + Export JSON + Compare handoff, active/idle thread sorting + Copy Stack + `cProfile` overhead notice + `?view=` URL sync). |
| **Frontend Production Build** | `cd frontend; npm run build` | **Succeeded** in `8.86s` (`2044` modules) | Initial chunk `89.44 kB` (`21.54 kB` gzip), `SessionsSnapshotsPage` `24.96 kB`, `DifferentialProfilingPage` `27.05 kB`; zero >500 kB chunk warnings. |
| **Launcher Syntax Validation** | `[System.Management.Automation.Language.Parser]::ParseFile("scripts\start_dev.ps1", ...)` | **Passed** | `421` PowerShell AST tokens, `0` parse errors. |

---

## 2. Live Backend Restart, API, WebSocket & Persistence Verification

Executed standalone script (`verify_phase8_live.py`) spawning **two sequential independent Uvicorn processes** sharing one SQLite WAL database plus a busy external Python subprocess:

1. **Watchdog Restart Durability:** Registered target `"live-restart-target"` on Backend Instance #1 -> triggered real `503` incident + diagnostic snapshot -> terminated Instance #1 completely -> booted Backend Instance #2 against the same SQLite DB -> verified `watch_targets`, `active_incident_id`, diagnostic snapshot, and comparison records all restored cleanly, then toggled HTTP health to `200` and verified incident transitioned to `recovered`.
2. **Input Trimming & 422 Validation:** Verified `"   "` session name returns `422 request_validation_error` (confirming the `exceptions.py` `jsonable_encoder` fix) while `"  phase8-base  "` trims to `"phase8-base"`.
3. **WebSocket CPU Warmup & `ping`/`pong`:** Switched live WS stream onto external worker subprocess -> verified frame #1 returned `cpu_warmup: true` and frame #2 returned `cpu_warmup: false` (and `pong` received).
4. **Session Summary & Exports:** Verified `/api/v1/sessions/{id}` returns populated `summary` and `/export?format=json|html` returns downloadable reports.

---

## 3. Live Playwright Chrome E2E & Responsive Audit

Executed `verify_phase8_browser.py` (`qa\.venv\Scripts\python.exe`, Chromium headless `1440x900` + `390x844`) against live FastAPI (`127.0.0.1:18000`) and Vite (`127.0.0.1:15173`):
Machine-readable evidence saved in [`phase8_browser_verify.json`](phase8_evidence/phase8_browser_verify.json) and `8` PNG screenshots in [`docs/phase8_evidence/screenshots/`](phase8_evidence/screenshots/).

| Browser Check | Result | Evidence |
| :--- | :--- | :--- |
| Initial load, WS `Live Stream Connected`, `OnboardingBanner` Mode A/B visible | **PASS** | `after_01_onboarding_and_live.png` |
| External PID selection + `.venv` `LAUNCHER`/`WORKER` hierarchy badges | **PASS** | `after_03_async_sandbox_and_blockers.png` |
| `Threads & Stacks` `active stack` sorted before `idle wait` + `Copy Stack` (`Copied Stack`) | **PASS** | `after_02_threads_active_sort.png` |
| `Async & Blockers` `SANDBOX TEST TOOL` badge + simulated blocker coroutine names (`Suspected:`) | **PASS** (after fixing `blocking_duration_ms: 150 -> 280`) | `after_03_async_sandbox_and_blockers.png` |
| `D3 Flamegraph` `cProfile` overhead notice visible | **PASS** | DOM verified |
| `Incidents` `Quick-Pick Python Process` dropdown + `Add Watch Target` + `Check Now` (`Healthy`) | **PASS** | `after_04_incidents_quickpick.png` |
| Top navbar `?view=sessions` sync + hard browser `reload()` retains Sessions & Snapshots (`OBS-01`) | **PASS** | DOM + URL check |
| Session creation/snapshot/stop + `Session Performance Summary` KPI cards + `Session JSON` / `Session HTML` download + HTML render | **PASS** | `after_05_sessions_summary_export.png`, `after_06_session_html_export.png` |
| One-click `Compare Session` handoff -> `Differential Profiling` + `Compare` + HTML report link | **PASS** | `after_07_differential_handoff.png` |
| `Dismiss` onboarding persisted across page reload (`Show Quickstart Guide`) | **PASS** | DOM + `localStorage` |
| Responsive mobile `390x844` horizontal overflow check (`live`, `sessions`, `differential`) | **PASS** (`scrollWidth: 390`, `clientWidth: 390`, overflow `false` on all 3) | `after_08_mobile_responsive.png` |
| Console errors / page errors / unexpected `>= 400` HTTP responses | **PASS** (`0` console errors, `0` page errors, `0` failed requests) | `phase8_browser_verify.json` |

---

## 4. Phase 8 Overhead Benchmark Results

Command: `benchmarks\run_benchmarks.py --label phase8-post --rounds 3 --requests 900 --concurrency 8 --sample-ms 1000 --ws-interval-ms 2000 --output ..\docs\phase8_evidence\phase8_benchmarks.json`

| Benchmark Mode | Mean RPS | CV % | Mean Avg Latency | Mean p95 Latency | Process CPU % | RSS MB |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Deterministic ASGI Baseline** | `641.12` | `18.04%` | `7.077 ms` | — | — | — |
| **Deterministic ASGI + Session (`1000ms`)** | `679.44` | `9.52%` | `6.403 ms` | — | — | — |
| **Deterministic ASGI + Continuous `cProfile`** | `259.49` | `17.37%` | `17.840 ms` | — | — | — |
| **Live Uvicorn Baseline (`3x900`)** | `232.62` | `12.19%` | `33.167 ms` | `65.858 ms` | `34.54%` | `67.93` |
| **Live Uvicorn Attached** | `213.84` | `16.60%` | `36.490 ms` | `84.801 ms` | `33.30%` | `71.31` |
| **Live Uvicorn + WebSocket (`2000ms`)** | `270.87` | `3.96%` | `28.205 ms` | `49.025 ms` | `36.21%` | `80.19` |
| **Live Uvicorn + Periodic `cProfile`** | `248.97` | `9.31%` | `30.851 ms` | `59.213 ms` | `44.72%` | `71.01` |

### Honest Overhead Assessment & Variability Analysis
- **Deterministic ASGI `679.44` vs. `641.12 RPS` comparison:** In `phase8_benchmarks.json`, the deterministic ASGI session (`1000 ms` sample cadence) averaged **`679.44 RPS`** (stdev `64.71`, CV `9.52%`, mean latency `6.403 ms`) versus the unattached baseline average of **`641.12 RPS`** (stdev `115.66`, CV `18.04%`, mean latency `7.077 ms`). That represents a **`+38.32 RPS` (`+5.98%`) positive throughput difference**, which algebraically computes as **`-5.98%` measured degradation** (`(641.12 - 679.44) / 641.12 * 100`). A negative measured degradation does **not** mean profiling accelerates application execution — it reflects sample-run noise falling well inside the baseline's `18.04%` Windows scheduling variability.
- **Deterministic ASGI active `cProfile`:** Always-on `cProfile` reduced throughput from `641.12` to `259.49 RPS` (**`+59.53%` throughput degradation**, mean latency rising from `7.077 ms` to `17.840 ms`) and raised live Uvicorn server CPU from `34.54%` to `44.72%`.
- **Live Uvicorn `3x900` multi-round benchmarks:** Baseline (`232.62 RPS`, CV `12.19%`) vs. `attached` (`213.84 RPS`, `+8.07%` degradation within noise floor, CV `16.60%`) vs. `with_ws` (`270.87 RPS`, `-16.44%` algebraic degradation within Windows scheduler noise; server CPU `36.21%` vs `34.54%`, RSS `80.19 MB` vs `67.93 MB`).
- **Universal `< 2%` Claim Prohibited:** Because steady-state live runs exhibit `3.96%`–`18.04%` Windows scheduling variance and active `cProfile` degrades throughput by `59.53%` (while prior Task 6 high-frequency `500 ms` SQLite session commits degraded `1,502.65 RPS` ASGI load by `+36.19%`), the `< 2%` profiling overhead target is **not** claimed universally.

---

## 5. Independent Pre-Commit Audit Verification

Executed `independent_phase8_audit.py` and secret/path scan:
- **Multi-Target Watchdog Restart:** Registered `3` targets (`enabled`, `disabled`, `unavailable_pid`) across two sequential Uvicorn restarts sharing one SQLite DB; verified all `3` restored with `0` duplicate targets, `0` duplicate incidents on re-probe (`occurrence_count == 2`), preserved `disabled` non-firing state, and intact snapshot associations.
- **Validation & Memory Hygiene:** Submitted whitespace-only strings (`"   "`) to `/sessions`, `/snapshots`, `/incidents/targets`, and `/comparisons` (all returned HTTP `422`), trimmed padded names cleanly, and inserted `600` mock PIDs into `ResourceMonitor(max_primed_pids=512)` verifying strict LRU cap at `512` with oldest eviction and active `os.getpid()` monitoring intact.
- **Process Hierarchy & External CPU Warmup:** Targeted a spawned Windows `.venv` child worker burning CPU under its parent wrapper stub; verified initial `ResourceMonitor.collect()` reported `cpu_warmup=True`, transitioning to `cpu_warmup=False` with `97.8%` measured CPU after `0.25s`.
- **Session Summary Math Verification:** Verified `SessionDetailResponse.summary` matched exact averages/maxima computed over the `8` persisted resource rows in SQLite.
- **Browser Disconnect/Reconnect & Launcher Execution:** Simulated live backend termination in headless Chromium (`18025` / `15175`), verifying `Reconnecting` badge and offline error hint citing `http://127.0.0.1:18025`, followed by recovery to `Connected` after backend restart; executed `scripts/start_dev.ps1 -BackendPort 18026 -FrontendPort 15176 -NoReload` confirming both `/api/v1/health` and Vite `/` served HTTP `200`.
- **Privacy Exclusion (`docs/phase8_evidence/screenshots/`):** Inspected all `8` PNG screenshots (`2,931,138` bytes total); excluded `docs/phase8_evidence/screenshots/` via `.gitignore` because rendered `cmdline_preview` text displays the local workstation path. Zero secret/token or local-path hits remain across all staged candidate text files.
