# TachyonPulse — Phase 8 Prioritized Product Improvement Plan (Stage 2)

**Created:** `2026-12-13`  
**Scope:** Targeted, non-breaking improvements grounded directly in [PRODUCT_AUDIT.md](PRODUCT_AUDIT.md) — **awaiting explicit user approval before Stage 3 implementation.**

---

## Summary Priority Matrix

| ID | Priority | Improvement | Core Customer Impact |
| :--- | :---: | :--- | :--- |
| **P0-1** | **P0** | Persist Watchdog `watch_targets` in SQLite | Prevents data loss of monitoring targets across backend restarts |
| **P0-2** | **P0** | Whitespace-trim validation & bound `ResourceMonitor._primed_pids` | Eliminates blank whitespace names and unbounded PID cache growth |
| **P0-3** | **P0** | Accurate first-sample external CPU warmup indicator / `ppid` discovery | Stops confusing 0.0% warmup reads & distinguishes Windows `.venv` stubs |
| **P1-1** | **P1** | Guided First-Time Onboarding Panel & Interactive Workflow Checklist | Cuts time-to-first-diagnosis for new developers without reading source code |
| **P1-2** | **P1** | Aggregated Session Summaries (`SessionDetailResponse`) & Session Export | Turns raw metric rows into instant CPU/RSS/lag/bottleneck summaries + exports |
| **P1-3** | **P1** | Actionable Bottleneck Cause Classification & Enriched Blocker Task Names | Explains *why* functions regressed and *which coroutine/line* stalled the loop |
| **P1-4** | **P1** | Process Quick-Pick in Watchdog + Direct Cross-Page Navigation (`Sessions -> Compare`) | Removes manual PID copying and integrates comparison workflows |
| **P1-5** | **P1** | Actionable Connection Error Hints, Sandbox Simulator Badge & PID-Switch Continuity | Clearer recovery instructions when offline and honest test-vs-live separation |
| **P2-1** | **P2** | Thread Stack Triage (App-Frame Highlighting & Copy Stack Trace) | Faster inspection of active worker threads vs idle runtime waits |
| **P2-2** | **P2** | URL Query Sync (`?view=`) & Active `cProfile` Overhead Disclosure Notice | Preserves top-level navigation context on refresh & sets honest overhead expectations |
| **P2-3** | **P2** | Local Quickstart Launcher & Deployment Configuration Guide | Simplifies two-terminal team onboarding and reverse-proxy `wss://` setup |
| **P3-1** | **P3** | Future Roadmap (Python 3.15+ Tachyon external sampler, OTLP/Slack, Docker CI) | Long-term multi-host & container production roadmap (out of Phase 8 scope) |

---

## Detailed Improvement Specifications

### P0 — Critical Durability, Boundary & Accuracy Issues

#### P0-1: Persist Watchdog Watch Targets in SQLite
- **Existing Behavior:** `HungProcessMonitor._targets` (`backend/app/profiler/watchdog.py`) stores registered watch targets solely in a Python `dict` in memory; `database.py` persists `incidents` and `snapshots` in SQLite, not targets.
- **Problem:** Restarting the TachyonPulse backend erases all registered watch targets silently, breaking ongoing monitoring and leaving historical `incidents` referencing unknown `target_id`s.
- **Proposed Solution:** Add a `watch_targets` SQLite table in `database.py` (`CREATE TABLE IF NOT EXISTS watch_targets ...`), add CRUD methods on `ProfilerRepository` (`upsert_watch_target`, `list_watch_targets`, `delete_watch_target`, `update_watch_target_state`), and load persisted targets into `HungProcessMonitor.start()` during lifespan startup without changing existing API schemas.
- **Files Affected:** `backend/app/storage/database.py`, `backend/app/storage/repository.py`, `backend/app/profiler/watchdog.py`.
- **Tests Required:** Restart/re-initialization test creating a watch target via API, closing & reopening `SQLiteDatabase` + `HungProcessMonitor`, and asserting target restoration and health checks continue working.
- **Expected Customer Benefit:** Monitoring configurations survive server restarts and upgrades reliably.

