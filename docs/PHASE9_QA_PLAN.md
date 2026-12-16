# TachyonPulse — Phase 9 Comprehensive Real-World Customer QA Plan & Inventory

- **Date:** `2026-12-14`
- **Target Repository Commit:** `f421cb5` (`main` — Phase 8 complete)
- **Isolated QA Workspace:** [`qa/phase9/`](../qa/phase9/) (`ports`: backend `19000`/`19001`, frontend dev `19173`, production preview `19417`, external workload `19050`, demo app `19060`)
- **Existing Baseline Preservation Guarantee:** All original artifacts under `qa/evidence/`, `qa/reports/`, and `qa/tests/` remain unmodified.

---

## Stage 1 — Complete Product Discovery & Test Inventory

### 1.1 Frontend Views, URL Sync & Components (`frontend/src/`)
| Surface / Module | Route / State | Core Customer Interactions & Edge Cases |
| :--- | :--- | :--- |
| **App Shell (`App.tsx`)** | `/?view=live\|sessions\|differential` | Top navbar view switching, `?view=` URL persistence across browser reloads, `popstate` support, `React.lazy` fallback suspense, persistent WebSocket mount while browsing secondary views. |
| **StatusHeader (`StatusHeader.tsx`)** | Live header | Live WebSocket connection pill (`Connected` / `Reconnecting (#N)` / `Paused` / `Error`), `Last Updated` timestamp, backend uptime, target PID indicator, `1s` / `2s` / `5s` cadence selector (`set_interval`), `Pause` / `Resume` / `Reconnect` controls. |
| **OnboardingBanner (`OnboardingBanner.tsx`)** | Top of Dashboard | Mode A (In-Process Runtime) vs. Mode B (External PID) explanation, 4 workflow quick-jump links (`Flamegraph`, `Watchdog`, `Sessions`, `Differential`), `Dismiss` / `Show Quickstart Guide` persisted in `localStorage`. |
| **MetricCards (`MetricCards.tsx`)** | Live KPI row | Process/Host CPU (`Warming up` baseline badge vs. live `%`), Process RSS & Host RAM %, Active OS/Python Threads + FDs/Handles + Uptime, Event-Loop Lag (or `In-Process Only` on external PIDs), SQLite WAL badge + WS client count + collection overhead ms. |
| **ProcessSelectorPanel (`ProcessSelectorPanel.tsx`)** | Left sidebar | Process list refresh, text search (PID/name/cmdline), filter pills (`All`, `Accessible`, `Local Runtime`), `IN-PROCESS` / `LAUNCHER` (`ppid` stub hint) / `WORKER` (`Child of PID ...`) / `EXTERNAL` / `DENIED` badges, clicking to switch WS target PID. |
| **CapabilitiesNotice (`CapabilitiesNotice.tsx`)** | Left sidebar | Live interpreter runtime, OS/architecture, SQLite version, `psutil`, Tachyon `profiling.sampling`, `py-spy`, `sys.remote_exec` limitation disclosures. |
| **ResourceCharts (`ResourceCharts.tsx`)** | `overview` tab | CPU Utilization area chart, Memory Footprint chart, Event-Loop Lag & Active Threads/Tasks chart, PID-switch transition banner (`Switching chart stream to PID ...`), empty/waiting state. |
| **FlamegraphPanel (`FlamegraphPanel.tsx`)** | `overview` & `flamegraph` | Live thread-stack vs. on-demand `cProfile` toggle, duration (`0.5s`/`1.0s`/`2.0s`), `Capture` trigger, `cProfile` overhead notice, search highlighting, D3 zoom + `Reset Zoom`, honest external-PID unavailability panel. |
| **ThreadDiagnosticsPanel (`ThreadDiagnosticsPanel.tsx`)** | `overview` & `threads` | Thread search filter, `active stack` sorted ahead of `idle wait` threads, collapsible stack traces, one-click `Copy Stack` (`Copied Stack`), external-PID unavailability disclosure. |
| **AsyncAlertsPanel (`AsyncAlertsPanel.tsx`)** | `overview` & `async` | Lag threshold input + `Set Threshold`, `SANDBOX TEST TOOL` badge + `Simulate Loop Blocker`, live blocker events with coroutine names (`coro_name @ file:line`), asyncio tasks table filter (`all`/`pending`/`done`/`failed`) with exception surface. |
| **IncidentMonitoringPanel (`IncidentMonitoringPanel.tsx`)** | `incidents` tab | `Quick-Pick Python Process` selector, Add Watch Target form (`name`, `pid`, `health_url`, `timeout_ms`, `cooldown_sec`), target health check `Check Now`, target deletion, incident status filter/search, manual lifecycle transition (`detected`->`investigating`->`recovered`), snapshot inspector + JSON/HTML exports + unavailable external capability disclosure. |
| **SessionsSnapshotsPage (`SessionsSnapshotsPage.tsx`)** | `?view=sessions` | Start/Stop profiling session, Capture manual snapshot, session status/search filters, **Session Performance Summary** KPI cards, `Session JSON` / `Session HTML` exports, metric timeline type filter, `Compare` / `Compare Session` cross-page handoff, snapshot detail inspector + `Raw JSON` toggle + snapshot JSON/HTML export. |
| **DifferentialProfilingPage (`DifferentialProfilingPage.tsx`)** | `?view=differential` | Pre-selected baseline/comparison handoff, inline `Record Session + cProfile`, threshold overrides, `Compare`, comparison history sidebar, compatibility notices, side-by-side KPI deltas, findings with root-cause attribution (`cpu_self_time`, `call_amplification`, `downstream_wait`), interactive D3 Differential Flamegraph, function table filter/search, `Download HTML Report`. |

