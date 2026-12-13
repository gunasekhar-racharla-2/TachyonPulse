# TachyonPulse — Phase 8 Implementation Report

**Date:** `2026-12-13`  
**Starting Commit:** `6f92e5a` (`feat: complete TachyonPulse profiling platform and QA validation`)  
**Scope:** Implementation of all approved **P0 (Critical Reliability)**, **P1 (Customer Readiness)**, and **P2 (Developer Polish)** batches from [PRODUCT_AUDIT.md](PRODUCT_AUDIT.md) and [PRODUCT_IMPROVEMENT_PLAN.md](PRODUCT_IMPROVEMENT_PLAN.md), while leaving all Git changes unstaged and preserving existing `qa/` evidence.

---

## 1. Summary of Changes by Batch

### Batch 1 — P0 Critical Reliability
1. **P0-1: Persistent Watchdog Targets (`watch_targets` SQLite Table)**
   - Added migration-safe `CREATE TABLE IF NOT EXISTS watch_targets` + `idx_watch_targets_enabled_created` to [database.py](../backend/app/storage/database.py).
   - Implemented `save_watch_target()`, `list_watch_targets()`, `delete_watch_target()`, and `_row_to_watch_target()` in [repository.py](../backend/app/storage/repository.py).
   - Added `HungProcessMonitor.restore_targets()` and `_persist_target_state_safe()` in [watchdog.py](../backend/app/profiler/watchdog.py), reconciling stale `active_incident_id` references and skipping corrupt rows safely without crashing startup. Wired restoration into [lifespan.py](../backend/app/core/lifespan.py) and wrapped target add/delete routes via `asyncio.to_thread` in [incidents.py](../backend/app/api/routes/incidents.py).
2. **P0-2: Strict Whitespace Validation & Memory Hygiene**
   - Added `_strip_required_text` and `_strip_optional_text` Pydantic `@field_validator(..., mode="before")` hooks across `SessionCreateRequest`, `SnapshotCreateRequest`, `ComparisonCreateRequest`, and `WatchTargetCreateRequest` in [schemas.py](../backend/app/models/schemas.py).
   - **Additional Production Defect Fixed:** Writing the whitespace validation regression test exposed a latent FastAPI bug in [exceptions.py](../backend/app/core/exceptions.py): `handle_validation_error` passed `exc.errors()` directly to `JSONResponse`, causing `TypeError: Object of type ValueError is not JSON serializable` whenever a `@field_validator` raised `ValueError`. Fixed by wrapping `exc.errors()` with `jsonable_encoder(...)`.
   - Replaced unbounded `ResourceMonitor._primed_pids: set[int]` in [resource_monitor.py](../backend/app/profiler/resource_monitor.py) with a lock-guarded `OrderedDict[int, tuple[psutil.Process, float]]` LRU cache bounded to `max_primed_pids=512` while always retaining the current server PID.
3. **P0-3: Process Discovery Hierarchy (`ppid`) & Accurate CPU Warmup**
   - Added `ppid: int | None = None` to `ProcessSummary` ([schemas.py](../backend/app/models/schemas.py), [telemetry.ts](../frontend/src/types/telemetry.ts)).
   - Updated [external_pid.py](../backend/app/profiler/external_pid.py) and [resource_monitor.py](../backend/app/profiler/resource_monitor.py) to cache `(psutil.Process, create_time)` handles safely (`OrderedDict` bounded `256` / `512`). **Root defect fixed:** previously, creating a new `psutil.Process(pid)` on every external poll discarded `psutil`'s internal per-process CPU counter baseline, causing external PIDs to report `0.0%` repeatedly. Reusing cached `psutil.Process` handles makes subsequent CPU delta measurements accurate, while setting `cpu_warmup=True` on `ProcessResourceSnapshot` annotates the initial baseline sample cleanly in [MetricCards.tsx](../frontend/src/components/MetricCards.tsx) (`"Warming up"` badge).
   - Enhanced [ProcessSelectorPanel.tsx](../frontend/src/components/ProcessSelectorPanel.tsx) to badge Windows `.venv` parent wrapper stubs (`LAUNCHER` + `"Spawns PID ..."`) and child worker processes (`WORKER` + `"Child of PID ..."`).

