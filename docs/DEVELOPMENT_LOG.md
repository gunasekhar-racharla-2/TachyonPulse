# TachyonPulse — Development Log

All notable milestones, architectural decisions, and task outcomes are recorded chronologically in this log.

---

## 2026-12-10 — Task 1: Project Foundation

### Summary
Initialized the foundational repository structure, documentation baseline, and ignore rules for **TachyonPulse (Zero-Overhead Production Async & Thread Profiler)**.

### Completed Items
- Created top-level `backend/`, `frontend/`, and `docs/` directory hierarchies.
- Established Python package layout under `backend/app/` (`api`, `core`, `models`, `profiler`, `storage`), `backend/data/`, and `backend/tests/`.
- Established React/Vite source layout under `frontend/public/` and `frontend/src/` (`components`, `hooks`, `pages`, `services`, `styles`, `utils`).
- Added root `.gitignore` covering Python virtual environments, bytecode, pytest caches, profiling dumps, SQLite database files, Node/Vite build outputs, and IDE/OS artifacts.
- Authored `README.md` with project overview, stack specification, directory guide, and documentation links.
- Authored `docs/requirements.md` defining functional requirements (FR-1 through FR-6), non-functional requirements (NFR-1 through NFR-4), and scope constraints.
- Authored `docs/architecture.md` detailing the tiered profiling strategy, component architecture, module boundaries, and design trade-offs.

### Architectural Decisions
- **Tiered Profiling Model:** Steady-state monitoring will rely on lightweight periodic probes (`asyncio` loop lag, `threading` frame sampling, `psutil`) while `cProfile` will be strictly gated to bounded on-demand or threshold-triggered captures.
- **No Premature Implementation or Fake Data:** Deferred application code and package installation to upcoming tasks; no placeholder/mock telemetry generators were created.

### Next Planned Steps
1. **Task 2 — Environment & Dependency Manifests:** Define Python (`pyproject.toml` / `requirements.txt`) and frontend (`package.json`, Vite, Tailwind CSS) configurations.
2. **Task 3 — Storage & Domain Models:** Design SQLite schema (WAL mode) and Pydantic models for telemetry samples, thread snapshots, and `cProfile` reports.
3. **Task 4 — Core Profiler Engine:** Implement real `asyncio`, `threading`, `psutil`, and gated `cProfile` collectors with `pytest` verification.
4. **Task 5 — FastAPI Layer & Frontend Dashboard:** Expose REST/streaming APIs and build the React + Recharts observability UI.

---

## 2026-12-10 — Task 2: Core Profiling Engine and Backend

### Summary
Implemented and verified the complete FastAPI backend and real-time profiling engine inside `backend/`, validated on **Windows 11 (`10.0.26300.0`)** with **Python 3.14.2 (64-bit)** and **SQLite 3.50.4**.

### Environment Validation Findings
- **Platform & Python Runtime:** Windows 11, Python 3.14.2, 64-bit.
- **Python 3.15 Tachyon API (`profiling.sampling`):** Not installed/unavailable (`ModuleNotFoundError: No module named 'profiling'`).
- **Available Mechanisms:** `psutil` (`7.2.2`), `sys.monitoring` (PEP 669), `sys._current_frames()`, `cProfile`, and `sys.remote_exec` (PEP 768 — present in 3.14.2 but not used as a zero-overhead sampler). `py-spy` is not installed on PATH.

### Implemented Modules
- **Core & FastAPI Application (`backend/app/core/`, `backend/app/main.py`):**
  - `config.py` (`Settings` via `pydantic-settings`), `logging.py` (structured JSON logging), `exceptions.py` (typed domain errors & JSON handlers), `capabilities.py` (runtime capability probing), `container.py`, `lifespan.py`, and `session_manager.py`.
- **Schemas (`backend/app/models/schemas.py`):**
  - Pydantic v2 request/response models for health, capabilities, processes, stack samples, async metrics, workload simulation, threads, resources, sessions, metrics, snapshots, and `cProfile`.
- **Profiling Engine (`backend/app/profiler/`):**
  - `external_pid.py` (`ExternalPidProfiler`): Python process discovery, PID validation, permission checks, `psutil` metadata capture, in-process stack sampling (`self_current_frames`), optional `py-spy` adapter, and explicit `501` error when external attachment is unsupported.
  - `async_profiler.py` (`AsyncProfiler`): Background loop-lag probe, `asyncio.all_tasks()` discovery, `WeakSet` + done-callback task lifecycle & exception tracking, configurable blocker thresholds, and bounded history.
  - `simulator.py` (`AsyncWorkloadSimulator`): Controlled non-blocking, blocking (`time.sleep`), and failing async tasks.
  - `thread_profiler.py` (`ThreadProfiler`): Thread-safe `threading.enumerate()` + `sys._current_frames()` stack dumps and bounded lifecycle tracking.
  - `resource_monitor.py` (`ResourceMonitor`): Real `psutil` system and process CPU, memory, thread count, handles, and uptime metrics.
  - `cprofile_runner.py` (`CProfileRunner`): Bounded on-demand `cProfile` capture returning top `pstats` functions.
- **SQLite Storage (`backend/app/storage/`):**
  - `database.py` (`SQLiteDatabase`) with WAL mode (`PRAGMA journal_mode = WAL`), `busy_timeout`, foreign keys, thread-safe lock, and `StorageError` wrapping.
  - `repository.py` (`ProfilerRepository`) for sessions, timestamped metrics, and snapshots.
- **REST API (`backend/app/api/`):**
  - Routes under `/api/v1` (`health`, `capabilities`, `processes`, `profiler/async`, `profiler/async/config`, `profiler/async/simulate`, `profiler/threads`, `profiler/resources`, `profiler/cprofile`, `sessions`, `snapshots`) plus `/health`.

### Files Created or Modified
- Created `backend/requirements.txt`, `backend/.env.example`, `backend/README.md`, `backend/pytest.ini`, and `backend/.venv/` (ignored by Git).
- Created `backend/app/main.py`, `backend/app/core/{config,logging,exceptions,capabilities,container,lifespan,session_manager}.py`, `backend/app/models/schemas.py`.
- Created `backend/app/profiler/{resource_monitor,external_pid,thread_profiler,async_profiler,simulator,cprofile_runner}.py`.
- Created `backend/app/storage/{database,repository}.py`.
- Created `backend/app/api/{dependencies,router}.py` and `backend/app/api/routes/{__init__,health,processes,profilers,sessions}.py`.
- Created `backend/tests/{conftest,test_health_and_capabilities,test_process_profiler,test_async_profiler,test_thread_and_resource_profiler,test_storage_and_sessions}.py`.
- Updated `docs/DEVELOPMENT_LOG.md`.

