# TachyonPulse — Phase 8 Complete Product Audit (Stage 1)

**Audit Date:** `2026-12-13`  
**Repository Baseline:** `main` @ `6f92e5a` (`feat: complete TachyonPulse profiling platform and QA validation`)  
**Existing Test & QA Baseline:** `40` backend `pytest` tests passing, `10` frontend `Vitest` tests passing, Vite production build passing (`77.53 kB` main bundle), `64` isolated QA checks (`63 passed`, `0 failed`, `1 blocked` remote cloud/TLS deployment).

---

## Executive Product Assessment

TachyonPulse has a solid systems engineering core (`FastAPI`, `psutil`, `asyncio`, `threading`, `cProfile`, SQLite WAL, `DifferentialProfiler`, `HungProcessMonitor`, React + Recharts + D3 UI). All implemented APIs use real measurements and honestly disclose external-PID limitations on Python `3.14.2`.

From a **customer and engineering team adoption perspective**, however, the product currently behaves more like an internal engineering workbench than a self-explanatory developer tool: key workflows are siloed across tabs, watchdog targets vanish across backend restarts, Windows virtualenv launcher processes look identical to worker processes, historical sessions lack aggregated executive summaries and direct comparison handoff, and first-time developers have no in-product onboarding or actionable error troubleshooting guidance.

---

## Audit Across All 14 Product Areas

### 1. Customer Onboarding & First-Time Setup
- **Observed Behavior:** Opening `http://localhost:5173/` drops users directly into `DashboardPage.tsx` with 5 metric cards, 3 telemetry charts, process sidebar, and 5 dashboard subtabs.
- **Pain Points:**
  - Zero first-time onboarding guide inside the UI explaining the two fundamentally different modes: **(A) Local FastAPI in-process profiling** vs. **(B) External Python PID resource/health monitoring**.
  - No empty-state quickstart CTA when `sessions=0`, `comparisons=0`, or `watch_targets=0`.
  - Local setup requires manually copying `.env.example` files and running two separate terminals (`README.md`).

### 2. Dashboard Usability & Navigation
- **Observed Behavior:** `App.tsx` manages `"live" | "sessions" | "differential"` in `React.useState` (`DashboardPage` stays mounted), while `DashboardPage.tsx` keeps subtabs (`overview`, `flamegraph`, `threads`, `async`, `incidents`) in local component state.
- **Pain Points & Edge Cases:**
  - **Hard reload loses sub-page context (`OBS-01`):** Refreshing Chrome on **Sessions & Snapshots** or **Differential Profiling** resets to **Live Monitoring**.
  - **Siloed Workflows:** Users cannot jump from inspecting a completed session in **Sessions & Snapshots** directly into **Differential Profiling** pre-filled with that session.
  - **No Process Quick-Pick in Watchdog:** `IncidentMonitoringPanel.tsx` requires users to manually type PIDs instead of offering a quick dropdown of already-discovered Python processes.

### 3. Python Process Discovery & Profiling
- **Observed Behavior:** `ExternalPidProfiler.list_python_processes()` (`backend/app/profiler/external_pid.py`) uses two-stage `psutil` filtering + bounded `(pid, create_time)` cache. External PIDs disclose `resource-only` limitations (`501 Not Implemented` on stack samples without `py-spy` or Python 3.15 `profiling.sampling`).
- **Pain Points:**
  - **Windows `.venv` Launcher Confusion:** Launching any `.venv\Scripts\python.exe` server spawns a lightweight `~4 MB` launcher stub PID AND a `~60-80 MB` child worker PID. Both display identically (`PID XXXX python.exe EXTERNAL`) because `ProcessSummary` (`backend/app/models/schemas.py`) lacks `ppid` and `ProcessSelectorPanel.tsx` does not surface launcher vs. child worker context.

### 4. Async Task & Event-Loop Diagnostics
- **Observed Behavior:** `AsyncProfiler` measures wake-up drift (`probe_interval_ms=200`), tracks coroutine names & exceptions safely, and `AsyncWorkloadSimulator` (`simulator.py`) triggers bounded non-blocking/blocking/failing tasks.
- **Pain Points:**
  - **Opaque Task Labels in Blocker Alerts:** `AsyncBlockerEvent.suspected_tasks` (`async_profiler.py`) frequently logs auto-generated asyncio names like `Task-34`, without coroutine name or location (`coro_name @ file:line`).
  - **Simulator Ambiguity:** In `AsyncAlertsPanel.tsx`, the **"Simulate Loop Blocker"** button sits beside **"Set Threshold"** without a prominent sandbox/test badge clarifying that triggered blocker events are synthetic diagnostics injected into the live server process rather than real user traffic.

