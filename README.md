# TachyonPulse

**Zero-Overhead Production Async & Thread Profiler**

TachyonPulse is a Python 3.12+ runtime observability and profiling platform designed to diagnose `asyncio` event-loop lag, thread contention, CPU hotspots, and process resource usage in real time.

---

## Project Status

- **Project foundation:** Complete (`backend/`, `frontend/`, `docs/`, `.gitignore`).
- **Core FastAPI backend & profiler engine:** Implemented (`psutil`, `asyncio`, `threading`, `cProfile`, SQLite WAL persistence, session management, and REST APIs).
- **Real-time WebSocket streaming:** Implemented via `WS /api/v1/ws/metrics` (`LiveStreamManager`), streaming system/process CPU, memory, thread diagnostics, event-loop lag, blocker alerts, and live flamegraphs every 2 seconds (configurable) with multi-client safety and graceful shutdown.
- **Interactive React dashboard:** Implemented using React, Vite, Tailwind CSS, Recharts, and D3 (`FlamegraphPanel`), featuring live metric cards, CPU/memory/lag charts, D3 flamegraph zooming/search, process selector/filtering, expandable thread stack traces, and event-loop blocker alerts + workload simulator.
- **Differential profiling & regression detection:** Implemented across backend (`DifferentialProfiler`, SQLite `session_comparisons`, standalone HTML report generator) and frontend (`DifferentialProfilingPage`, `DifferentialFlamegraph`), comparing two stored profiling sessions across function-level timings, call counts, CPU, memory, and event-loop lag with configurable thresholds.
- **Hung process detection & automated diagnostic snapshots:** Implemented via `HungProcessMonitor` (`backend/app/profiler/watchdog.py`), SQLite `incidents` persistence, cooldown-guarded deduplication, lifecycle tracking (`detected` -> `investigating` -> `recovered`), standalone JSON/HTML snapshot exports, WebSocket `active_incidents` alerts, and `IncidentMonitoringPanel` in the React dashboard.
- **Historical Sessions & Diagnostic Snapshots Browser:** Implemented via `SessionsSnapshotsPage` (`frontend/src/pages/SessionsSnapshotsPage.tsx`), enabling session lifecycle management (`create`, `stop`, `list`, `session detail` metric timelines), manual snapshot capture, structured `cProfile`/thread/async/capability inspection, Raw JSON toggle, and JSON/HTML export downloads.
- **Performance audit, benchmarking & overhead optimization:** Implemented reproducible microbenchmarks, deterministic in-process ASGI benchmarks, multi-round live Uvicorn HTTP/WS/`cProfile` benchmarks, and a full bottleneck->fix->comparison demonstration (`backend/benchmarks/`), plus Vite bundle code-splitting reducing the initial app bundle from `682.55 kB` to `77.30 kB` with zero chunk-size warnings. Full results are documented in [Performance Comparison Report](docs/PERFORMANCE_REPORT.md).
- **End-to-end validation & automated tests:** **40 backend tests** (`pytest` + `HTTPX` + live Uvicorn E2E) and **10 frontend tests** (`Vitest` + React Testing Library) pass, `npm run build` (`tsc -b && vite build`) succeeds, and the full QA acceptance audit completed (**64 checks executed: 63 passed, 0 failed, 1 blocked**).

---

## Current Limitations

- **External PID stack sampling requires a supported sampling mechanism:** Out-of-process stack frame collection requires Python 3.15 `profiling.sampling` or `py-spy`; without one, external PIDs support `psutil` metadata and resource streaming only, and stack-sample attachment returns `501 Not Implemented`.
- **Python 3.15 Tachyon profiling API is unavailable in the current Python 3.14.2 environment:** Probed dynamically via `/api/v1/capabilities`.
- **Function-level comparison requires `cProfile` snapshots:** Sessions containing only `resource`/`async` metrics (or manual snapshots without `cProfile`) honestly report partial/incompatible function comparison status while still comparing available session-level metrics (or falling back to thread-dump differential flamegraphs where available).
- **Profiling overhead depends on sampling configuration:** Under multi-round live Uvicorn benchmarks (`1,000 ms` session sampling, `2,000 ms` WebSocket interval), TachyonPulse throughput stayed within single-machine scheduler noise (`-6.74%` attached, `-5.29%` with WebSocket; CV `1.61%`–`6.39%`) with modest CPU overhead (`31.52%` baseline -> `34.68%` attached / `33.63%` WS). However, under tight in-process ASGI load (`1,502.65 RPS`), aggressive `500 ms` SQLite session commits added `+36.19%` degradation and always-on `cProfile` added `+74.58%` degradation (`381.90 RPS`); therefore `< 2%` overhead cannot be claimed universally across high-frequency persistence or active `cProfile` modes. See [Performance Comparison Report](docs/PERFORMANCE_REPORT.md).