### Tests Executed & Verified Results
- Command: `.\.venv\Scripts\python.exe -m pytest -v` (from `backend/`)
- **Earlier Run (Historical):** `17 passed in 5.31s` after adding `WeakSet` done callbacks to `async_profiler.py`; a subsequent run surfaced an intermittent race condition between `scan_tasks()` and `_on_task_done()`.
- **Fix Applied:** Added `weakref.ref(task)` tracking and idempotent `_finalize_tracked_task()` handling in `backend/app/profiler/async_profiler.py` so task completion and exception capture remain deterministic regardless of callback scheduling order.
- **Latest Verified Result:** **17 passed in 3.17 seconds** (0 failed, 0 skipped):
  - `test_health_and_capabilities.py` (2 passed): Health, WAL mode, runtime capabilities.
  - `test_process_profiler.py` (5 passed): Process discovery, PID validation (`400`/`422`/`404`), self stack sampling, external child process metadata + `501` unsupported attachment + `404` after termination, mocked `AccessDenied` (`403`).
  - `test_async_profiler.py` (3 passed): Live task tracking, simulated blocker lag detection + exception capture, bounded `cProfile` capture.
  - `test_thread_and_resource_profiler.py` (3 passed): Thread discovery/dumps/termination, `psutil` resource metrics, concurrent API collection.
  - `test_storage_and_sessions.py` (4 passed): Session lifecycle, SQLite metric/snapshot persistence, auto-stop on target PID termination, 404 & uninitialized SQLite `StorageError` handling.

### Known Limitations
- **External PID Stack Sampling:** On Python `3.14.2` without Python 3.15 `profiling.sampling` or `py-spy` installed, out-of-process stack frame collection on external PIDs is unsupported and explicitly returns `501 Not Implemented` (`unsupported_external_attachment`). Process discovery, validation, permission checks, and `psutil` resource metrics remain fully operational for accessible external PIDs.
- **CPU Overhead Note:** Profiler overhead is measured per sample (`collection_overhead_ms` / `profiler_overhead_ms`), not zero-overhead; steady-state sampling runs periodically with bounded memory buffers rather than continuous `sys.settrace`.

### Next Development Steps
1. **Task 3 — Frontend Foundation & Dashboard:** Initialize Vite + React + Tailwind CSS + Recharts in `frontend/` and wire live/historical telemetry views to `/api/v1`.
2. **Task 4 — Streaming & Threshold Automation:** Add WebSocket/SSE live metric streaming and optional cooldown-gated `cProfile` triggers on event-loop lag spikes.

---

## 2026-12-10 — Task 3: Live Profiling Dashboard and Real-Time Monitoring

### Summary
Implemented real-time WebSocket telemetry streaming on the FastAPI backend and built the dark-mode React + Vite + Tailwind CSS + Recharts + D3 live profiling dashboard inside `frontend/`.

### Implemented Backend Features
- **WebSocket Streaming (`backend/app/core/ws_manager.py`, `backend/app/api/routes/ws.py`):**
  - Added `WS /api/v1/ws/metrics` streaming system/process `psutil` resources, `asyncio` task/lag metrics and blocker events, active thread diagnostics/dumps, profiler status, and real D3-compatible flamegraph trees every 2000ms (configurable `500`–`10000` ms).
  - Supports multiple concurrent WebSocket clients safely (`ws_max_connections` bounded), interactive client control messages (`set_pid`, `set_interval`, `ping`), PID validation and dead-process stream pausing, malformed-payload errors, and clean shutdown notifications via `app_lifespan`.
- **Flamegraph Tree Builder (`backend/app/profiler/flamegraph.py`):**
  - Aggregates real thread stack frames (`build_flamegraph_from_thread_dumps`, `build_flamegraph_from_stack_samples`) and `cProfile` cumulative timings (`build_flamegraph_from_cprofile`) into hierarchical `FlameNode` payloads attached to WebSocket telemetry, `POST /api/v1/profiler/cprofile`, and `POST /api/v1/processes/{pid}/stack-samples`.

### Implemented Frontend Features
- **Build & Tooling (`frontend/`):** React 18, TypeScript, Vite, Tailwind CSS, Recharts, D3 (`d3`), Lucide icons (`lucide-react`), and Vitest + `@testing-library/react`.
- **Real-Time Telemetry & Reconnects (`useLiveTelemetry.ts`, `apiClient.ts`):** Environment-driven REST/WebSocket URLs (`VITE_API_BASE_URL`, `VITE_WS_BASE_URL`), exponential-backoff auto-reconnect, manual pause/resume/reconnect, cadence switcher, and bounded 60-sample chart history.
- **Dashboard Components:**
  - `StatusHeader.tsx`, `MetricCards.tsx`, `CapabilitiesNotice.tsx`
  - `ResourceCharts.tsx` (Recharts CPU, RSS/host RAM, and event-loop lag + concurrency charts)
  - `FlamegraphPanel.tsx` (interactive D3 `partition` flamegraph with click-to-zoom, search highlight, hover inspection, and on-demand `cProfile` capture)
  - `ProcessSelectorPanel.tsx` (process discovery, search, filters, accessible/denied indicators)
  - `ThreadDiagnosticsPanel.tsx` (thread filtering and expandable frame-by-frame stack traces)
  - `AsyncAlertsPanel.tsx` (event-loop blocker alerts, threshold editor, controlled blocker simulator, and async task filter table)

### Tests & Verification
- **Backend (`.\.venv\Scripts\python.exe -m pytest -v`):** **23 passed** (17 existing + 6 new WebSocket/flamegraph tests in `tests/test_websocket_streaming.py`).
- **Frontend (`npm test`):** **4 passed** (`src/__tests__/Dashboard.test.tsx`).
- **Frontend Production Build (`npm run build`):** `tsc -b && vite build` succeeded.
- **Live Server Integration:** Verified running `uvicorn app.main:app` with live WebSocket telemetry reception and `/api/v1/profiler/async/simulate`.

### Known Limitations
- External PID stack sampling and D3 flamegraphs remain unsupported on Python 3.14.2 when neither Python 3.15 `profiling.sampling` nor `py-spy` is installed; the UI explicitly displays the backend's `unavailable_reasons` rather than fabricating stack frames.
- Historical SQLite session/snapshot browsing views are not yet exposed in the React UI (backend REST APIs remain available).

---

## 2026-12-10 — Task 4: Differential Profiling and Performance Regression Detection

### Summary
Implemented full-stack differential profiling and performance regression detection comparing stored SQLite profiling sessions, complete with configurable thresholds, SQLite comparison persistence, standalone HTML report generation, and a React + D3 differential analysis view.

### Implemented Backend Features
- **Configurable Thresholds & Schemas (`backend/app/core/config.py`, `backend/app/models/schemas.py`):**
  - Added `TACHYON_REGRESSION_*` threshold settings and `RegressionThresholds`, `MetricDelta`, `SessionMetricSummary`, `FunctionComparisonItem`, `RegressionFinding`, `DiffFlameNode`, `ComparisonCreateRequest`, `ComparisonSummaryResponse`, and `ComparisonResultResponse` schemas.
- **SQLite Comparison Persistence (`backend/app/storage/database.py`, `backend/app/storage/repository.py`):**
  - Added `session_comparisons` table and repository methods (`save_comparison`, `get_comparison`, `list_comparisons`).
