# TachyonPulse

**Zero-Overhead Production Async & Thread Profiler**

TachyonPulse is a Python 3.12+ runtime observability and profiling platform designed to diagnose `asyncio` event-loop lag, thread contention, CPU hotspots, and process resource usage.

---

## Project Status

- **Project foundation:** Complete (`backend/`, `frontend/` scaffolding, `docs/`, `.gitignore`).
- **Core FastAPI backend:** Implemented with structured JSON logging, typed exception handlers, CORS configuration, and lifespan management.
- **Process discovery and PID validation:** Implemented via `psutil` with OS permission checks and terminated-process handling.
- **Async task and event-loop monitoring:** Implemented with background lag probing, configurable blocker thresholds, task lifecycle tracking, safe exception capture, and a controlled workload simulator.
- **Thread profiling:** Implemented with thread-safe enumeration, lifecycle tracking, and `sys._current_frames()` stack dumps.
- **CPU and memory monitoring:** Implemented via `psutil` for system-wide and process-level metrics.
- **SQLite persistence:** Implemented with WAL mode (for file-backed databases), foreign keys, busy timeout, and repository operations.
- **Profiling session management:** Implemented with background sampling loops and automatic stop on target process termination.
- **REST API endpoints:** Implemented under `/api/v1` (plus `/health`) with Pydantic v2 validation.
- **Automated backend tests:** **17 backend tests currently pass** (`pytest` + `HTTPX`).

---

## Current Limitations

- **External PID stack sampling requires a supported sampling mechanism:** Out-of-process stack frame collection relies on Python 3.15 `profiling.sampling` or `py-spy` being available; without one, external PIDs support metadata and resource inspection only, and stack-sample attachment returns `501 Not Implemented`.
- **Python 3.15 Tachyon profiling API is unavailable in the current Python 3.14.2 environment:** Verified dynamically via runtime capability checks (`profiling.sampling` is not present on Python 3.14.2).
- **React frontend is not yet implemented:** `frontend/` currently contains the directory scaffolding only; no UI application, build manifest, or dashboard components have been built yet.
- **Profiling overhead must be benchmarked before making performance claims:** Collectors report measured `collection_overhead_ms` and `profiler_overhead_ms` per sample, but formal overhead benchmarking against production workloads has not yet been completed.

---

## Technology Stack

| Layer | Technologies | Status |
| :--- | :--- | :--- |
| **Runtime & Profiling** | Python 3.12+ (tested on 3.14.2), `asyncio`, `threading`, `psutil`, `cProfile` | Implemented |
| **Backend API** | FastAPI, Uvicorn, Pydantic v2 | Implemented |
| **Storage** | SQLite (WAL mode) | Implemented |
| **Testing** | `pytest`, `pytest-asyncio`, `HTTPX` | Implemented (17 passing) |
| **Frontend** | React, Vite, Tailwind CSS, Recharts | Planned (scaffolding only) |

---

## Project Structure

```text
Tachyonpulse/
├── .gitignore
├── README.md
├── docs/
│   ├── architecture.md
│   ├── DEVELOPMENT_LOG.md
│   └── requirements.md
├── backend/
│   ├── .env.example
│   ├── pytest.ini
│   ├── README.md
│   ├── requirements.txt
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
│   │   │       ├── processes.py
│   │   │       ├── profilers.py
│   │   │       └── sessions.py
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   ├── capabilities.py
│   │   │   ├── config.py
│   │   │   ├── container.py
│   │   │   ├── exceptions.py
│   │   │   ├── lifespan.py
│   │   │   ├── logging.py
│   │   │   └── session_manager.py
│   │   ├── models/
│   │   │   ├── __init__.py
│   │   │   └── schemas.py
│   │   ├── profiler/
│   │   │   ├── __init__.py
│   │   │   ├── async_profiler.py
│   │   │   ├── cprofile_runner.py
│   │   │   ├── external_pid.py
│   │   │   ├── resource_monitor.py
│   │   │   ├── simulator.py
│   │   │   └── thread_profiler.py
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
│       ├── test_health_and_capabilities.py
│       ├── test_process_profiler.py
│       ├── test_storage_and_sessions.py
│       └── test_thread_and_resource_profiler.py
└── frontend/                      # Planned React + Vite + Tailwind + Recharts UI (scaffolding only)
    ├── public/
    │   └── .gitkeep
    └── src/
        ├── components/
        │   └── .gitkeep
        ├── hooks/
        │   └── .gitkeep
        ├── pages/
        │   └── .gitkeep
        ├── services/
        │   └── .gitkeep
        ├── styles/
        │   └── .gitkeep
        └── utils/
            └── .gitkeep
```

---

## Backend Installation & Usage

See [backend/README.md](backend/README.md) for the full Python version capability matrix.

### Setup (Windows PowerShell)

```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
```

### Run the FastAPI Server

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Interactive OpenAPI docs are served at `http://127.0.0.1:8000/docs`.

### Run Backend Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Implemented REST API Endpoints

| Group | Method & Path | Purpose |
| :--- | :--- | :--- |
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
| | `POST /api/v1/profiler/cprofile` | Bounded on-demand `cProfile` capture (optionally persisted) |
| **Sessions & Snapshots** | `POST /api/v1/sessions` | Start a profiling session targeting a validated PID |
| | `GET /api/v1/sessions` | List stored profiling sessions |
| | `GET /api/v1/sessions/{session_id}` | Retrieve session details, recent metrics, and snapshots |
| | `POST /api/v1/sessions/{session_id}/stop` | Stop an active profiling session |
| | `GET /api/v1/sessions/{session_id}/metrics` | Query persisted timestamped metrics for a session |
| | `POST /api/v1/snapshots` | Capture and persist a manual profiling snapshot |
| | `GET /api/v1/snapshots` | List persisted snapshots |
| | `GET /api/v1/snapshots/{snapshot_id}` | Retrieve a specific snapshot by ID |

---

## Documentation

- [Requirements Specification](docs/requirements.md) — Functional and non-functional requirements, constraints, and scope.
- [System Architecture](docs/architecture.md) — Component boundaries, profiling strategy, data flow, and architectural trade-offs.
- [Development Log](docs/DEVELOPMENT_LOG.md) — Chronological engineering log of milestones, decisions, and verified test runs.
- [Backend Setup & Capabilities](backend/README.md) — Environment compatibility matrix and local backend commands.
#   T a c h y o n p u l s e  
 