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