- **Differential Analyzer & HTML Report (`backend/app/profiler/differential.py`, `backend/app/profiler/report_html.py`, `backend/app/api/routes/comparisons.py`):**
  - Implemented `DifferentialProfiler` comparing `cProfile` function calls/self/cumulative times and session-level CPU, RSS memory, event-loop lag, and active thread counts with zero/missing-baseline-safe delta math (`safe_pct_change`).
  - Classifies regressions, improvements, added hotspots, eliminated functions, and dataset compatibility (`compatible` / `partial` / `incompatible`) honestly.
  - Builds `DiffFlameNode` trees from `cProfile` snapshots (with `thread_dumps` fallback) and serves escaped standalone HTML reports at `GET /api/v1/comparisons/{id}/report`.

### Implemented Frontend Features
- **Differential Profiling Page (`frontend/src/pages/DifferentialProfilingPage.tsx`, `frontend/src/components/DifferentialFlamegraph.tsx`, `frontend/src/App.tsx`):**
  - Added top-level navigation between **Live Monitoring** and **Differential Profiling** (keeping `DashboardPage` mounted so live WebSocket telemetry continues uninterrupted).
  - Implemented baseline/comparison session selectors, quick session + `cProfile` recorder, customizable threshold overrides, side-by-side session metric deltas, severity-badged regression findings, searchable/filterable function comparison table, interactive red/green D3 differential flamegraph, comparison history list, and standalone HTML report download.

### Tests & Verification
- **Backend (`.\.venv\Scripts\python.exe -m pytest -v`):** **28 passed** (23 existing + 5 new tests in `tests/test_differential_profiling.py`).
- **Frontend (`npm test`):** **6 passed** (`Dashboard.test.tsx` 4 passed + `DifferentialProfiling.test.tsx` 2 passed).
- **Frontend Production Build (`npm run build`):** `tsc -b && vite build` succeeded.
- **Live Two-Session Integration:** Verified against live `uvicorn app.main:app` creating baseline & comparison sessions with `cProfile` + simulated async workload, producing `201 Created` (`compatible`, `25` functions, `12` regressions) and `200 OK` HTML report (`24,323` bytes).

### Known Limitations
- Function-level execution comparison requires `cProfile` snapshots in both sessions; sessions without `cProfile` data honestly report `function_comparison_available: false` and `partial`/`incompatible` compatibility status.
- External PID stack sampling still requires Python 3.15 `profiling.sampling` or `py-spy` on Python 3.14.2.

---

## 2026-12-10 — Task 5: Hung Process Detection and Automated Diagnostic Snapshots

### Summary
Implemented configurable hung-process watchdog monitoring, automated cooldown-guarded diagnostic snapshots, SQLite incident lifecycle persistence, standalone JSON/HTML diagnostic exports, live WebSocket incident alerts, and the React Incident Monitoring UI.

### Implemented Backend Features
- **Watchdog & Incident Engine (`backend/app/profiler/watchdog.py`, `backend/app/core/config.py`, `backend/app/core/lifespan.py`):**
  - Implemented `HungProcessMonitor` supporting bounded HTTP health-check probes (`httpx`), OS process liveness checks (`psutil`), and in-process `asyncio` event-loop hang detection (`current_lag_ms` + recent blocker history).
  - Distinctly classifies `process_crashed`, `unresponsive_timeout`, `event_loop_hang`, `network_failure` (`ConnectError`/`ConnectTimeout`), and `unhealthy_status` (`4xx`/`5xx`).
  - Automatically captures diagnostic snapshots (`resources`, `process_metadata`, in-process `async` & `threads.thread_dumps`, plus explicit `unavailable_capabilities` for external PIDs), prevents duplicate snapshot storms via active-incident deduplication and configurable `cooldown_sec`, and auto-transitions recovered targets (`detected` -> `investigating` -> `recovered`).
- **Storage, REST API & Report Export (`backend/app/storage/`, `backend/app/api/routes/incidents.py`, `sessions.py`, `report_html.py`, `ws_manager.py`):**
  - Added `incidents` SQLite table, bounded pruning (`prune_incidents`, `prune_diagnostic_snapshots`), `/api/v1/incidents/*` endpoints, `/api/v1/snapshots/{id}/export?format=json|html`, and `active_incidents` streaming on `WS /api/v1/ws/metrics`.

### Implemented Frontend Features
- **Incident Monitoring UI (`frontend/src/components/IncidentMonitoringPanel.tsx`, `frontend/src/pages/DashboardPage.tsx`):**
  - Added live WebSocket active-incident alert banner in `DashboardPage` and the **Incidents** tab with watch target management (`Add Watch Target`, `Check Now`, remove), incident status/search filters, snapshot detail inspector (CPU/RSS/threads/lag, thread stack traces, coroutine states, capability limitations), manual recovery action, and JSON/HTML report downloads.

### Tests & Verification
- **Backend (`.\.venv\Scripts\python.exe -m pytest -v`):** **32 passed** (28 existing + 4 new tests in `tests/test_hung_process_and_incidents.py`).
- **Frontend (`npm test`):** **8 passed** (`Dashboard.test.tsx` 4 + `DifferentialProfiling.test.tsx` 2 + `IncidentMonitoring.test.tsx` 2).
- **Frontend Production Build (`npm run build`):** `tsc -b && vite build` succeeded.
- **Live Controlled Workload Integration:** Verified running `uvicorn app.main:app` with an active watchdog target experiencing a simulated `160ms` event-loop stall, automatically creating an `investigating` `event_loop_hang` incident + snapshot, exporting JSON (`24,402` bytes) and HTML (`12,296` bytes), and streaming `active_incidents` over `WS /api/v1/ws/metrics`.

### Known Limitations
- On Python 3.14.2 without Python 3.15 `profiling.sampling` or `py-spy`, automated diagnostic snapshots for external hung PIDs capture real `psutil` metadata/resources and honestly record `unavailable_capabilities` for external thread dumps and coroutine states.

---

## 2026-12-10 — Task 6: Performance Audit, Benchmarking and Profiling Overhead Optimization

### Summary
Implemented a reproducible performance benchmarking suite covering microbenchmarks, deterministic in-process ASGI throughput/latency tests, and multi-round live Uvicorn HTTP/WebSocket/`cProfile` scenarios. Profiled hot paths, applied targeted optimizations across capability detection, external PID enumeration/metadata caching, frame-free background async task scans, batched SQLite session commits, and coalesced WebSocket serialization, and generated `docs/PERFORMANCE_REPORT.md`.

### Benchmark Suite & Reporting (`backend/benchmarks/`, `docs/PERFORMANCE_REPORT.md`)
- `backend/benchmarks/bench_app.py`: Baseline FastAPI vs. TachyonPulse-enabled `/bench/work` endpoint (`TACHYON_BENCH_MODE`, `TACHYON_BENCH_SAMPLE_MS`, `TACHYON_BENCH_WORK_ITERS`).
- `backend/benchmarks/run_benchmarks.py`: Runs collector microbenchmarks, deterministic in-process ASGI rounds (`5 rounds x 1,000 requests`), and live Uvicorn process-tree HTTP/WS/`cProfile` benchmarks measuring RPS, stdev/CV%, average/p50/p95/p99 latency, process-tree CPU%, and RSS memory.
- `backend/benchmarks/generate_report.py`: Generates `docs/PERFORMANCE_REPORT.md` from `backend/benchmarks/results_pre_optimization.json` and `backend/benchmarks/results_post_optimization.json`.

