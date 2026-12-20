# TachyonPulse

**Zero-Overhead Production Async & Thread Profiler**

TachyonPulse is a Python 3.12+ runtime observability and profiling platform designed to diagnose `asyncio` event-loop lag, thread contention, CPU hotspots, and process resource usage in real time.

---

Project Overview

TachyonPulse is a runtime observability and profiling platform built to monitor application performance. It provides real-time system metrics, async and thread profiling, performance comparisons, incident monitoring, and diagnostic reporting through a Python FastAPI backend and React dashboard.

The project focuses on identifying performance bottlenecks, monitoring resource utilization, and helping developers investigate application issues efficiently.
## Project Status

- **Project foundation:** Complete (`backend/`, `frontend/`, `docs/`, `.gitignore`).
- **Core FastAPI backend & profiler engine:** Implemented (`psutil`, `asyncio`, `threading`, `cProfile`, SQLite WAL persistence, session management, and REST APIs).
- **Real-time WebSocket streaming:** Implemented via `WS /api/v1/ws/metrics` (`LiveStreamManager`), streaming system/process CPU, memory, thread diagnostics, event-loop lag, blocker alerts, and live flamegraphs every 2 seconds (configurable) with multi-client safety and graceful shutdown.
- **Interactive React dashboard:** Implemented using React, Vite, Tailwind CSS, Recharts, and D3 (`FlamegraphPanel`), featuring live metric cards, CPU/memory/lag charts, D3 flamegraph zooming/search, process selector/filtering, expandable thread stack traces, and event-loop blocker alerts + workload simulator.
- **Differential profiling & regression detection:** Implemented across backend (`DifferentialProfiler`, SQLite `session_comparisons`, standalone HTML report generator) and frontend (`DifferentialProfilingPage`, `DifferentialFlamegraph`), comparing two stored profiling sessions across function-level timings, call counts, CPU, memory, and event-loop lag with configurable thresholds.
- **Hung process detection & automated diagnostic snapshots:** Implemented via `HungProcessMonitor` (`backend/app/profiler/watchdog.py`), SQLite `incidents` and persistent `watch_targets` tables (surviving backend restarts), cooldown-guarded deduplication, lifecycle tracking (`detected` -> `investigating` -> `recovered`), standalone JSON/HTML snapshot exports, WebSocket `active_incidents` alerts, and `IncidentMonitoringPanel` with discovered-PID quick-pick in the React dashboard.
- **Historical Sessions & Diagnostic Snapshots Browser:** Implemented via `SessionsSnapshotsPage` (`frontend/src/pages/SessionsSnapshotsPage.tsx`), enabling session lifecycle management (`create`, `stop`, `list`, `session detail` metric timelines + aggregated `SessionMetricSummary` KPI cards), standalone JSON/HTML session exports (`GET /api/v1/sessions/{id}/export`), one-click **Compare Session** handoff to Differential Profiling, manual snapshot capture, structured `cProfile`/thread/async/capability inspection, and Raw JSON toggle.
- **Customer Readiness & Developer Polish (Phase 8):** Added dismissible interactive `OnboardingBanner` explaining in-process vs. external PID profiling modes, Windows `.venv` `LAUNCHER` vs. `WORKER` `ppid` process hierarchy hints, external CPU `Warming up` baseline disclosure, enriched `AsyncBlockerEvent` coroutine names, root-cause attribution (`cpu_self_time`, `call_amplification`, `downstream_wait`) on differential findings, active-vs-idle thread stack sorting + **Copy Stack**, `?view=` URL reload synchronization, `scripts/start_dev.ps1` dev launcher, and reverse-proxy `wss://` deployment documentation.
- **Performance audit, benchmarking & overhead optimization:** Implemented reproducible microbenchmarks, deterministic in-process ASGI benchmarks, multi-round live Uvicorn HTTP/WS/`cProfile` benchmarks, and a full bottleneck->fix->comparison demonstration (`backend/benchmarks/`), plus Vite bundle code-splitting. Full results are documented in [Performance Comparison Report](docs/PERFORMANCE_REPORT.md), [Phase 8 Test Report](docs/PHASE8_TEST_REPORT.md), and [Phase 10 Performance Report](docs/PHASE10_PERFORMANCE_REPORT.md).
- **Security hardening, authentication & multi-user readiness (Phase 10):** Implemented scrypt user accounts & roles (`viewer`, `operator`, `admin`), HMAC-SHA256 bearer tokens with expiry & revocation, SHA-256 hashed scoped API keys (`tpk_...`), `owner_id` tenant isolation (`404` on cross-user access) with `legacy_unowned` migration & audited admin claims, PID authorization/redaction, atomic active-session/snapshot quotas, mandatory REST auth across all operational endpoints, single-use 30-second WebSocket tickets (`POST /api/v1/auth/ws-ticket`), Origin validation, watchdog SSRF defenses (blocking internal/loopback/metadata hosts + pinned-IP HTTPS TLS SNI/SAN verification), SQLite rate limiting (`429`), pure-ASGI chunked request body caps (`413`), structured security audit logs, and React in-memory auth UI (`LoginView`, `AccessSecurityPage`, authenticated Blob downloads, and role-aware controls).
- **End-to-end validation & automated tests:** **94 backend tests** (`pytest` + `HTTPX` + live Uvicorn security/E2E) and **20 frontend tests** (`Vitest` + React Testing Library) pass, `npx tsc --noEmit` and `npm run build` (`tsc -b && vite build`) succeed, and Phase 10 Day 6 headless Chrome Playwright E2E passes **10/10** customer workflows (`0` console/page errors, `0px` desktop/mobile overflow). Historical Task 1–7 QA audit (**64 checks executed: 63 passed, 0 failed, 1 blocked**) is preserved under `qa/`.