---

## Technology Stack

| Layer | Technologies | Status |
| :--- | :--- | :--- |
| **Runtime & Profiling** | Python 3.12+ (tested on 3.14.2), `asyncio`, `threading`, `psutil`, `cProfile` | Implemented |
| **Backend API & Streaming** | FastAPI, Uvicorn, Pydantic v2, WebSockets | Implemented |
| **Storage** | SQLite (WAL mode) | Implemented |
| **Frontend** | React 18, TypeScript, Vite, Tailwind CSS, Recharts, D3, Lucide | Implemented |
| **Testing** | `pytest`, `pytest-asyncio`, `HTTPX`, `Vitest`, `@testing-library/react` | Implemented (40 backend + 10 frontend passing) |

---

## Project Structure

```text
Tachyonpulse/
├── .gitignore
├── README.md
├── docs/
│   ├── architecture.md
│   ├── DEVELOPMENT_LOG.md
│   ├── PERFORMANCE_REPORT.md
│   └── requirements.md
├── backend/
│   ├── .env.example
│   ├── pytest.ini
│   ├── README.md
│   ├── requirements.txt
│   ├── benchmarks/
│   │   ├── bench_app.py
│   │   ├── demo_bottleneck_workflow.py
│   │   ├── demo_results.json
│   │   ├── generate_report.py
│   │   ├── results_post_optimization.json
│   │   ├── results_pre_optimization.json
│   │   └── run_benchmarks.py
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py
│   │   ├── api/
│   │   │   ├── __init__.py
│   │   │   ├── dependencies.py
│   │   │   ├── router.py
│   │   │   └── routes/
│   │   │       ├── __init__.py
│   │   │       ├── health.py
│   │   │       ├── incidents.py
│   │   │       ├── processes.py
│   │   │       ├── profilers.py
│   │   │       ├── sessions.py
│   │   │       ├── comparisons.py
│   │   │       └── ws.py
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   ├── capabilities.py
│   │   │   ├── config.py
│   │   │   ├── container.py
│   │   │   ├── exceptions.py
│   │   │   ├── lifespan.py
│   │   │   ├── logging.py
│   │   │   ├── session_manager.py
│   │   │   └── ws_manager.py
│   │   ├── models/
│   │   │   ├── __init__.py
│   │   │   └── schemas.py
│   │   ├── profiler/
│   │   │   ├── __init__.py
│   │   │   ├── async_profiler.py
│   │   │   ├── cprofile_runner.py
│   │   │   ├── differential.py
│   │   │   ├── external_pid.py
│   │   │   ├── flamegraph.py
│   │   │   ├── report_html.py
│   │   │   ├── resource_monitor.py
│   │   │   ├── simulator.py
│   │   │   ├── thread_profiler.py
│   │   │   └── watchdog.py
│   │   └── storage/
│   │       ├── __init__.py
│   │       ├── database.py
│   │       └── repository.py
│   ├── data/
│   │   └── .gitkeep
│   └── tests/
│       ├── __init__.py
│       ├── conftest.py
│       ├── test_async_profiler.py
│       ├── test_differential_profiling.py
│       ├── test_e2e_workflows.py
│       ├── test_health_and_capabilities.py
│       ├── test_hung_process_and_incidents.py
│       ├── test_performance_optimizations.py
│       ├── test_process_profiler.py
│       ├── test_storage_and_sessions.py
│       ├── test_thread_and_resource_profiler.py
│       └── test_websocket_streaming.py
└── frontend/
    ├── .env.example
    ├── index.html
    ├── package.json
    ├── postcss.config.js
    ├── tailwind.config.js
    ├── tsconfig.json
    ├── tsconfig.node.json
    ├── vite.config.ts
    ├── public/
    │   └── .gitkeep
    └── src/
        ├── App.tsx
        ├── main.tsx
        ├── testSetup.ts
        ├── vite-env.d.ts
        ├── __tests__/
        │   ├── Dashboard.test.tsx
        │   ├── DifferentialProfiling.test.tsx
        │   ├── IncidentMonitoring.test.tsx
        │   └── SessionsSnapshots.test.tsx
        ├── components/
        │   ├── AsyncAlertsPanel.tsx
        │   ├── CapabilitiesNotice.tsx
        │   ├── DifferentialFlamegraph.tsx
        │   ├── FlamegraphPanel.tsx
        │   ├── IncidentMonitoringPanel.tsx
        │   ├── MetricCards.tsx
        │   ├── ProcessSelectorPanel.tsx
        │   ├── ResourceCharts.tsx
        │   ├── StatusHeader.tsx
        │   └── ThreadDiagnosticsPanel.tsx
        ├── hooks/
        │   └── useLiveTelemetry.ts
        ├── pages/
        │   ├── DashboardPage.tsx
        │   ├── DifferentialProfilingPage.tsx
        │   └── SessionsSnapshotsPage.tsx
        ├── services/
        │   └── apiClient.ts
        ├── styles/
        │   └── index.css
        ├── types/
        │   └── telemetry.ts
        └── utils/
            └── formatters.ts
```