#### P0-2: Validate Non-Empty Stripped Names & Bound `ResourceMonitor._primed_pids`
- **Existing Behavior:** `SessionCreateRequest.name`, `SnapshotCreateRequest.label`, and `WatchTargetCreateRequest.name` allow `"   "` whitespace strings (`min_length=1` without trimming). `ResourceMonitor._primed_pids` uses an unbounded `set[int]`.
- **Problem:** Customers/API callers can accidentally create blank-looking `"   "` sessions/targets in UI tables; `_primed_pids` accumulates exited transient PIDs indefinitely.
- **Proposed Solution:** Add Pydantic `@field_validator(..., mode="before")` stripping & rejecting blank strings across those schemas (`422` validation error), and replace `_primed_pids` with a bounded `OrderedDict[int, None]` (`max 512`).
- **Files Affected:** `backend/app/models/schemas.py`, `backend/app/profiler/resource_monitor.py`.
- **Tests Required:** Validation tests submitting whitespace-only names (`422`), plus bounded `_primed_pids` eviction test when >512 PIDs are resolved.
- **Expected Customer Benefit:** Cleaner UI lists and guaranteed bounded collector memory under long-running workloads.

#### P0-3: Expose `ppid` / Windows `.venv` Launcher Hint & Clarify External CPU First-Sample Warmup
- **Existing Behavior:** `ExternalPidProfiler.list_python_processes()` omits `ppid`, making Windows venv wrapper stubs (`~4 MB`) look identical to child worker processes; `ResourceMonitor.collect()` reads `cpu_percent(interval=None)` immediately after priming a new PID (`0.0%` on first sample).
- **Problem:** Users selecting an external `.venv` process often click the dormant parent launcher PID (`0% CPU`, `4 MB` RSS) instead of the active child worker PID, and see `0.0%` CPU on initial external target connection.
- **Proposed Solution:** Add optional `ppid: int | None = None` to `ProcessSummary` (`external_pid.py`), flag likely launcher wrappers / show `ppid` badge in `ProcessSelectorPanel.tsx`, and document/annotate first-sample CPU warmup cleanly in `MetricCards.tsx` (without breaking schemas or sleeping synchronously!).
- **Files Affected:** `backend/app/models/schemas.py`, `backend/app/profiler/external_pid.py`, `frontend/src/types/telemetry.ts`, `frontend/src/components/ProcessSelectorPanel.tsx`, `frontend/src/components/MetricCards.tsx`.
- **Tests Required:** Process discovery schema/serialization check for `ppid` and frontend Vitest assertions for process hierarchy & card display.
- **Expected Customer Benefit:** Users immediately identify the real application worker PID on Windows/Linux process trees.

---

### P1 — Essential Customer Experience & Interpretability Features

#### P1-1: Guided First-Time Customer Onboarding & Empty-State Actions
- **Existing Behavior:** `DashboardPage.tsx` drops new users directly into telemetry panels with no quickstart instructions or guided workflow checklist.
- **Problem:** First-time Python developers are unsure whether TachyonPulse is profiling *their external service* or *itself*, why external stack traces say unavailable, or how to run a before/after regression comparison.
- **Proposed Solution:** Add a collapsible, dismissible **Quickstart & Onboarding Guide** component (`frontend/src/components/OnboardingBanner.tsx`, state persisted safely in `localStorage`) covering the 4 core workflows (1. Attach to local vs. external PID, 2. Start a session / capture `cProfile`, 3. Register a Watchdog health target, 4. Compare baseline vs. candidate sessions) with interactive jump buttons to each view/tab.
- **Files Affected:** `frontend/src/components/OnboardingBanner.tsx`, `frontend/src/pages/DashboardPage.tsx`.
- **Tests Required:** Vitest component test verifying onboarding visibility, workflow navigation buttons, and dismiss persistence.
- **Expected Customer Benefit:** Clear 60-second onboarding path directly inside the dashboard.