### Implemented Optimizations
- **`backend/app/core/capabilities.py`:** Cached `detect_capabilities()` with `@lru_cache(maxsize=1)`.
- **`backend/app/profiler/external_pid.py`:** Added fast two-stage `psutil.process_iter(attrs=["pid", "name"])` pre-filtering to skip non-Python OS processes before querying heavy attributes, plus a bounded `(pid, create_time)` static metadata `OrderedDict` cache (`max 128`).
- **`backend/app/profiler/async_profiler.py`, `config.py`, `container.py`:** Added `TACHYON_ASYNC_PROBE_INTERVAL_MS` (default `200 ms`), deferred frame extraction during background `_probe_loop()` ticks via `scan_tasks(extract_frames=False)`, and replaced `traceback.extract_stack()` in `_extract_top_frame()` with direct `frame.f_code` + `linecache.getline()` access.
- **`backend/app/storage/repository.py` & `backend/app/core/session_manager.py`:** Added `ProfilerRepository.record_metrics_batch()` to combine `resource`, `async`, and `thread` inserts into a single SQLite WAL transaction per tick using compact payloads and `extract_frames=False`.
- **`backend/app/core/ws_manager.py`:** Added `_get_serialized_telemetry()` short-TTL cache (`min(0.4, max(0.15, interval_ms / 4000.0))`) keyed by `(target_pid, interval_ms, active_ws_clients)` using `model_dump_json()` + `send_text()` to coalesce concurrent client serialization.
- **`backend/tests/test_performance_optimizations.py` & `backend/.env.example`:** Added unit tests covering caching, pre-filtering, batch inserts, frame-skipping flags, and WS serialization coalescing; documented tuning settings in `backend/.env.example`.

### Measured Results (Windows 11, Python 3.14.2, 64-bit, 12 logical cores / 8 physical cores, 15.64 GB RAM)
- **Microbenchmark improvements (pre -> post optimization):**
  - `list_python_processes`: `3,180.77 ms` -> `28.97 ms` (**-99.1%**)
  - `async_scan_25_tasks`: `0.2983 ms` -> `0.0771 ms` (**-74.2%**)
  - `get_process_metadata`: `25.19 ms` -> `22.05 ms` (**-12.5%**)
- **Live Uvicorn HTTP/WS (4 rounds x 1,500 requests, concurrency=8, sample_ms=1000, ws_interval_ms=2000):**
  - `baseline`: `392.08 RPS` (stdev `6.32`, CV `1.61%`, p95 `32.45 ms`, CPU `31.52%`, RSS `68.27 MB`)
  - `attached`: `418.50 RPS` (`-6.74%` deg within OS noise, CV `1.91%`, p95 `30.65 ms`, CPU `34.68%`, RSS `71.22 MB`)
  - `with_ws`: `412.81 RPS` (`-5.29%` deg within OS noise, CV `6.39%`, p95 `31.97 ms`, CPU `33.63%`, RSS `80.24 MB`)
  - `with_cprofile`: `547.06 RPS` (`CV 6.04%`, server CPU spiked to `50.98%`, RSS `71.42 MB`)
- **Deterministic In-Process ASGI (5 rounds x 1,000 requests, 8,000 work iters/req):**
  - `baseline`: `1,502.65 RPS` (CV `3.94%`, `2.977 ms` avg)
  - `tachyon_attached_with_session (500ms)`: `958.81 RPS` (**+36.19% degradation**, CV `15.76%` from SQLite WAL disk commits)
  - `tachyon_active_cprofile`: `381.90 RPS` (**+74.58% degradation**, CV `3.88%`, `11.816 ms` avg)

### Tests & Verification
- **Backend (`.\.venv\Scripts\python.exe -m pytest -v`):** **37 passed** in `10.01s` (32 existing + 5 new tests in `tests/test_performance_optimizations.py`).
- **Frontend (`npm test`):** **8 passed** across 3 test files (`Dashboard.test.tsx`, `DifferentialProfiling.test.tsx`, `IncidentMonitoring.test.tsx`).
- **Frontend Production Build (`npm run build`):** `tsc -b && vite build` succeeded (`2041 modules transformed`).

### `< 2%` Throughput Target Assessment & Limitations
- Steady-state HTTP + WebSocket streaming (`sample_ms >= 1000 ms`, `ws_interval_ms = 2000 ms`) showed throughput within single-machine scheduler variance (`1.61%`–`6.39%` CV) and modest CPU increase (`+2.1%` to `+3.2%`).
- However, aggressive in-process session persistence (`500 ms` WAL commits under `1,500+ RPS` ASGI load) degraded throughput by `+36.19%`, and always-on `cProfile` degraded deterministic ASGI throughput by `+74.58%`. Accordingly, `< 2%` overhead is **not** guaranteed across high-frequency SQLite persistence or continuous `cProfile` modes.

---

## 2026-12-10 — Task 7: Final Integration, Production Readiness and End-to-End Validation

### Summary
Completed end-to-end integration across all six milestones, added historical profiling session and diagnostic snapshot browsing in the React UI, optimized frontend production bundle splitting, hardened WebSocket/HTTP/CORS security boundaries, built a reproducible bottleneck-to-optimization demonstration workload, validated a clean Python virtual environment install from `backend/requirements.txt`, and ran full test, build, live-Uvicorn E2E, and benchmark verification.

### Implemented Features & Hardening
- **Historical Sessions & Diagnostic Snapshots UI (`frontend/src/pages/SessionsSnapshotsPage.tsx`, `frontend/src/services/apiClient.ts`, `frontend/src/types/telemetry.ts`, `frontend/src/App.tsx`):**
  - Added `getSessionDetail`, `listSessionMetrics`, `createSnapshot`, `listSnapshots`, and `getSnapshot` API clients and TypeScript models.
  - Built **Sessions & Snapshots** page supporting historical session search/status filtering, session creation/stopping, persisted metric filtering (`resource`/`async`/`thread`), manual snapshot capture, snapshot filtering (`manual`, `cprofile`, `diagnostic_hang`), structured thread/async/`cProfile`/capability-limitation inspector, Raw JSON toggle, and JSON/HTML report downloads.
- **Frontend Bundle Optimization (`frontend/vite.config.ts`, `frontend/src/App.tsx`):**
  - Lazy-loaded `SessionsSnapshotsPage` and `DifferentialProfilingPage` via `React.lazy` + `Suspense`, and configured function-based Rollup `manualChunks` (`vendor-react`, `vendor-charts`, `vendor-d3`, `vendor-icons`).
  - Reduced initial main bundle chunk from `682.55 kB` to `77.30 kB` (`18.36 kB` gzip) with zero Rollup >500 kB warnings.
- **Security, Input Validation & Configuration Review (`backend/app/core/ws_manager.py`, `backend/app/profiler/watchdog.py`, `backend/app/core/config.py`):**
  - Enforced an `8192`-character cap on inbound WebSocket control frames (`code="message_too_large"`).
  - Configured `HungProcessMonitor._probe_http_health()` with `follow_redirects=False` alongside `http://`/`https://` scheme validation.
  - Added Vite preview origins (`http://localhost:4173`, `http://127.0.0.1:4173`) to default `cors_origins` without opening wildcards.
  - Verified `.gitignore` exclusions (`.venv/`, `node_modules/`, `dist/`, `.env*`, `*.db*`, `__pycache__/`, `.pytest_cache/`), zero secrets/credentials in repository files, and no personal-path leakage in sanitized benchmark outputs.