---

## Current Limitations

- **External PID stack sampling requires a supported sampling mechanism:** Out-of-process stack frame collection requires Python 3.15 `profiling.sampling` or `py-spy`; without one, external PIDs support `psutil` metadata and resource streaming only, and stack-sample attachment returns `501 Not Implemented`.
- **Python 3.15 Tachyon profiling API is unavailable in the current Python 3.14.2 environment:** Probed dynamically via `/api/v1/capabilities`.
- **Function-level comparison requires `cProfile` snapshots:** Sessions containing only `resource`/`async` metrics (or manual snapshots without `cProfile`) honestly report partial/incompatible function comparison status while still comparing available session-level metrics (or falling back to thread-dump differential flamegraphs where available).
- **Profiling overhead depends on sampling configuration:** Under Phase 10 solo live Uvicorn benchmarks (`250` reqs/round, `4` workers), lightweight authenticated `/api/v1/auth/me` vs `/health` (`-0.49%`) and session + WebSocket telemetry (`-1.02%`) fell within single-machine scheduler variance (`CV 7.14%`–`11.84%`), while active `1,000 ms` session monitoring showed `+14.93%` and active `1.5s` `cProfile` instrumentation caused **`+36.95%`** throughput degradation (p50 `7.37 ms` → `17.56 ms`). Universal `< 2%` profiling overhead is **not** claimed. See [Phase 10 Performance Report](docs/PHASE10_PERFORMANCE_REPORT.md).
- **Memory-only browser sessions:** Access tokens live solely in JavaScript memory (never `localStorage`, `sessionStorage`, or URLs) and clear on full browser reload; no `HttpOnly` refresh-cookie endpoint currently exists.
- **Remote cloud / public TLS deployment not verified:** Local loopback HTTPS/WSS guidance is documented, but public cloud reverse-proxy deployment has not been executed in this workspace.

---

## Technology Stack

| Layer | Technologies | Status |
| :--- | :--- | :--- |
| **Runtime & Profiling** | Python 3.12+ (tested on 3.14.2), `asyncio`, `threading`, `psutil`, `cProfile` | Implemented |
| **Backend API & Streaming** | FastAPI, Uvicorn, Pydantic v2, WebSockets | Implemented |
| **Storage** | SQLite (WAL mode) | Implemented |
| **Frontend** | React 18, TypeScript, Vite, Tailwind CSS, Recharts, D3, Lucide | Implemented |
| **Testing** | `pytest`, `pytest-asyncio`, `HTTPX`, `Vitest`, `@testing-library/react`, Playwright | Implemented (94 backend + 20 frontend passing) |

---

## Project Structure