---

## Running the Complete Application Locally

### 1. Backend Setup & Server (Terminal 1)

```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env

cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Interactive OpenAPI docs: `http://127.0.0.1:8000/docs`

### 2. Frontend Setup & Dashboard (Terminal 2)

```powershell
cd frontend
npm install
Copy-Item .env.example .env.local
npm run dev
```

Open the dashboard at `http://localhost:5173`.

### 3. Running Tests, Benchmarks & Production Build

```powershell
# Backend tests (40 tests, including live Uvicorn & E2E workflows)
cd backend
.\.venv\Scripts\python.exe -m pytest -v

# Performance benchmarks, bottleneck demo, and report generation
cd backend
.\.venv\Scripts\python.exe benchmarks\run_benchmarks.py --label post-optimization --rounds 4 --requests 1500 --concurrency 8 --sample-ms 1000 --ws-interval-ms 2000 --output benchmarks\results_post_optimization.json
.\.venv\Scripts\python.exe benchmarks\demo_bottleneck_workflow.py --requests 35
.\.venv\Scripts\python.exe benchmarks\generate_report.py

# Frontend tests & production build (10 tests + tsc/vite)
cd frontend
npm test
npm run build
```

---

## Implemented REST & WebSocket Endpoints

| Group | Method & Path | Purpose |
| :--- | :--- | :--- |
| **Live Streaming** | `WS /api/v1/ws/metrics` | Real-time telemetry stream (2s default; supports `set_pid`, `set_interval`, `ping`) |
| **Health & Capabilities** | `GET /health`, `GET /api/v1/health` | Service health, SQLite WAL status, and async profiler status |
| | `GET /api/v1/capabilities` | Runtime Python, OS, `psutil`, and stack-sampling capabilities |
| **Process Discovery** | `GET /api/v1/processes` | Discover running Python processes |
| | `GET /api/v1/processes/{pid}` | Validate PID and return process metadata & sampling support |
| | `POST /api/v1/processes/{pid}/stack-samples` | Collect stack samples via supported mechanism (`501` if unsupported) |
| **Profilers** | `GET /api/v1/profiler/async` | Live `asyncio` tasks, event-loop lag, and blocker events |
| | `POST /api/v1/profiler/async/config` | Update async lag threshold and probe interval |
| | `POST /api/v1/profiler/async/simulate` | Run controlled blocking, non-blocking, and failing async tasks |
| | `GET /api/v1/profiler/threads` | Active Python threads, lifecycle counters, and thread dumps |
| | `GET /api/v1/profiler/resources` | System and process CPU, memory, thread, and uptime metrics |
| | `POST /api/v1/profiler/cprofile` | Bounded on-demand `cProfile` capture + flamegraph tree |
| **Sessions & Snapshots** | `POST /api/v1/sessions` | Start a profiling session targeting a validated PID |
| | `GET /api/v1/sessions` | List stored profiling sessions |
| | `GET /api/v1/sessions/{session_id}` | Retrieve session details, recent metrics, and snapshots |
| | `POST /api/v1/sessions/{session_id}/stop` | Stop an active profiling session |
| | `GET /api/v1/sessions/{session_id}/metrics` | Query persisted timestamped metrics for a session |
| | `POST /api/v1/snapshots` | Capture and persist a manual profiling snapshot |
| | `GET /api/v1/snapshots` | List persisted snapshots |
| | `GET /api/v1/snapshots/{snapshot_id}` | Retrieve a specific snapshot by ID |
| | `GET /api/v1/snapshots/{snapshot_id}/export` | Download diagnostic snapshot as standalone JSON or HTML |
| **Differential Profiling** | `POST /api/v1/comparisons` | Compare baseline and comparison sessions and persist findings |
| | `GET /api/v1/comparisons` | List persisted comparison history |
| | `GET /api/v1/comparisons/{comparison_id}` | Retrieve full comparison analysis and diff flamegraph |
| | `GET /api/v1/comparisons/{comparison_id}/report` | Download standalone HTML comparison report |
| **Incidents & Watchdog** | `GET /api/v1/incidents/targets` | List registered process/health-check watch targets |
| | `POST /api/v1/incidents/targets` | Register a watch target with timeout and cooldown bounds |
| | `DELETE /api/v1/incidents/targets/{target_id}` | Remove a watch target |
| | `POST /api/v1/incidents/targets/{target_id}/check` | Trigger an immediate bounded health check probe |
| | `GET /api/v1/incidents` | List incidents with status, PID, and search filters |
| | `GET /api/v1/incidents/{incident_id}` | Retrieve incident detail and linked diagnostic snapshot |
| | `POST /api/v1/incidents/{incident_id}/status` | Transition incident lifecycle (`detected`, `investigating`, `recovered`) |