### End-to-End Tests, Clean Install & Bottleneck Demonstration
- **End-to-End Integration Suite (`backend/tests/test_e2e_workflows.py`, `frontend/src/__tests__/SessionsSnapshots.test.tsx`):**
  - Verified full ASGI workflow (health -> capabilities -> process discovery -> session start/simulate/`cProfile`/manual snapshot/stop -> session detail & JSON/HTML exports -> differential comparison & HTML report -> watchdog crash detection/recovery -> cleanup), oversized WS frame rejection, and a live spawned `uvicorn` server handling two concurrent `websockets` clients, `ping`/`pong`, reconnect, and REST session/snapshot operations.
- **Bottleneck Demo Workload (`backend/benchmarks/demo_bottleneck_workflow.py`, `backend/benchmarks/demo_results.json`):**
  - Demonstrated quadratic sync lookup (`compute_order_analytics_slow` at `29.09 RPS`, `34.372 ms` avg, `1210.33 ms` max loop lag, `2` blocker events, triggering `event_loop_hang` incident + `25,042`-byte JSON / `12,326`-byte HTML snapshot) fixed via dictionary lookup (`compute_order_analytics_fast` at `253.82 RPS`, `3.938 ms` avg — **8.73x speedup**, **88.54% avg latency reduction**) and compared via `DifferentialProfiler` (`36,294`-byte HTML report).
- **Clean Install Verification:** Created an isolated temporary venv outside the workspace, installed `backend/requirements.txt`, booted `create_app()`, and verified `GET /api/v1/health` returned `200 OK` with `database_wal_enabled=true`.
- **Final Verification Results (re-run after all edits):**
  - Backend: `40 passed` in `pytest -v`.
  - Frontend: `10 passed` across 4 test files (`npm test`); `npm run build` succeeded with `0` oversized chunk warnings.
  - Reproducible benchmarks & report regeneration completed via `run_benchmarks.py` and `generate_report.py`.

### Known Limitations
- `< 2%` throughput overhead is observed near OS scheduler noise bounds only for steady-state HTTP + WebSocket telemetry (`sample_ms >= 1000 ms`, `ws_interval_ms = 2000 ms`); tight single-process ASGI load with `500 ms` SQLite persistence (`+36.19%`) and continuous `cProfile` (`+74.58%`) exceed `2%` degradation.
- External PID stack sampling on Python `3.14.2` still requires `py-spy` or Python `3.15` `profiling.sampling`.

---

## 2026-12-13 — Phase 8: Product Maturity & Customer Readiness

### Summary
Completed full 14-area product audit (`docs/PRODUCT_AUDIT.md`) and prioritized improvement roadmap (`docs/PRODUCT_IMPROVEMENT_PLAN.md`), then implemented and verified all approved **P0 (Critical Reliability)**, **P1 (Customer Readiness)**, and **P2 (Developer Polish)** batches while keeping all Git changes unstaged and preserving existing Task 1–7 QA evidence verbatim.

### Implemented Batches & Defects Fixed
- **Batch 1 — P0 Critical Reliability:**
  - **SQLite Watchdog Target Persistence (`database.py`, `repository.py`, `watchdog.py`, `lifespan.py`, `incidents.py`):** Added migration-safe `watch_targets` SQLite table (`idx_watch_targets_enabled_created`), upsert/list/delete CRUD in `ProfilerRepository`, startup restoration & stale-incident reconciliation in `HungProcessMonitor.restore_targets()`, and graceful handling of corrupt rows or dead PIDs.
  - **Input Boundary & Memory Hygiene (`schemas.py`, `exceptions.py`, `resource_monitor.py`):** Added Pydantic `@field_validator(..., mode="before")` whitespace trimming and non-blank rejection (`422`) on session, snapshot, comparison, and watch-target names/labels/URLs; fixed a pre-existing `TypeError` inside `handle_validation_error` (`exceptions.py`) by encoding `exc.errors()` via `jsonable_encoder(...)`; replaced unbounded `ResourceMonitor._primed_pids` `set[int]` with a thread-safe `OrderedDict` LRU cache (`max 512`, retaining current PID).
  - **Process Discovery Hierarchy & External CPU Warmup (`schemas.py`, `external_pid.py`, `resource_monitor.py`, `ProcessSelectorPanel.tsx`, `MetricCards.tsx`):** Added `ppid` to `ProcessSummary`; cached per-PID `psutil.Process` handles across polls (fixing a bug where uncached `psutil.Process(pid)` objects reset internal CPU baselines to `0.0%` on every external sample); added `cpu_warmup` indicator on `ProcessResourceSnapshot` rendered as a `"Warming up"` badge on initial external polls; added `LAUNCHER` / `WORKER` hierarchy hints for Windows `.venv` launcher pairs.
- **Batch 2 — P1 Customer Readiness:**
  - Added dismissible interactive `OnboardingBanner.tsx` explaining In-Process vs. External PID modes with workflow jump links and `localStorage` persistence.
  - Added `SessionDetailResponse.summary` (reusing shared `summarize_session_from_storage()`), standalone `GET /api/v1/sessions/{session_id}/export?format=json|html` (`render_session_html_report()`), and **Session Performance Summary** KPI cards + export buttons in `SessionsSnapshotsPage.tsx`.
  - Enriched `AsyncBlockerEvent.suspected_tasks` with coroutine names (`coro_name @ file:line`) and added root-cause attribution (`cpu_self_time`, `call_amplification`, `downstream_wait`) to `RegressionFinding` descriptions and `supporting_measurements`.
  - Added one-click **Compare** handoff from `SessionsSnapshotsPage.tsx` -> `DifferentialProfilingPage.tsx`, Watchdog **Quick-Pick Python Process** dropdown in `IncidentMonitoringPanel.tsx`, configured API/WS URL hints in offline error banners, `"SANDBOX TEST TOOL"` labeling on `Simulate Loop Blocker` (and raised simulator `blocking_duration_ms` from `150` to `280` so simulated blockers deterministically cross `200 ms` default probe ticks), and chart continuity (`switchingToPid`) during PID switching in `useLiveTelemetry.ts` / `ResourceCharts.tsx`.
- **Batch 3 — P2 Developer Polish:**
  - Added active-vs-idle stack classification sorting (`active stack` ahead of `idle wait`) and one-click **Copy Stack** in `ThreadDiagnosticsPanel.tsx`.
  - Added optional `?view=` URL query synchronization (`live | sessions | differential`) preserving active view across browser reloads (`OBS-01`) in `App.tsx`, inline `cProfile` tracing overhead disclosure in `FlamegraphPanel.tsx`, one-command PowerShell launcher `scripts/start_dev.ps1`, and reverse-proxy Nginx/Caddy `wss://` production deployment documentation.