```text
Tachyonpulse/
├── .gitignore
├── README.md
├── scripts/
│   └── start_dev.ps1
├── docs/
│   ├── architecture.md
│   ├── DEVELOPMENT_LOG.md
│   ├── PERFORMANCE_REPORT.md
│   ├── PHASE8_IMPLEMENTATION_REPORT.md
│   ├── PHASE8_TEST_REPORT.md
│   ├── PHASE10_QA_PLAN.md
│   ├── PHASE10_FINAL_QA_REPORT.md
│   ├── PHASE10_SECURITY_REPORT.md
│   ├── PHASE10_PERFORMANCE_REPORT.md
│   ├── PHASE10_DEFECT_REGISTER.md
│   ├── PHASE10_CUSTOMER_ACCEPTANCE_REPORT.md
│   ├── PHASE10_SUBMISSION_READINESS.md
│   ├── PHASE10_SECURITY_ARCHITECTURE.md
│   ├── PHASE10_ENDPOINT_SECURITY_MATRIX.md
│   ├── PHASE10_WEBSOCKET_SECURITY.md
│   ├── PHASE10_FRONTEND_AUTH_GUIDE.md
│   ├── PHASE10_THREAT_MODEL.md
│   ├── PRODUCT_AUDIT.md
│   ├── PRODUCT_IMPROVEMENT_PLAN.md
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
│   │   │       ├── auth.py
│   │   │       ├── health.py
│   │   │       ├── incidents.py
│   │   │       ├── processes.py
│   │   │       ├── profilers.py
│   │   │       ├── sessions.py
│   │   │       ├── comparisons.py
│   │   │       └── ws.py
│   │   ├── auth/
│   │   │   ├── __init__.py
│   │   │   ├── security.py
│   │   │   └── service.py
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   ├── audit.py
│   │   │   ├── capabilities.py
│   │   │   ├── config.py
│   │   │   ├── container.py
│   │   │   ├── exceptions.py
│   │   │   ├── lifespan.py
│   │   │   ├── logging.py
│   │   │   ├── rate_limit.py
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
│   │   │   ├── ssrf.py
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
        │   ├── AuthAndSecurity.test.tsx
        │   ├── Dashboard.test.tsx
        │   ├── DifferentialProfiling.test.tsx
        │   ├── IncidentMonitoring.test.tsx
        │   └── SessionsSnapshots.test.tsx
        ├── auth/
        │   └── AuthContext.tsx
        ├── components/
        │   ├── AsyncAlertsPanel.tsx
        │   ├── CapabilitiesNotice.tsx
        │   ├── DifferentialFlamegraph.tsx
        │   ├── FlamegraphPanel.tsx
        │   ├── IncidentMonitoringPanel.tsx
        │   ├── LoginView.tsx
        │   ├── MetricCards.tsx
        │   ├── OnboardingBanner.tsx
        │   ├── ProcessSelectorPanel.tsx
        │   ├── ResourceCharts.tsx
        │   ├── StatusHeader.tsx
        │   └── ThreadDiagnosticsPanel.tsx
        ├── hooks/
        │   └── useLiveTelemetry.ts
        ├── pages/
        │   ├── AccessSecurityPage.tsx
        │   ├── DashboardPage.tsx
        │   ├── DifferentialProfilingPage.tsx
        │   └── SessionsSnapshotsPage.tsx
        ├── services/
        │   ├── apiClient.ts
        │   └── authTokenStore.ts
        ├── styles/
        │   └── index.css
        ├── types/
        │   ├── auth.ts
        │   └── telemetry.ts
        └── utils/
            └── formatters.ts
```

---

## Running the Complete Application Locally

### Option A: One-Command Launcher (Windows PowerShell)

Once `backend\.venv` (`pip install -r backend\requirements.txt`) and `frontend\node_modules` (`npm install`) are installed:

```powershell
.\scripts\start_dev.ps1
```

This initializes missing `.env` files non-destructively from `.env.example`, launches FastAPI (`http://127.0.0.1:8000`) and Vite (`http://127.0.0.1:5173`), and terminates both cleanly on `Ctrl+C`.

### Option B: Manual Two-Terminal Setup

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
# Backend tests (94 tests, including Phase 10 security, SSRF, WS tickets, quotas & live Uvicorn E2E)
cd backend
.\.venv\Scripts\python.exe -m pytest -v

# Performance benchmarks, bottleneck demo, and report generation
cd backend
.\.venv\Scripts\python.exe benchmarks\run_benchmarks.py --label post-optimization --rounds 4 --requests 1500 --concurrency 8 --sample-ms 1000 --ws-interval-ms 2000 --output benchmarks\results_post_optimization.json
.\.venv\Scripts\python.exe benchmarks\demo_bottleneck_workflow.py --requests 35
.\.venv\Scripts\python.exe benchmarks\generate_report.py

# Frontend tests, type check & production build (20 tests + tsc/vite)
cd frontend
npm test -- --run
npx tsc --noEmit
npm run build
```

---

## Production Deployment (Nginx / Caddy & Secure `wss://` WebSockets)

TachyonPulse inspects its active ASGI worker (`sys._current_frames()`, asyncio event loop) and runs an automated watchdog scheduler backed by SQLite WAL. Deploy **one backend worker (`--workers 1`)** per monitored service instance behind a TLS-terminating reverse proxy:

1. **Backend configuration (`backend/.env`):**
   ```env
   TACHYON_ENVIRONMENT=production
   TACHYON_CORS_ORIGINS=["https://profiler.example.com"]
   TACHYON_WS_DEFAULT_INTERVAL_MS=2000
   ```
   Launch Uvicorn behind your proxy:
   ```bash
   uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips='127.0.0.1'
   ```
2. **Frontend production build (`frontend/.env.production`):**
   ```env
   VITE_API_BASE_URL=https://profiler.example.com
   VITE_WS_BASE_URL=wss://profiler.example.com
   ```
   Build static assets with `npm run build` (`frontend/dist/`).
3. **Nginx reverse proxy (`wss://` Upgrade + Long-Lived Stream Timeouts):**
   ```nginx
   server {
       listen 443 ssl http2;
       server_name profiler.example.com;

       root /var/www/tachyonpulse/dist;
       index index.html;

       location / {
           try_files $uri $uri/ /index.html;
       }

       location /api/ {
           proxy_pass http://127.0.0.1:8000;
           proxy_http_version 1.1;
           proxy_set_header Host $host;
           proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
           proxy_set_header X-Forwarded-Proto $scheme;
           proxy_set_header Upgrade $http_upgrade;
           proxy_set_header Connection "upgrade";
           proxy_read_timeout 3600s;
           proxy_send_timeout 3600s;
       }
   }
   ```
4. **Caddy reverse proxy (`Caddyfile`, automatic HTTPS + WebSockets):**
   ```caddyfile
   profiler.example.com {
       handle /api/* {
           reverse_proxy 127.0.0.1:8000
       }
       handle {
           root * /var/www/tachyonpulse/dist
           try_files {path} /index.html
           file_server
       }
   }
   ```

---

## Implemented REST & WebSocket Endpoints

All operational REST endpoints require valid `Authorization: Bearer <token>` or `X-API-Key: tpk_...` credentials. Only `GET /health`, `GET /api/v1/health`, `POST /api/v1/auth/bootstrap` (one-time), and `POST /api/v1/auth/login` are unauthenticated. `WS /api/v1/ws/metrics` requires an allowed `Origin` and a single-use ticket (`?ticket=ws1_...`).

| Group | Method & Path | Purpose |
| :--- | :--- | :--- |
| **Live Streaming** | `WS /api/v1/ws/metrics` | Real-time telemetry stream (2s default; single-use ticket required; supports `set_pid`, `set_interval`, `ping`) |
| **Auth, Keys & Admin** | `POST /api/v1/auth/bootstrap`, `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me` | One-time admin bootstrap, sign-in, token revocation, and current principal |
| | `POST /api/v1/auth/ws-ticket` | Issue short-lived (30s) single-use WebSocket ticket |
| | `POST/GET /api/v1/auth/api-keys`, `DELETE /api/v1/auth/api-keys/{key_id}` | Scoped `tpk_...` API key lifecycle (one-time secret, SHA-256 hash storage) |
| | `GET/POST /api/v1/auth/users`, `PATCH /api/v1/auth/users/{user_id}` | Admin-only user account provisioning and status management |
| | `GET /api/v1/auth/legacy/summary`, `POST /api/v1/auth/legacy/claim` | Admin-only `legacy_unowned` summary and audited ownership claim |
| **Health & Capabilities** | `GET /health`, `GET /api/v1/health` | Public service health, SQLite WAL status, and async profiler status |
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
| | `GET /api/v1/sessions/{session_id}` | Retrieve session details, aggregated `summary`, recent metrics, and snapshots |
| | `GET /api/v1/sessions/{session_id}/export` | Download profiling session summary & timeline as JSON or standalone HTML |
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