### Batch 2 — P1 Customer Readiness
1. **Interactive Onboarding ([OnboardingBanner.tsx](../frontend/src/components/OnboardingBanner.tsx), [DashboardPage.tsx](../frontend/src/pages/DashboardPage.tsx)):** Dismissible quickstart guide (`localStorage` persisted) explaining **Mode A (In-Process Runtime)** vs. **Mode B (External PID)** with direct workflow jump actions.
2. **Session Summaries & Export ([differential.py](../backend/app/profiler/differential.py), [sessions.py](../backend/app/api/routes/sessions.py), [report_html.py](../backend/app/profiler/report_html.py), [SessionsSnapshotsPage.tsx](../frontend/src/pages/SessionsSnapshotsPage.tsx)):** Added additive `SessionDetailResponse.summary` (`summarize_session_from_storage()`), standalone `GET /api/v1/sessions/{session_id}/export?format=json|html` with XSS escaping, Session Performance Summary KPI cards, and `Session JSON` / `Session HTML` export links.
3. **Enriched Async Blocker & Differential Root-Cause Attribution ([async_profiler.py](../backend/app/profiler/async_profiler.py), [differential.py](../backend/app/profiler/differential.py)):** Included coroutine names & source location (`Task (coro_name) @ file:line`) in `AsyncBlockerEvent.suspected_tasks`; added `_classify_regression_cause()` (`cpu_self_time`, `call_amplification`, `downstream_wait`) in differential finding descriptions and `supporting_measurements`.
4. **Integrated Workflows & Safety Labels ([App.tsx](../frontend/src/App.tsx), [DifferentialProfilingPage.tsx](../frontend/src/pages/DifferentialProfilingPage.tsx), [IncidentMonitoringPanel.tsx](../frontend/src/components/IncidentMonitoringPanel.tsx), [AsyncAlertsPanel.tsx](../frontend/src/components/AsyncAlertsPanel.tsx), [useLiveTelemetry.ts](../frontend/src/hooks/useLiveTelemetry.ts), [ResourceCharts.tsx](../frontend/src/components/ResourceCharts.tsx)):**
   - Added one-click **Compare** handoff from Sessions & Snapshots -> Differential Profiling.
   - Added **Quick-Pick Python Process** dropdown to Watchdog target registration.
   - Surfaced configured `getApiBaseUrl()` / `getWsBaseUrl()` and `uvicorn` startup guidance inside offline error banners.
   - Added `SANDBOX TEST TOOL` badge next to `Simulate Loop Blocker` — and **fixed a real live-browser defect** where `blocking_duration_ms: 150` could finish inside the default `200 ms` probe sleep interval without crossing lag thresholds; updated to `280 ms` so simulated blockers trigger reliably.
   - Kept prior chart series visible with a `"Switching chart stream to PID ..."` banner in `useLiveTelemetry.ts` / `ResourceCharts.tsx` until the new PID's first telemetry frame arrives.

### Batch 3 — P2 Developer Polish
1. **Thread Diagnostics Triage & Copy ([ThreadDiagnosticsPanel.tsx](../frontend/src/components/ThreadDiagnosticsPanel.tsx)):** Sorted `active stack` threads ahead of stdlib `idle wait` threads, added activity badges, and added one-click **Copy Stack** (`"Copied Stack"` feedback).
2. **URL Query Reload Persistence & `cProfile` Notice ([App.tsx](../frontend/src/App.tsx), [FlamegraphPanel.tsx](../frontend/src/components/FlamegraphPanel.tsx)):** Synchronized top-level navigation (`?view=live|sessions|differential`) with browser history so refreshing on Sessions or Differential Profiling stays on the selected view (`OBS-01` resolved); added inline `On-demand cProfile adds tracing overhead while active` notice.
3. **One-Command Dev Launcher & Proxy Docs ([start_dev.ps1](../scripts/start_dev.ps1), [README.md](../README.md), [architecture.md](architecture.md)):** Added PowerShell dev launcher managing FastAPI + Vite startup/teardown and documented single-worker Nginx & Caddy TLS/WebSocket (`wss://`) proxy configuration.

---

## 2. Exact List of Modified and Added Files

### Modified Application & Test Files (36 files)
- `backend/app/api/routes/incidents.py`
- `backend/app/api/routes/sessions.py`
- `backend/app/core/exceptions.py`
- `backend/app/core/lifespan.py`
- `backend/app/models/schemas.py`
- `backend/app/profiler/async_profiler.py`
- `backend/app/profiler/differential.py`
- `backend/app/profiler/external_pid.py`
- `backend/app/profiler/report_html.py`
- `backend/app/profiler/resource_monitor.py`
- `backend/app/profiler/watchdog.py`
- `backend/app/storage/database.py`
- `backend/app/storage/repository.py`
- `backend/tests/test_async_profiler.py`
- `backend/tests/test_differential_profiling.py`
- `backend/tests/test_hung_process_and_incidents.py`
- `backend/tests/test_process_profiler.py`
- `backend/tests/test_storage_and_sessions.py`
- `backend/tests/test_thread_and_resource_profiler.py`
- `frontend/src/App.tsx`
- `frontend/src/__tests__/Dashboard.test.tsx`
- `frontend/src/__tests__/IncidentMonitoring.test.tsx`
- `frontend/src/__tests__/SessionsSnapshots.test.tsx`
- `frontend/src/components/AsyncAlertsPanel.tsx`
- `frontend/src/components/FlamegraphPanel.tsx`
- `frontend/src/components/IncidentMonitoringPanel.tsx`
- `frontend/src/components/MetricCards.tsx`
- `frontend/src/components/ProcessSelectorPanel.tsx`
- `frontend/src/components/ResourceCharts.tsx`
- `frontend/src/components/ThreadDiagnosticsPanel.tsx`
- `frontend/src/hooks/useLiveTelemetry.ts`
- `frontend/src/pages/DashboardPage.tsx`
- `frontend/src/pages/DifferentialProfilingPage.tsx`
- `frontend/src/pages/SessionsSnapshotsPage.tsx`
- `frontend/src/services/apiClient.ts`
- `frontend/src/types/telemetry.ts`