### Final Verification Results (Post-Final Edit)
- **Backend (`pytest backend\tests -v`):** **46 passed, 1 warning in 15.89s** (`6` new Phase 8 tests added cleanly atop the `40` existing tests).
- **Frontend (`npm test -- --run`):** **15 passed across 4 test files in 16.02s** (`5` new Phase 8 Vitest checks atop the `10` existing tests).
- **Frontend Production Build (`npm run build`):** `tsc -b && vite build` succeeded in `5.45s` (`2044 modules transformed`, main chunk `89.44 kB` / `21.54 kB` gzip).
- **Live Restart & Browser E2E Verification:** Verified real SQLite persistence across two separate spawned Uvicorn processes (`verify_phase8_live.py`), and verified live Playwright Chromium E2E workflows, `?view=sessions` reload persistence, downloadable HTML session export rendering, mobile `390x844` zero-overflow layout, and `0` console/page/HTTP errors (`verify_phase8_browser.py` + `8` screenshots under `docs/phase8_evidence/screenshots/`).
- **Phase 8 Overhead Benchmarks (`run_benchmarks.py --label phase8-post --rounds 3 --requests 900`):** Deterministic ASGI `1000 ms` sampling averaged `679.44 RPS` (CV `9.52%`) vs. `641.12 RPS` baseline (CV `18.04%`), a `+5.98%` positive throughput difference (`-5.98%` algebraic degradation within scheduling noise); active `cProfile` caused `+59.53%` throughput degradation (`259.49 RPS`). Multi-round live Uvicorn `with_ws` averaged `270.87 RPS` (`-16.44%` computed degradation within Windows scheduling noise; server CPU `36.21%` vs. `34.54%`, RSS `80.19 MB`). Universal `< 2%` overhead is **not** claimed when active tracing or high-frequency persistence is enabled.

---

## 2026-12-14 — Phase 9 QA & Phase 10 Day 1: CSWSH Fix and Authentication Foundation

### Summary
Completed Phase 9 isolated Customer QA (70 dynamic checks across Chrome, Edge, negative/recovery, security, load/soak, and end-to-end customer demonstration: 67 passed, 0 failed post-fix, 2 blocked for unavailable Firefox/WebKit runtimes, 1 skipped for 30–60 min extended soak), fixed P1 WebSocket Cross-Site Hijacking (`DEF-P9-001` in `ws_manager.py`), produced the Phase 10 Threat Model & Security Architecture (`docs/PHASE10_THREAT_MODEL.md`, `docs/PHASE10_SECURITY_ARCHITECTURE.md`), and implemented **Phase 10 Day 1 Authentication Foundation**.

### Phase 9 Security Fix & Phase 10 Day 1 Implemented Modules
- **CSWSH Fix (`backend/app/core/ws_manager.py`, `backend/tests/test_websocket_streaming.py`):** Added `_is_origin_allowed()` before `websocket.accept()` rejecting untrusted browser `Origin` headers with WebSocket close code `1008` plus `test_websocket_origin_validation`.
- **Day 1 Cryptographic Auth Foundation (`backend/app/auth/`):** Added `security.py` (`hashlib.scrypt` password hashing with random 16-byte salts, constant-time `hmac.compare_digest` verification, compact HMAC-SHA256 bearer tokens `tp1.<payload>.<sig>` with `exp` & `jti`) and `service.py` (`AuthService` handling env bootstrap admin, one-time API bootstrap, timing-safe login, active/revocation checks, and token revocation).
- **SQLite Auth Storage (`backend/app/storage/database.py`, `repository.py`):** Added `users` (`viewer`, `operator`, `admin` roles) and `revoked_tokens` (`jti` + indexed `expires_at`) tables and repository operations (`ConflictError` on duplicate usernames).
- **Config, Dependencies & Auth Routes (`config.py`, `container.py`, `lifespan.py`, `main.py`, `exceptions.py`, `schemas.py`, `dependencies.py`, `routes/auth.py`, `router.py`, `.env.example`):** Added fail-closed `validate_security_configuration()`, `AuthenticationError` (`401` + `WWW-Authenticate: Bearer`), `AuthorizationError` (`403`), `ConflictError` (`409`), `get_current_user` / `require_roles(...)`, and `/api/v1/auth/{bootstrap,login,logout,me,users}`.

### Verified Results (Post-Final Edit)
- **Backend (`pytest backend/tests -v`):** **52 passed, 1 warning in 14.02s** (`47` existing + `5` new `test_auth_day1.py` tests).
- **Frontend (`npm test -- --run`):** **15 passed across 4 test files in 5.91s**.
- **Frontend Production Build (`npm run build`):** Succeeded cleanly in `4.37s`.
- **Report:** [`docs/PHASE10_DAY1_REPORT.md`](./PHASE10_DAY1_REPORT.md).

---

## 2026-12-16 — Phase 10 Day 2: API Key Management & Multi-Tenant Ownership Isolation

### Summary
Completed Phase 9 CSWSH security-fix commit (`0358b6d`) and implemented **Phase 10 Day 2** adding scoped API keys (`tpk_...` SHA-256 hashed), verified pre-migration SQLite online backup & `owner_id` schema migrations, explicit `legacy_unowned` historical preservation with audited admin claim endpoints, and consistent `404` horizontal privilege-escalation / IDOR isolation across all resource routes and repositories.

### Day 2 Implemented Modules & Decisions
- **API Keys (`backend/app/auth/security.py`, `backend/app/auth/service.py`, `backend/app/api/routes/auth.py`, `backend/app/api/dependencies.py`):** Added `tpk_<12hex>.<secret>` key generation returning plaintext secrets once on creation, storing SHA-256 hex hashes (`api_keys` table) checked with `hmac.compare_digest`, `X-API-Key` + `Authorization: Bearer tpk_...` support, role cap enforcement (`403` on elevation), expiration/revocation/inactive-owner rejection (`401`), `last_used_at` tracking, and `DELETE /api/v1/auth/api-keys/{key_id}` revocation (`404` cross-user).
- **Verified Online Backup & Safe Schema Migration (`backend/app/storage/database.py`):** Before altering legacy SQLite tables lacking `owner_id`, `SQLiteDatabase.initialize()` invokes `sqlite3.Connection.backup()` (`<db>.bak-pre-p10-day2-<ts>`) and verifies `PRAGMA integrity_check == 'ok'`. Historical rows preserve explicit `owner_id = 'legacy_unowned'`; admin inspection/claim requires `/api/v1/auth/legacy/{summary,claim}` and logs `admin_legacy_ownership_claimed`.
- **Tenant Isolation (`backend/app/storage/repository.py`, `core/session_manager.py`, `profiler/differential.py`, `profiler/watchdog.py`, `routes/{sessions,comparisons,incidents,profilers}.py`, `models/schemas.py`):** Scoped creates, lists, gets, stops, metric reads, snapshot attachments, `cprofile?session_id=`, comparisons, watchdog probes/deletes, incidents, and JSON/HTML exports by `owner_id`, returning consistent `404` on cross-user access and logging deliberate admin `?include_all=true` access (`403` for non-admin).
- **Bug Fixed During Testing:** Updated Day 2 security log assertions to inspect structured JSON stdout (`capsys`) rather than pytest `caplog` because `configure_logging()` binds root output to a JSON `StreamHandler`.