#### P1-2: Aggregated Profiling Session Summaries & Exportable Session Reports
- **Existing Behavior:** `GET /api/v1/sessions/{session_id}` returns `session`, raw `recent_metrics`, and `snapshots`; `SessionsSnapshotsPage.tsx` shows only raw sample rows without min/avg/max/peak summary cards or report export.
- **Problem:** Engineers reviewing a historical 30-minute profiling session must manually scan dozens of raw timestamped rows to determine peak RSS, average CPU, max event-loop lag, or blocker counts, and cannot export a standalone session report.
- **Proposed Solution:** Compute optional additive `summary: SessionMetricSummary | None = None` inside `get_session_detail` (reusing shared summary helper refactored out of `differential.py` without code duplication!), add `GET /api/v1/sessions/{session_id}/export?format=json|html` (reusing `report_html.py` escaping), and render a rich **Session Performance Summary** card + **Export Summary (JSON/HTML)** links in `SessionsSnapshotsPage.tsx`.
- **Files Affected:** `backend/app/profiler/differential.py` (extract reusable `compute_session_summary`), `backend/app/models/schemas.py`, `backend/app/api/routes/sessions.py`, `backend/app/profiler/report_html.py`, `frontend/src/types/telemetry.ts`, `frontend/src/services/apiClient.ts`, `frontend/src/pages/SessionsSnapshotsPage.tsx`.
- **Tests Required:** Backend tests for `SessionDetailResponse.summary` accuracy and `/sessions/{id}/export` JSON/HTML + XSS safety; Vitest test for Session Summary card & export links.
- **Expected Customer Benefit:** Immediate, exportable executive summary of any single historical profiling run.

#### P1-3: Actionable Bottleneck Explanations & Enriched Event-Loop Blocker Diagnostics
- **Existing Behavior:** `AsyncBlockerEvent.suspected_tasks` logs `Task-34` without coroutine context; `RegressionFinding.description` states raw numbers without root-cause interpretation.
- **Problem:** Developers see *"Task-19"* or *"cumulative time +210 ms"* without knowing whether the bottleneck is synchronous loop blocking, CPU self-time saturation, or call-count amplification.
- **Proposed Solution:** Enrich `suspected_tasks` formatting in `AsyncProfiler` to include coroutine name (`f"{t.name} ({t.coro_name})"`), and enhance `DifferentialProfiler` findings with concise classification hints (e.g., *CPU-bound hotspot* when self-time drives cumulative growth, *Downstream I/O / wait stall* when cumulative grows while self stays flat, *Call amplification* when total calls increased >25%). Keep schema backwards-compatible!
- **Files Affected:** `backend/app/profiler/async_profiler.py`, `backend/app/profiler/differential.py`.
- **Tests Required:** Unit assertions checking `suspected_tasks` includes coroutine name and `RegressionFinding.description` includes root-cause attribution across self-time vs. call-count vs. downstream cases.
- **Expected Customer Benefit:** Faster root-cause triage directly from blocker alerts and comparison findings.

#### P1-4: Cross-View Session Comparison Handoff & Watchdog Process Quick-Pick
- **Existing Behavior:** Comparing a historical session requires manually copying its UUID or selecting from dropdowns after navigating to **Differential Profiling**; adding a watchdog target requires typing PIDs manually.
- **Problem:** Breaks developer flow when moving from inspection to action.
- **Proposed Solution:** Pass an optional `onCompareSession(sessionId)` callback from `App.tsx` between `SessionsSnapshotsPage.tsx` and `DifferentialProfilingPage.tsx` (pre-selecting baseline/comparison cleanly), and pass discovered `processes` into `IncidentMonitoringPanel.tsx` as a convenient quick-fill selector for PID/name.
- **Files Affected:** `frontend/src/App.tsx`, `frontend/src/pages/SessionsSnapshotsPage.tsx`, `frontend/src/pages/DifferentialProfilingPage.tsx`, `frontend/src/pages/DashboardPage.tsx`, `frontend/src/components/IncidentMonitoringPanel.tsx`.
- **Tests Required:** Vitest tests for quick-pick PID fill in Incidents and `"Compare Session"` handoff from `SessionsSnapshotsPage` to `DifferentialProfilingPage`.
- **Expected Customer Benefit:** Zero manual copy-pasting of session IDs or PIDs across pages.