---

## Quality Assurance & Validation

An isolated automated product QA and acceptance audit covering browser UI responsiveness (desktop, tablet, mobile), customer input validation, WebSocket streaming, profiling diagnostics, differential regression detection, hung-process watchdog recovery, security/XSS hygiene, performance benchmarks, clean setup, and an end-to-end bottleneck demonstration has been completed under [`qa/`](qa/README.md):

- **Acceptance Suite Results:** **64 checks executed — 63 passed, 0 failed, 1 blocked** (remote cloud/TLS deployment is blocked because staging host/cloud credentials are unavailable in this local workspace; local Vite production preview with WebSocket streaming passed).
- **Automated Regression & Build Verification:** **40 backend tests** (`pytest` + `HTTPX` + live Uvicorn E2E) pass, **10 frontend tests** (`Vitest` + React Testing Library) pass, and the production build (`tsc -b && vite build`) succeeds.
- **Overhead Assessment:** Steady-state live monitoring (`1,000 ms` session / `2,000 ms` WebSocket cadence) runs within single-machine scheduler variance, whereas continuous `cProfile` and high-frequency SQLite persistence exceed 2% throughput degradation; universal sub-2% overhead is not claimed across all modes.
- **QA Reports & Catalogs:**
  - [Final QA & Product Acceptance Report](qa/FINAL_QA_REPORT.md) — Executive summary, section totals, database/API evidence, and verdict.
  - [Defect Register](qa/DEFECT_REGISTER.md) — Documented defects (`DEF-01`–`DEF-03`) with preserved pre-fix evidence, safe fixes, and post-fix verification.
  - [Product Input / Output Catalog](qa/PRODUCT_INPUT_OUTPUT_CATALOG.md) — Complete customer input validation matrix and verified API/UI responses.
  - [Performance Validation Report](qa/PERFORMANCE_VALIDATION_REPORT.md) — Multi-round throughput, latency percentile (`avg`, `p50`, `p95`, `p99`), CPU/memory, and stability measurements.

---

## Documentation

- [Requirements Specification](docs/requirements.md) — Functional and non-functional requirements, constraints, and scope.
- [System Architecture](docs/architecture.md) — Component boundaries, profiling strategy, WebSocket streaming, and design trade-offs.
- [Development Log](docs/DEVELOPMENT_LOG.md) — Chronological engineering log of milestones, decisions, and verified test runs.
- [Performance Report](docs/PERFORMANCE_REPORT.md) — Pre/post optimization microbenchmarks, live Uvicorn & ASGI throughput/latency results, and `< 2%` target assessment.
- [Backend Setup & Capabilities](backend/README.md) — Environment compatibility matrix and local backend commands.