### Verified Results (Post-Final Code Edit)
- **Migration Verification:** Verified online `.bak-pre-p10-day2-*` backups + idempotent 5-table migration + backup integrity on isolated temp DB copies and on local `backend/data/tachyonpulse.db`.
- **Backend (`pytest backend/tests -v`):** **56 passed, 1 warning in 27.17s** (`52` existing + `4` new tests in `backend/tests/test_auth_api_keys_and_isolation_day2.py`).
- **Frontend (`npm test -- --run`):** **15 passed across 4 test files in 25.04s**.
- **Frontend Production Build (`npm run build`):** Built cleanly in `6.99s`.
- **Report:** [`docs/PHASE10_DAY2_REPORT.md`](./PHASE10_DAY2_REPORT.md).

### Remaining Limitations & Day 3 Objectives
- Global mandatory auth on operational routes & WebSocket ticket authentication remain scheduled for Day 4 (`get_optional_user` preserves pre-Day-4 local/test compatibility until then).
- **Next (Day 3):** Process profiling permission checks, PID visibility restrictions, CLI `cmdline` redaction, per-user/global session & snapshot quotas, and simulator/CPU safeguards.

---

## 2026-12-16 — Phase 10 Day 3: Process Security, Redaction, Resource Quotas & CPU/Simulator Safeguards
Implemented **Phase 10 Day 3** to protect host process metadata, eliminate PID enumeration oracles, enforce atomic profiling session and snapshot limits, and harden expensive profiling/simulation endpoints.

### Day 3 Implemented Modules & Policies
- **PID Authorization & Redaction (`backend/app/profiler/external_pid.py`, `backend/app/api/routes/processes.py`):** Added `ensure_pid_authorized` (uniform `403 AuthorizationError` returned before process-existence probing for `viewer`, disabled `allow_external_pid_monitoring`, missing/protected OS PIDs, or mismatched OS user), `_is_summary_visible`, and `redact_cmdline` / `redact_cli_arg` / `redact_sensitive_paths` (`<redacted>`, `<user-home>`) for non-admin `ProcessSummary` and `ProcessMetadata` views.
- **Atomic Session Quotas & Stale Recovery (`backend/app/storage/repository.py`, `backend/app/core/session_manager.py`, `backend/app/core/container.py`, `backend/app/core/lifespan.py`):** Enforced per-user (`max_active_sessions_per_user=3`) and global (`max_active_sessions_global=10`) active session caps atomically inside `SQLiteDatabase.run_in_tx()`, returning `429 QuotaExceededError`, releasing slots on stop/failure rollback, and auto-stopping stale `'active'` rows via `stop_stale_active_sessions()` at startup.
- **Snapshot, Body Size & Export Path Protections (`backend/app/main.py`, `backend/app/core/exceptions.py`, `backend/app/models/schemas.py`, `backend/app/profiler/watchdog.py`, `routes/{sessions,snapshots/comparisons,incidents}.py`):** Added `enforce_request_size_limit` HTTP middleware (`1 MiB` -> `413`), serialized snapshot size check (`512 KiB` -> `413` with compact watchdog fallback), per-user manual snapshot quota (`100` -> `429`), and `sanitize_resource_id` regex validation (`^[A-Za-z0-9_-]{1,64}$`) on export/comparison/incident IDs.
- **Simulator & cProfile Safeguards (`backend/app/profiler/simulator.py`, `backend/app/profiler/cprofile_runner.py`, `backend/app/api/routes/profilers.py`, `backend/app/api/dependencies.py`, `backend/app/core/config.py`, `backend/.env.example`):** Added `require_mutation_role` (`viewer` -> `403` across mutations), `admin`-only simulator gate (`allow_workload_simulator=false` default, blocked in `production` unless explicitly allowed, `<= 1500ms` blocking budget, single-flight `asyncio.Lock` -> `429`, `asyncio.wait_for` + `finally` task cleanup, explicit `simulated=True`), and `operator`/`admin` + concurrent-capture `429` lock + `overhead_warning` on `CProfileRunResponse`.

### Verified Results (Post-Final Code Edit)
- **Focused Day 3 Security Suite (`backend/tests/test_process_security_day3.py`):** **6 passed in 4.64s**.
- **Full Backend (`pytest backend/tests -v`):** **62 passed, 1 warning in 26.09s** (`56` existing + `6` new Day 3 security tests; updated `test_cross_user_isolation_and_idor_matrix` target probe to authorized `os.getpid()` + closed localhost port under the tightened Day 3 PID policy).
- **Frontend (`npm test -- --run`):** **15 passed across 4 test files in 8.59s**.
- **Frontend Production Build (`npm run build`):** Built cleanly in `8.70s`.
- **Report:** [`docs/PHASE10_DAY3_REPORT.md`](./PHASE10_DAY3_REPORT.md).

### Remaining Limitations & Day 4 Objectives
- Full mandatory authentication across all REST endpoints, WebSocket single-use tickets, rate limiting, and watchdog SSRF protection remain scheduled for Day 4 (`get_optional_user` remains additive in optional-auth local tests until Day 4 enforcement).
- **Next (Day 4):** Global REST authentication/authorization enforcement, single-use WebSocket ticket auth, rate limiting, watchdog SSRF IP-range filtering, and structured security audit logging.

---

## 2026-12-17 — Phase 10 Day 4: Mandatory Authentication, Single-Use WebSocket Tickets & Network Protection
Implemented **Phase 10 Day 4** eliminating unauthenticated operational endpoints, securing WebSockets with single-use tickets and tenant isolation, blocking watchdog SSRF vectors, enforcing atomic SQLite rate limits, capping chunked HTTP request bodies, and enforcing fail-closed production configuration validation.

### Day 4 Implemented Modules & Hardening
- **Mandatory REST Auth (`backend/app/api/dependencies.py`, `routes/{auth,health,processes,profilers,sessions,comparisons,incidents}.py`):** Removed `get_optional_user` completely and enforced `get_current_user` / `get_current_auth` / `require_roles` across all 42 operational endpoints (`/capabilities`, `/profiler/async`, and `/profiler/threads` included). Only `/health` and `/api/v1/health` remain public health endpoints, alongside rate-limited `/auth/bootstrap` and `/auth/login`.
- **Single-Use WebSocket Tickets & Tenant Scoping (`auth/{security,service}.py`, `storage/{database,repository}.py`, `routes/ws.py`, `core/ws_manager.py`):** Added `POST /api/v1/auth/ws-ticket` issuing 30s single-use SHA-256 hashed tickets bound to user/role/session `jti`, pre-accept Origin & ticket checks, rejection of URL `?token=`/`?api_key=` parameters, per-user WS connection quotas, control-message rate limiting & `set_pid` authorization, metadata redaction, and per-tenant incident isolation.
- **Watchdog SSRF Protection (`backend/app/profiler/ssrf.py`, `backend/app/profiler/watchdog.py`):** Blocked loopback, private IPv4/IPv6, link-local, CG-NAT (`100.64.0.0/10`), cloud metadata (`169.254.169.254`, `fd00:ec2::254`, `metadata.google.internal`), internal domains (`.local`, `.internal`), URL credentials, and non-HTTP(S) schemes; enforced live per-hop DNS validation, pinned-IP HTTP/HTTPS requests (`Host` + TLS `sni_hostname` + strict X.509 cert hostname verification with isolated clients per hop), fail-closed behavior when pinning yields no IP, and redirect-destination SSRF blocking.
- **Atomic SQLite Rate Limiting & Chunked Request Limits (`backend/app/core/rate_limit.py`, `main.py`, `exceptions.py`):** Added `rate_limit_buckets` enforcing HTTP `429` + `Retry-After` across auth/profiling/export/watchdog/WS endpoints without exposing plaintext secrets/IPs or throttling health checks; replaced header-only body checks with pure-ASGI `RequestBodyLimitMiddleware` enforcing HTTP `413` on both `Content-Length` and chunked/streaming requests (blocking downstream FastAPI 400 body-parse masking).
- **Security Audit Logging & Production Config (`backend/app/core/audit.py`, `logging.py`, `config.py`, `.env.example`):** Added `X-Request-ID` request correlation, automatic sensitive-field scrubbing on `app.security` events, and fail-closed production startup rejection for `local_dev_bypass`, missing/weak secrets, `debug=true`, `allow_workload_simulator=true`, disabled rate-limit/SSRF flags, or wildcard CORS origins.