### 5. Thread Profiling
- **Observed Behavior:** `ThreadProfiler` inspects `threading.enumerate()` + `sys._current_frames()` under a lock with bounded `OrderedDict(max 500)`, and `ThreadDiagnosticsPanel.tsx` renders collapsible stack traces.
- **Pain Points:** All threads appear in discovery order without highlighting active application/uvicorn worker frames vs. idle stdlib waits, and there is no one-click **"Copy Stack Trace"** action for sharing diagnostics in bug reports.

### 6. CPU & Memory Monitoring
- **Observed Behavior:** `ResourceMonitor` (`backend/app/profiler/resource_monitor.py`) reads real `psutil` system/process CPU, RSS, VMS, handle/FD counts, and `collection_overhead_ms`.
- **Technical Debt / Edge Case:**
  - Calling `proc.cpu_percent(interval=None)` in `_resolve_process()` (line 48) and again `< 1 ms` later in `collect()` (line 74) guarantees the **very first poll** for a newly selected external PID reports `0.0%` CPU without flagging that CPU requires a 2-sample interval to warm up.
  - `ResourceMonitor._primed_pids` (`set[int]`, line 30) has no upper bound or eviction for exited transient PIDs.

### 7. Differential Profiling & Regression Detection
- **Observed Behavior:** `DifferentialProfiler` (`backend/app/profiler/differential.py`) compares two SQLite sessions across function timings, call counts, CPU, memory, and loop lag, builds `DiffFlameNode` trees, persists comparisons, and exports XSS-escaped standalone HTML reports.
- **Pain Points & Duplication:**
  - **Duplicate Session Recording UI:** `DifferentialProfilingPage.tsx` (`handleRecordSampleSession`, lines 110–145) embeds a separate **"Record Session + cProfile"** mini-widget duplicating session creation/stopping alongside `SessionsSnapshotsPage.tsx`.
  - **Missing Natural-Language Bottleneck Classification:** Findings report numbers (e.g., *cumulative time increased by X ms*) without explaining the **likely cause** (e.g., *high self-time CPU bottleneck* vs. *blocking I/O or sleep downstream* vs. *call-count N+1 amplification*).

### 8. Hung-Process Detection & Incident Snapshots
- **Observed Behavior:** `HungProcessMonitor` (`backend/app/profiler/watchdog.py`) probes PID liveness, HTTP health (`follow_redirects=False`), and event-loop lag with cooldown/deduplication (`incidents` + `snapshots` persisted in SQLite WAL), fixed cleanly in QA `DEF-01` for external URL targets.
- **Critical Durability Defect (`P0`):**
  - **Registered Watch Targets are In-Memory Only (`self._targets: dict[str, _WatchTargetState] = {}`):** `database.py` has tables for `profiling_sessions`, `telemetry_metrics`, `snapshots`, `session_comparisons`, and `incidents`, **but NO `watch_targets` table**. Every server restart wipes all registered watch targets while keeping historical `incidents` rows referencing non-existent `target_id` values!

### 9. Historical Sessions & Reports
- **Observed Behavior:** `GET /api/v1/sessions/{session_id}` returns `SessionDetailResponse(session, recent_metrics, snapshots)`, and `SessionsSnapshotsPage.tsx` lets users filter sessions, view raw metric rows, capture snapshots, and export individual snapshots (`JSON`/`HTML`).
- **Pain Points:**
  - No **aggregated Profiling Session Summary** (min/avg/max CPU, peak RSS, avg/max lag, blockers detected, health overview) is returned on `SessionDetailResponse` or rendered in `SessionsSnapshotsPage.tsx`, despite `DifferentialProfiler` already computing `SessionMetricSummary` internally.
  - No standalone **Session Summary HTML/JSON export**, forcing users to compare two sessions just to export an executive summary.

### 10. REST API & WebSocket Reliability
- **Observed Behavior:** All REST endpoints return structured domain errors (`exceptions.py`), and `LiveStreamManager` (`ws_manager.py`) streams coalesced JSON payloads concurrently with `8,192`-char frame limits and clean shutdown.
- **Pain Points:**
  - `useLiveTelemetry.ts` (`selectPid`, line 188) wipes all chart history immediately (`setHistory([])`) on PID switch, displaying a blank box until the next tick arrives.
  - When backend API/WS is down on initial visit, the error message (`"Unable to reach TachyonPulse backend API."`) does not tell the user **which URL failed** (`getApiBaseUrl()`, `getWsBaseUrl()`) or how to verify backend startup.

### 11. Security & Input Validation
- **Audit Status:** Strong baseline (explicit CORS dev/preview origins, `http`/`https` URL validation + `follow_redirects=False`, WS `8192`-char limit, `html.escape` on all reports, no traceback leaks, `.gitignore` protects secrets/DBs/artifacts).
- **Remaining Minor Validation Gap:** `SessionCreateRequest.name`, `SnapshotCreateRequest.label`, and `WatchTargetCreateRequest.name` allow whitespace-only strings (`"   "`) because `min_length=1` runs without whitespace trimming/validation.