### Documentation, Config, Scripts & Evidence Updates (40 modified + 8 new = 48 total staged candidates)
- `.gitignore` (excludes `docs/phase8_evidence/screenshots/` locally so captured screenshots never expose workstation `cmdline_preview` paths)
- `README.md`, `docs/architecture.md`, `docs/DEVELOPMENT_LOG.md`
- `docs/PRODUCT_AUDIT.md`, `docs/PRODUCT_IMPROVEMENT_PLAN.md`
- `docs/PHASE8_IMPLEMENTATION_REPORT.md`, `docs/PHASE8_TEST_REPORT.md`
- `docs/phase8_evidence/phase8_benchmarks.json`, `docs/phase8_evidence/phase8_browser_verify.json` (`docs/phase8_evidence/screenshots/*.png` retained locally on disk and excluded via `.gitignore`)
- `frontend/src/components/OnboardingBanner.tsx`
- `scripts/start_dev.ps1`

---

## 3. Before / After UI Comparison Evidence

| Workflow / Area | Before (Baseline `6f92e5a`) | After (Phase 8) | Visual Improvement Delivered |
| :--- | :--- | :--- | :--- |
| **Live Dashboard & Onboarding** | [`01_live_monitoring_desktop.png`](../qa/evidence/screenshots/01_live_monitoring_desktop.png) | [`after_01_onboarding_and_live.png`](phase8_evidence/screenshots/after_01_onboarding_and_live.png) | Interactive quickstart guide (Mode A vs. Mode B), workflow jump buttons, `.venv` `LAUNCHER`/`WORKER` `ppid` context |
| **Thread Stack Triage** | [`04_threads_and_stacks.png`](../qa/evidence/screenshots/04_threads_and_stacks.png) | [`after_02_threads_active_sort.png`](phase8_evidence/screenshots/after_02_threads_active_sort.png) | `active stack` sorted above `idle wait` threads + one-click `Copy Stack` (`Copied Stack`) |
| **Async Blocker Alerts** | [`05_async_blockers_simulated.png`](../qa/evidence/screenshots/05_async_blockers_simulated.png) | [`after_03_async_sandbox_and_blockers.png`](phase8_evidence/screenshots/after_03_async_sandbox_and_blockers.png) | `SANDBOX TEST TOOL` badge, deterministic `280ms` blocker trigger, coroutine names in `Suspected:` tasks |
| **Incidents & Watchdog** | [`06_incidents_empty_state.png`](../qa/evidence/screenshots/06_incidents_empty_state.png) | [`after_04_incidents_quickpick.png`](phase8_evidence/screenshots/after_04_incidents_quickpick.png) | `Quick-Pick Python Process` selector + SQLite-persisted watch targets |
| **Sessions Summary & Export** | [`09_sessions_snapshots_detail.png`](../qa/evidence/screenshots/09_sessions_snapshots_detail.png) | [`after_05_sessions_summary_export.png`](phase8_evidence/screenshots/after_05_sessions_summary_export.png) & [`after_06_session_html_export.png`](phase8_evidence/screenshots/after_06_session_html_export.png) | Aggregated CPU/RSS/Lag KPI summary grid, JSON/HTML standalone session export, one-click `Compare` handoff |
| **Differential Findings** | [`10_differential_profiling.png`](../qa/evidence/screenshots/10_differential_profiling.png) | [`after_07_differential_handoff.png`](phase8_evidence/screenshots/after_07_differential_handoff.png) | Direct session handoff + `Likely cause:` attribution on regression findings + `?view=differential` URL sync |
| **Mobile Responsive (`390x844`)** | [`14_mobile_viewport_390x844.png`](../qa/evidence/screenshots/14_mobile_viewport_390x844.png) | [`after_08_mobile_responsive.png`](phase8_evidence/screenshots/after_08_mobile_responsive.png) | Dismissible banner state persisted across reload (`Show Quickstart Guide`), zero horizontal overflow across all 3 views |

---

## 4. Remaining Limitations & Deferred Roadmap (`P3`)

- **Out-of-process external stack sampling (`Python 3.14.2` without `py-spy`):** External PIDs provide verified OS resource metrics and Watchdog HTTP/PID liveness checks, but external stack traces require `py-spy` or Python 3.15 (`profiling.sampling`).
- **Overhead bounds:** Always-on `cProfile` (`+59.53%` deterministic ASGI throughput drop in Phase 8 benchmarks) and aggressive SQLite write intervals add substantial tracing/disk overhead; universal `< 2%` overhead is not claimed across active tracing modes.
- **Single-worker architecture & Deferred `P3`:** TachyonPulse targets a single ASGI worker (`--workers 1`) per monitored backend. Multi-worker Postgres/Prometheus exporters, Slack/PagerDuty incident webhooks, and remote containerized cloud TLS deployment remain deferred under `P3`.