#### P1-5: Actionable Connection Errors, Simulator Separation & PID-Switch Continuity
- **Existing Behavior:** Backend disconnect error omits URL/startup hint; `useLiveTelemetry.ts` clears charts on PID change without an explicit transition indicator; `AsyncAlertsPanel.tsx` mixes `"Simulate Loop Blocker"` beside production controls.
- **Problem:** Offline setups confuse users as to which host/port failed, and synthetic simulator buttons look like production controls.
- **Proposed Solution:** Display configured `getApiBaseUrl()` / `getWsBaseUrl()` and troubleshooting check (`uvicorn app.main:app --host 127.0.0.1 --port 8000`) in `DashboardPage.tsx` error banners, mark `"Simulate Loop Blocker"` under a `"Test Simulator"` section label noting its effect on the server process, and show a clean PID-transition status indicator while new telemetry samples stream in.
- **Files Affected:** `frontend/src/pages/DashboardPage.tsx`, `frontend/src/components/AsyncAlertsPanel.tsx`, `frontend/src/components/ResourceCharts.tsx`.
- **Tests Required:** Vitest tests asserting error banners display configured API/WS URL guidance and simulator controls render explicit test-sandbox disclosure.
- **Expected Customer Benefit:** Eliminates confusion between test-simulated events vs. real anomalies and speeds up local setup debugging.

---

### P2 — Product Polish & Developer Ergonomics

#### P2-1: Thread Triage Ordering & One-Click Copy Stack Trace
- **Existing Behavior:** `ThreadDiagnosticsPanel.tsx` lists threads unsorted without differentiating active vs. idle wait stacks and has no copy button.
- **Proposed Solution:** Sort threads with captured application frames ahead of idle threads, badge threads waiting inside stdlib event loops/locks (`idle wait` vs `active stack`), and add a compact **"Copy Stack"** button on expanded dumps.
- **Files Affected:** `frontend/src/components/ThreadDiagnosticsPanel.tsx`.
- **Tests Required:** Vitest component test checking sorting, status badges, and clipboard copy handler.
- **Expected Customer Benefit:** Immediate visual triage of hung or busy Python threads.

#### P2-2: URL Query View Sync & Honest `cProfile` Overhead Disclosure
- **Existing Behavior:** Refreshing on sub-views resets to Live Monitoring (`OBS-01`); `FlamegraphPanel.tsx` does not warn users before triggering `cProfile`.
- **Proposed Solution:** Sync top-level tab with `?view=live|sessions|differential` via `window.history.replaceState` cleanly when explicitly clicked (isolated safely so Vitest tests don't leak across cases), and add a concise `"Active CPU tracing adds overhead while running"` notice next to `cProfile` Capture controls.
- **Files Affected:** `frontend/src/App.tsx`, `frontend/src/components/FlamegraphPanel.tsx`.
- **Tests Required:** Vitest test verifying URL query sync behavior & cleanup + overhead disclosure text.
- **Expected Customer Benefit:** Preserves active page across reloads and ensures transparent production profiling choices.

#### P2-3: Local Quickstart Script & Reverse-Proxy `wss://` Deployment Documentation
- **Existing Behavior:** Requires manual setup steps across two terminals (`README.md`) with no Nginx/Caddy `wss://` proxy reference.
- **Proposed Solution:** Add an ergonomic PowerShell local dev launcher (`scripts/start_dev.ps1`) and update `README.md` + `docs/architecture.md` with clear production deployment notes (single-worker vs. multi-worker constraints, `uvicorn --proxy-headers`, Nginx `wss://` WebSocket upgrade config, and telemetry interval sizing for low overhead).
- **Files Affected:** `scripts/start_dev.ps1`, `README.md`, `backend/README.md`, `docs/architecture.md`.
- **Tests Required:** PowerShell syntax parse validation + documentation link verification in Stage 5.
- **Expected Customer Benefit:** One-command local startup and clear production deployment path.

---

### P3 — Future Roadmap (Deferred Past Phase 8)
- **Python 3.15+ Out-of-Process `profiling.sampling` Adapter Verification:** Implement live integration tests once CPython 3.15 runtime is installed.
- **Multi-Worker / Fleet Aggregation & Retention Policies:** Distributed SQLite/Postgres adapter for multi-instance Uvicorn deployments.
- **Prometheus `/metrics` / OTLP Exporter & Incident Webhooks:** Alert routing to Slack/PagerDuty/email when watchdog incidents stay unrecovered.
- **Docker Compose & Staging CI Deployment Pipeline:** Automated containerized deployment to unblock `CLEAN-04` remote TLS/WSS testing.

---

**Stage 1 & Stage 2 Complete.** Ready for your review — please confirm approval to proceed with **Stage 3 implementation** (all P0 + P1 + targeted P2 improvements).
