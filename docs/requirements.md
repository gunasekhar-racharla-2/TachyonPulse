# TachyonPulse — Requirements Specification

## 1. Project Overview

**TachyonPulse** (Zero-Overhead Production Async & Thread Profiler) provides real-time and historical visibility into Python 3.12+ application performance—specifically targeting `asyncio` event-loop stalls, thread contention, process resource consumption, and CPU hotspots—while keeping steady-state profiling overhead minimal.

---

## 2. Functional Requirements

### FR-1: Process & System Telemetry (`psutil`)
- Collect process-level metrics including CPU utilization (%), resident/virtual memory usage, active OS thread count, and open file descriptors/handles.
- Support configurable sampling intervals (e.g., 250 ms – 5000 ms).

### FR-2: `asyncio` Event Loop Profiling
- Measure event-loop scheduling lag by comparing scheduled wake-up intervals against monotonic clock elapsed time (`time.perf_counter()`).
- Inspect active `asyncio` tasks (`asyncio.all_tasks()`), capturing task names, states, coroutine names, and stack summaries where available.
- Detect event-loop stalls exceeding configurable warning/critical latency thresholds.

### FR-3: Thread & Concurrency Inspection (`threading`)
- Enumerate active Python threads (`threading.enumerate()`), capturing thread IDs, names, daemon status, and alive state.
- Sample thread call stacks via `sys._current_frames()` to surface threads blocked on I/O, locks, or CPU-bound work.

### FR-4: On-Demand & Threshold-Triggered `cProfile` Capture
- Allow users to start and stop bounded `cProfile` capture sessions via API/UI.
- Support optional automatic trigger rules (e.g., trigger a short `cProfile` window when event-loop lag or CPU crosses a defined threshold, subject to cooldown guards).
- Parse and store top function records (function name, file/line, call count, total time, cumulative time).

### FR-5: Persistence & Backend API (`SQLite` + `FastAPI`)
- Persist profiling sessions, time-series telemetry samples, thread snapshots, and `cProfile` summaries in SQLite.
- Provide FastAPI REST endpoints to:
  - Inspect system health and profiler status.
  - Start, stop, and configure profiling sessions.
  - Query time-series telemetry by time range and session ID.
  - Retrieve thread snapshots and `cProfile` hotspot reports.
- Provide a real-time or near-real-time delivery mechanism (WebSocket, SSE, or efficient polling) for live dashboard updates.

### FR-6: Visualization Dashboard (`React` + `Vite` + `Tailwind CSS` + `Recharts`)
- Display live process CPU, memory, and event-loop lag time-series charts using Recharts.
- Display active `asyncio` task counts and thread state/stack inspection views.
- Display historical session comparisons and `cProfile` hotspot tables/charts.

---

## 3. Non-Functional Requirements

### NFR-1: Low Production Overhead
- Idle / steady-state sampling must avoid continuous `sys.settrace` or permanent `cProfile` hooks.
- Profiling collection overhead should remain negligible relative to target application workloads under normal sampling intervals.

### NFR-2: Fault Isolation & Stability
- Any exception inside a telemetry collector or storage writer must be caught, logged, and isolated so it never crashes the host process or target event loop.
- Database growth must be bounded via configurable retention policies or session limits.

### NFR-3: Observability & Testability
- All core profiler components, storage repositories, and FastAPI routes must be covered by automated `pytest` tests.
- Overhead and concurrency behavior (e.g., detecting an intentional blocking `time.sleep` inside an `asyncio` coroutine) must be verifiable with deterministic tests.

### NFR-4: Code Quality & Maintainability
- Python 3.12+ type annotations across backend modules and Pydantic models for API boundaries.
- Clean separation between collection, persistence, API transport, and frontend presentation.

---

## 4. Constraints & Initial Scope Boundaries

- **Target Runtime:** Python 3.12+ single-process runtime inspection (multi-node distributed tracing is out of scope for the initial version).
- **Database:** Local SQLite storage only; no external time-series database required for the initial milestone.
- **Authenticity Rule:** All displayed metrics must originate from real runtime collectors and SQLite records—never hardcoded or simulated data.