- **Historical Task 1–7 Acceptance Suite Results:** **64 checks executed — 63 passed, 0 failed, 1 blocked** (remote cloud/TLS deployment blocked because no staging host/cloud credentials exist in this local workspace).
- **Phase 10 Automated Regression & Build Verification:** **94 backend tests** (`pytest` + `HTTPX` + live Uvicorn E2E, `1` warning) pass, **20 frontend tests** (`Vitest` + React Testing Library across 5 files) pass, `npx tsc --noEmit` exits `0`, and `npm run build` (`tsc -b && vite build`) succeeds.
- **Phase 10 Customer Acceptance E2E:** **10/10** workflows passed in headless Chrome Playwright against live Uvicorn + Vite (`0` console errors, `0` page errors, `0px` horizontal overflow at `1440×900` and `390×844`).
- **Overhead Assessment:** Steady-state live monitoring and HMAC bearer auth often fall within single-machine scheduler variance, whereas active `cProfile` (`+36.95%` in Phase 10 solo live run) and high-frequency SQLite persistence exceed 2% throughput degradation; universal sub-2% overhead is **not** claimed.
- **Historical QA Reports & Catalogs (Task 1–7):**
  - [Final QA & Product Acceptance Report](qa/FINAL_QA_REPORT.md) — Executive summary, section totals, database/API evidence, and verdict.
  - [Defect Register](qa/DEFECT_REGISTER.md) — Documented defects (`DEF-01`–`DEF-03`) with preserved pre-fix evidence, safe fixes, and post-fix verification.
  - [Product Input / Output Catalog](qa/PRODUCT_INPUT_OUTPUT_CATALOG.md) — Complete customer input validation matrix and verified API/UI responses.
  - [Performance Validation Report](qa/PERFORMANCE_VALIDATION_REPORT.md) — Multi-round throughput, latency percentile (`avg`, `p50`, `p95`, `p99`), CPU/memory, and stability measurements.
- **Phase 10 Day 6 QA, Security & Readiness Reports:**
  - [Phase 10 QA Plan](docs/PHASE10_QA_PLAN.md) — Scope, environment versions, stage plan, and safety rules.
  - [Phase 10 Final QA Report](docs/PHASE10_FINAL_QA_REPORT.md) — Full regression, route audit, security, reliability, performance, and E2E summary.
  - [Phase 10 Security Report](docs/PHASE10_SECURITY_REPORT.md) — Auth, RBAC, IDOR, API key, WebSocket ticket, SSRF, `413`, and `429` acceptance matrix.
  - [Phase 10 Performance Report](docs/PHASE10_PERFORMANCE_REPORT.md) — Solo live Uvicorn multi-round benchmarks, overhead attribution, and `< 2%` assessment.
  - [Phase 10 Defect Register](docs/PHASE10_DEFECT_REGISTER.md) — Minor observations, resolutions, and documented limitations.
  - [Phase 10 Customer Acceptance Report](docs/PHASE10_CUSTOMER_ACCEPTANCE_REPORT.md) — 10-workflow headless Chrome results and evidence paths.
  - [Phase 10 Submission Readiness](docs/PHASE10_SUBMISSION_READINESS.md) — Readiness checklist and overall verdict (**READY WITH LIMITATIONS**).

---

## Documentation

- [Requirements Specification](docs/requirements.md) — Functional and non-functional requirements, constraints, and scope.
- [System Architecture](docs/architecture.md) — Component boundaries, profiling strategy, WebSocket streaming, and design trade-offs.
- [Development Log](docs/DEVELOPMENT_LOG.md) — Chronological engineering log of milestones, decisions, and verified test runs.
- [Performance Report](docs/PERFORMANCE_REPORT.md) — Pre/post optimization microbenchmarks, live Uvicorn & ASGI throughput/latency results, and `< 2%` target assessment.
- [Phase 8 Product Audit](docs/PRODUCT_AUDIT.md) — Complete 14-area customer & engineering readiness audit.
- [Phase 8 Improvement Plan](docs/PRODUCT_IMPROVEMENT_PLAN.md) — Prioritized P0–P3 roadmap and technical designs.
- [Phase 8 Implementation Report](docs/PHASE8_IMPLEMENTATION_REPORT.md) — Detailed Phase 8 implementation summary, defects resolved, changed files, and before/after UI evidence.
- [Phase 8 Test & Verification Report](docs/PHASE8_TEST_REPORT.md) — Post-edit unit/integration tests, real restart persistence, browser E2E, and benchmark results.
- [Phase 10 Security Architecture](docs/PHASE10_SECURITY_ARCHITECTURE.md) — Authentication, tenant isolation, API key, and hardening design.
- [Phase 10 Endpoint Security Matrix](docs/PHASE10_ENDPOINT_SECURITY_MATRIX.md) — Complete 46 REST + 1 WebSocket route security matrix.
- [Phase 10 WebSocket Security](docs/PHASE10_WEBSOCKET_SECURITY.md) — Single-use ticket handshake, Origin validation, and control authorization.
- [Phase 10 Frontend Auth Guide](docs/PHASE10_FRONTEND_AUTH_GUIDE.md) — In-memory session lifecycle, Blob downloads, and RBAC UI behavior.
- [Phase 10 Threat Model](docs/PHASE10_THREAT_MODEL.md) — Threat analysis and mitigations.
- [Backend Setup & Capabilities](backend/README.md) — Environment compatibility matrix and local backend commands.