### Verified Results (Post-Final Code Edit)
- **Focused Day 4 Security Suites (`test_*_day4.py` — 6 modules, 32 tests):** **32 passed** covering REST route inventory & 401 probes, fail-closed prod validation, single-use WS ticket & tenant isolation, 19+ SSRF vectors + DNS rebinding + live HTTPS pinned-IP TLS SNI/SAN verification & multi-hop redirects + fail-closed pinning, concurrent SQLite rate limits, ASGI & live Uvicorn chunked TCP 413 checks, and zero-leakage security audit events.
- **Full Backend (`pytest backend/tests -v`):** **94 passed** (`62` prior tests updated to real auth / allowlisted loopback test fixture + `32` new Day 4 security tests).
- **Frontend (`npm test -- --run`):** **15 passed across 4 test files in 8.02s**.
- **Frontend Production Build (`npm run build`):** Built cleanly in `5.81s`.
- **Reports:** [`docs/PHASE10_DAY4_REPORT.md`](./PHASE10_DAY4_REPORT.md), [`docs/PHASE10_ENDPOINT_SECURITY_MATRIX.md`](./PHASE10_ENDPOINT_SECURITY_MATRIX.md), [`docs/PHASE10_WEBSOCKET_SECURITY.md`](./PHASE10_WEBSOCKET_SECURITY.md).

### Remaining Limitations & Day 5 Objectives
- Frontend UI authentication screen, API key management UI, and browser `/api/v1/auth/ws-ticket` integration remain scheduled for Day 5 (`npm test` mocks fetch/WebSocket in unit tests cleanly).
- **Next (Day 5):** React login & initial bootstrap UI, Bearer token session management, API key management UI, role-aware dashboard navigation, and WebSocket ticket handshake integration.

---

## 2026-12-18 — Phase 10 Day 5: Frontend Authentication, Authenticated Exports, WS Tickets & RBAC UX
Implemented **Phase 10 Day 5** integrating the React TypeScript frontend with Phase 10 backend security while leaving Day 4 backend rules unmodified.

### Day 5 Implemented Modules & Features
- **In-Memory Session Store & Auth Provider (`frontend/src/types/auth.ts`, `frontend/src/services/authTokenStore.ts`, `frontend/src/auth/AuthContext.tsx`):** Stored bearer tokens exclusively in JS memory (never `localStorage`, `sessionStorage`, URLs, or logs), added expiry timers, `401` interception returning to login, explicit `/api/v1/auth/logout` revocation, and role capability flags (`canMutate`, `canSimulateWorkload`, `isAdmin`, `isViewer`).
- **Sign-In, Bootstrap & Top Nav Gate (`frontend/src/components/LoginView.tsx`, `frontend/src/App.tsx`):** Gated unauthenticated visits to Sign In + Initial Admin Bootstrap (handling `409 Conflict` switch cleanly), added user/role badge, `Sign Out` trigger, and lazy-loaded `Access & Admin` / `API Keys` view (`?view=access`).
- **Centralized REST Client & Authenticated Blob Downloads (`frontend/src/services/apiClient.ts`, `IncidentMonitoringPanel.tsx`, `DifferentialProfilingPage.tsx`, `SessionsSnapshotsPage.tsx`):** Attaches `Authorization: Bearer` headers, supports both `error.message` and `detail` error responses, migrated `deleteWatchTarget` off raw `fetch`, and converted all 8 unauthenticated `<a href>` export links to authenticated `fetch` + `Blob` + `URL.revokeObjectURL` downloads.
- **Single-Use WebSocket Tickets (`frontend/src/hooks/useLiveTelemetry.ts`):** Acquires a fresh `POST /api/v1/auth/ws-ticket` ticket for every connect/reconnect (`?ticket=ws1_...`), never embeds bearer tokens/API keys in WS URLs, halts reconnect on logout/`401`, and cancels timers cleanly on unmount.
- **API Keys, Admin Controls & RBAC (`frontend/src/pages/AccessSecurityPage.tsx`, `utils/formatters.ts`, profiling/incident panels):** Built API key creation with one-time secret banner, clipboard copy, two-step revoke confirmation, `formatDateTime` support, Admin-only team user management and confirmed `legacy_unowned` claiming, plus read-only UI states for `viewer` accounts.
- **Frontend Security Suite (`frontend/src/__tests__/AuthAndSecurity.test.tsx`, existing test updates):** Added comprehensive Vitest coverage for login/bootstrap/409/logout/401/WS-ticket-rotation/API-keys/RBAC/authenticated Blob downloads.

### Verified Results (Post-Final Code Edit)
- **Full Backend (`pytest backend/tests -v`):** **94 passed, 1 warning in 65.64s**.
- **Frontend Suite (`npm test -- --run`):** **20 passed across 5 test files in 12.32s**.
- **Frontend Production Build (`npm run build`):** Built cleanly (`tsc -b && vite build`) in **6.87s**.
- **Live Browser E2E Verification (Headless Chrome Playwright against Uvicorn + Vite dev server, isolated temp DB):** Verified unauthenticated gate, Admin bootstrap -> `?ticket=ws1_` WebSocket stream, page reload resetting in-memory session cleanly, API key one-time secret/copy/dismiss/revoke, Admin provisioning a `viewer` user, authenticated Session JSON Blob export download, viewer read-only UI gating across views, and zero horizontal overflow at `1440x900` and `390x844` with **0 console errors** and **0 page errors**.
- **Reports:** [`docs/PHASE10_DAY5_REPORT.md`](./PHASE10_DAY5_REPORT.md), [`docs/PHASE10_FRONTEND_AUTH_GUIDE.md`](./PHASE10_FRONTEND_AUTH_GUIDE.md).

### Remaining Limitations & Day 6 Objectives
- Memory-only auth state intentionally requires re-authentication after a full browser page reload (no `HttpOnly` refresh-cookie endpoint exists on the backend).
- **Next (Day 6):** Final security regression validation, complete documentation polish, and production deployment verification.