---

### 1.2 Backend REST & WebSocket Endpoints (`backend/app/api/routes/`)
| Group | Endpoint | Methods | Purpose & Failure Boundaries |
| :--- | :--- | :--- | :--- |
| **Health & Capabilities** | `/health`, `/api/v1/health` | `GET` | Service status (`ok`/`degraded`), DB ping, WAL flag, async profiler state, uptime. |
| | `/api/v1/capabilities` | `GET` | Python `3.14.2`, OS, `psutil`, Tachyon/py-spy probe results, limitations list. |
| **Process Discovery** | `/api/v1/processes` | `GET` | Bounded Python process discovery (`limit` 1..500, `include_inaccessible`, `ppid`). |
| | `/api/v1/processes/{pid}` | `GET` | PID validation (`400 invalid_pid`, `404 process_not_found`, `403 process_access_denied`), metadata + sampling support. |
| | `/api/v1/processes/{pid}/stack-samples` | `POST` | Stack capture for self (`200`) or `501 unsupported_external_attachment` on Python 3.14 without `py-spy`. |
| **Profilers** | `/api/v1/profiler/async`, `/async/config`, `/async/simulate` | `GET`, `POST` | Coroutine/lag snapshot, threshold/interval bounds (`422`), controlled blocking simulator. |
| | `/api/v1/profiler/threads`, `/resources`, `/cprofile` | `GET`, `POST` | Live thread dumps, `psutil` resources (`cpu_warmup`), bounded `cProfile` (`0.05s..10s`). |
| **Sessions & Snapshots** | `/api/v1/sessions`, `/sessions/{id}`, `/sessions/{id}/stop`, `/sessions/{id}/metrics`, `/sessions/{id}/export` | `GET`, `POST` | Whitespace-trimmed session lifecycle (`422` blank, `404` missing), aggregated `summary`, JSON/HTML download (`format=json\|html`, `422` invalid format). |
| | `/api/v1/snapshots`, `/snapshots/{id}`, `/snapshots/{id}/export` | `GET`, `POST` | Manual/diagnostic snapshots, standalone JSON/HTML download (`html.escape` XSS safe). |
| **Differential Profiling** | `/api/v1/comparisons`, `/comparisons/{id}`, `/comparisons/{id}/report` | `GET`, `POST` | Compare sessions, thresholds, findings + root causes, D3 diff flamegraph, standalone HTML download. |
| **Watchdog & Incidents** | `/api/v1/incidents/targets`, `/targets/{id}`, `/targets/{id}/check` | `GET`, `POST`, `DELETE` | SQLite-persisted watch targets across restarts, scheme-validated (`http`/`https`, `follow_redirects=False`), immediate check. |
| | `/api/v1/incidents`, `/incidents/{id}`, `/incidents/{id}/status` | `GET`, `POST` | Incident listing/filtering, linked snapshot detail, lifecycle state updates. |
| **Live Telemetry WS** | `/api/v1/ws/metrics` | `WS` | Live frame push (`500ms..10000ms`), client controls (`set_pid`, `set_interval`, `ping`), `8192`-char frame limit, multi-client coalescing, graceful server shutdown. |