### 12. Performance Overhead & Resource Usage
- **Verified Benchmarks:** Steady-state HTTP + WebSocket streaming (`1000 ms` session / `2000 ms` WS) remains within single-machine Windows scheduler variance (`384–411 RPS`, `3.16%–14.34%` CV), while continuous `cProfile` causes **`+46%–49%`** deterministic ASGI degradation (`493.20 RPS` vs `967.29 RPS`).
- **UX Transparency Gap:** The `Capture` `cProfile` button in `FlamegraphPanel.tsx` does not inform operators that running an active `cProfile` capture adds measurable tracing overhead while active.

### 13. Installation & Deployment Readiness
- **Verified Clean Install:** Installing `backend/requirements.txt` in a clean temporary venv and building `frontend` (`npm run build` -> `77.53 kB` initial JS chunk) succeeded cleanly; `npm run preview` + WebSocket smoke passed.
- **Adoption Gap:** No single developer startup helper or production reverse-proxy (`Nginx`/`Caddy` `wss://`) + containerization recipe exists for engineering teams moving beyond two manual PowerShell terminals.

## 14. Documentation & Error Messages
- **Observed Behavior:** `README.md`, `docs/architecture.md`, `docs/DEVELOPMENT_LOG.md`, `docs/PERFORMANCE_REPORT.md`, and `qa/*.md` are thorough and honest.
- **Minor Consistency Polish Needed:** Minor cross-report wording clarification explaining why pre-commit Task 6 (`4×1500`) vs. QA (`3×900`) benchmarks show slightly different baseline RPS/CV values (different sample counts/concurrency under live Windows CPU scheduling), plus actionable UI error strings referencing actual API/WS URLs.

---

## Phase 8 Resolution Status Summary (`2026-12-13`)

| Improvement ID | Priority | Audit Finding Resolved | Verification Status |
| :--- | :---: | :--- | :--- |
| **P0-1** | **P0** | Persisted `watch_targets` in SQLite (`database.py`, `repository.py`, `watchdog.py`, `lifespan.py`) | **Implemented & Verified** (real multi-instance restart E2E) |
| **P0-2** | **P0** | Whitespace trimming/blank rejection (`schemas.py`, `exceptions.py`) & bounded `ResourceMonitor._primed_pids` (`OrderedDict` max 512) | **Implemented & Verified** (`pytest` + `jsonable_encoder` 422 fix) |
| **P0-3** | **P0** | Added `ppid` discovery, Windows `.venv` `LAUNCHER`/`WORKER` badges, cached `psutil.Process` handles, & `cpu_warmup` indicator | **Implemented & Verified** (`pytest`, `Vitest`, live UI) |
| **P1-1** | **P1** | Dismissible `OnboardingBanner` (`Mode A` vs. `Mode B` + quickstart links + `localStorage`) | **Implemented & Verified** (`Vitest` + Playwright reload) |
| **P1-2** | **P1** | Additive `SessionDetailResponse.summary`, `/sessions/{id}/export?format=json\|html`, Session KPI summary card | **Implemented & Verified** (`pytest`, `Vitest`, browser HTML export) |
| **P1-3** | **P1** | Coroutine names in `suspected_tasks` & root-cause attribution (`cpu_self_time`/`call_amplification`/`downstream_wait`) | **Implemented & Verified** (`pytest`, Playwright) |
| **P1-4** | **P1** | One-click `Compare` handoff (`Sessions` -> `Differential`) & Watchdog `Quick-Pick Python Process` selector | **Implemented & Verified** (`Vitest`, Playwright) |
| **P1-5** | **P1** | Actionable offline API/WS URL hints, `SANDBOX TEST TOOL` badge (+ deterministic `280ms` blocker fix), PID-switch chart continuity | **Implemented & Verified** (`Vitest`, Playwright) |
| **P2-1** | **P2** | `active stack` vs. `idle wait` thread ordering/badges + one-click `Copy Stack` | **Implemented & Verified** (`Vitest`, Playwright) |
| **P2-2** | **P2** | `?view=` URL sync preserving route on reload (`OBS-01`) + `cProfile` overhead notice | **Implemented & Verified** (`Vitest`, Playwright reload) |
| **P2-3** | **P2** | `scripts/start_dev.ps1` launcher & Nginx/Caddy `wss://` production deployment docs | **Implemented & Verified** (PS parser, doc check) |
| **P3-1** | **P3** | Python 3.15+ external `profiling.sampling`, OTLP/webhooks, Docker CI | **Deferred Roadmap** (out of Phase 8 scope) |