---

### 1.3 SQLite Schema Entities & Relationships (`backend/app/storage/database.py`)
1. `profiling_sessions` (`id` PK, `target_pid`, `status`, `sample_interval_ms`, timestamps, `notes`)
2. `telemetry_metrics` (`id` PK, `session_id` FK -> `profiling_sessions(id) ON DELETE CASCADE`, `metric_type`, CPU/RSS/lag/thread columns, `payload_json`)
3. `snapshots` (`id` PK, `session_id` FK -> `profiling_sessions(id) ON DELETE SET NULL`, `snapshot_type`, `metadata_json`, `payload_json`)
4. `session_comparisons` (`id` PK, `baseline_session_id` & `comparison_session_id` FKs -> `profiling_sessions(id) ON DELETE CASCADE`, `result_json`)
5. `incidents` (`id` PK, `target_id`, `status`, `severity`, `failure_kind`, `snapshot_id` FK -> `snapshots(id) ON DELETE SET NULL`, `occurrence_count`, `capabilities_json`, `details_json`)
6. `watch_targets` (`id` PK, `enabled`, `pid`, `health_url`, `active_incident_id` FK -> `incidents(id) ON DELETE SET NULL`, probe status/latency/timestamps)

---

### 1.4 Campaign Stage Mapping (Stages 2–12)
- **Stage 2 — First-Time Customer Journey:** Clean DB/env boot, frontend load, WS live check, onboarding Mode A/B + jump + dismiss/restore, all view navigations + browser reloads, empty states, desktop (`1440x900`), tablet (`768x1024`), mobile (`390x844`).
- **Stage 3 — Complete Feature Matrix:** Process discovery (`ppid`, `.venv` stub/worker hints, external monitoring), async blockers + coroutine names, threads sorting + `Copy Stack`, flamegraph zoom/search/`cProfile` warning, sessions + summaries + exports + compare handoff + watchdog quick-pick + differential root-cause findings.
- **Stage 4 — Negative & Edge-Case Suite:** Empty/whitespace/oversized strings (`>120`/`>160`/`>1000` chars), malformed JSON, missing fields, wrong types, negative/0/nonexistent PIDs, duplicate stops/comparisons, unavailable processes, SQLite contention (`busy_timeout`), backend restart mid-session, multi-tab concurrency, WS invalid/oversized frames, invalid export formats, empty/large datasets (`500+` metrics).
- **Stage 5 — Failure & Recovery:** Controlled backend shutdown & restart on shared SQLite DB, offline UI guidance citing configured URLs, WS reconnect, watchdog target restoration, crash detection (`process_crashed`), incident recovery, export fetch after recovery, browser reload during active session.
- **Stage 6 — Security Audit:** Auth/authz boundary verification (explicitly documenting unauthenticated local tool access scope!), CORS strict origin enforcement, XSS injection across session/snapshot/comparison/target names (`<script>`, `<img onerror>`, SVG), SQL injection (`' OR '1'='1; DROP TABLE ...`) in search/IDs/inputs, path traversal (`../../etc/passwd`) in IDs, oversized JSON/WS payloads, WS cross-origin probe (`Origin: https://evil.example`), error response stack-trace scan, secret/gitignore hygiene.
- **Stage 7 — Gradual Load & Stability Benchmarking:** Automated HTTP/WS concurrency tiers (`5`, `20`, `50`, `100` concurrent simulated users) + continuous multi-phase stability soak (measuring RPS, `avg`/`p50`/`p95`/`p99`, error rate, CPU, RSS, SQLite file + WAL growth, WS stability, profiling overhead) alongside clear documentation of interactive wall-clock bounds (`30–60 min` soak explicitly classified if shortened).
- **Stage 8 — Cross-Browser & Responsive Audit:** Execute across installed **Google Chrome (`158`)** and **Microsoft Edge (`158`)**, desktop/tablet/mobile viewports; probe & honestly mark **Firefox** / **WebKit** availability (`BLOCKED` if binaries absent).
- **Stage 9–11 — Automated Suites, Defect Remediation & Customer Demo:** Full `pytest`, `Vitest`, `npm run build`, and end-to-end real customer workflow demonstration (spawned controlled workload app -> live monitor -> inject bottleneck -> detect incident & snapshot -> inspect thread/task stack -> deploy fix -> compare sessions -> verify recovery -> export reports).
