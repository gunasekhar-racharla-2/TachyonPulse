# TachyonPulse — System Architecture

## 1. Architectural Principles

TachyonPulse is designed around a core constraint of production profiling: **measurement must not materially degrade the system under observation**.

1. **Tiered Instrumentation Strategy:**
   - **Always-on / Low-frequency Sampling:** Measure `asyncio` event-loop scheduling lag, active task counts, thread states, and `psutil` process metrics at bounded intervals without installing Python trace hooks (`sys.settrace`).
   - **Gated / On-Demand Deterministic Profiling:** Enable `cProfile` only during explicitly requested windows or short threshold-triggered bursts, keeping steady-state CPU overhead near zero.
2. **Decoupled Pipeline:** Collection, in-memory buffering, SQLite persistence, and HTTP API serving are separated so slow disk I/O or UI polling never blocks the profiled event loop or worker threads.
3. **Fail-Safe Operation:** Profiler collectors must isolate exceptions internally and enforce bounded memory/disk retention so diagnostics cannot destabilize host workloads.

---

## 2. High-Level Component Diagram

```mermaid
flowchart LR
    subgraph Runtime["Python 3.12+ Target Runtime"]
        EL["asyncio Event Loop"]
        TH["threading Worker Threads"]
        OS["OS Process (psutil)"]
    end

    subgraph Collectors["backend/app/profiler"]
        LP["Loop Lag & Task Probe"]
        TS["Thread Stack Sampler"]
        PS["Process Telemetry Collector"]
        CP["Gated cProfile Runner"]
    end

    subgraph Core["backend/app/core & storage"]
        COORD["Profiler Coordinator & Ring Buffer"]
        DB[("SQLite (WAL Mode)")]
    end

    subgraph API["backend/app/api"]
        FAST["FastAPI REST / Stream Endpoints"]
    end

    subgraph UI["frontend/src (React + Vite + Tailwind + Recharts)"]
        DASH["Telemetry & Hotspot Dashboard"]
    end

    EL --> LP
    TH --> TS
    OS --> PS
    EL -. "On-demand / Threshold" .-> CP
    TH -. "On-demand / Threshold" .-> CP

    LP --> COORD
    TS --> COORD
    PS --> COORD
    CP --> COORD

    COORD --> DB
    DB --> FAST
    COORD --> FAST
    FAST --> DASH
```

---

## 3. Directory & Module Responsibilities

### Backend (`backend/`)

- `backend/app/core/` — Application settings, structured logging configuration, lifespan hooks, and profiler coordinator orchestration.
- `backend/app/profiler/` — Specialized, independent collectors:
  - Event loop lag probe and `asyncio.all_tasks()` metadata inspector.
  - Thread enumerator and lightweight frame sampler (`threading` + `sys._current_frames()`).
  - Process CPU, RSS/VMS memory, context switch, and open handle metrics via `psutil`.
  - Bounded `cProfile` session manager that captures and aggregates `pstats` hotspots without leaking active hooks.
- `backend/app/models/` — Strongly typed Pydantic v2 schemas for telemetry samples, thread snapshots, `cProfile` function stats, and profiling session metadata.
- `backend/app/storage/` — SQLite connection management (configured for WAL mode to support concurrent reads and writes), schema migrations/initialization, and repository classes.
- `backend/app/api/` — FastAPI routers exposing health checks, profiler lifecycle controls, historical queries, and live metric feeds.
- `backend/tests/` — `pytest` unit, concurrency, overhead-regression, and API integration tests.

### Frontend (`frontend/`)

- `frontend/src/services/` — Typed HTTP/stream clients communicating with the FastAPI backend.
- `frontend/src/hooks/` — Reusable state and subscription hooks managing polling/streaming intervals and error boundaries.
- `frontend/src/components/` — Modular UI widgets and Recharts visualizations (event-loop lag timelines, CPU/memory area charts, thread state tables, and `cProfile` hotspot views).
- `frontend/src/pages/` — Top-level views (e.g., Live Overview, Async & Thread Inspector, Profile Captures).
- `frontend/src/styles/` — Tailwind CSS setup and design tokens.
- `frontend/src/utils/` — Duration, byte-size, timestamp, and stack-frame formatting utilities.

---

## 4. Data & Control Flow

1. **Steady-State Telemetry Loop:**
   - A dedicated lightweight probe measures actual vs. expected `asyncio.sleep(interval)` wake-up delta to quantify event-loop lag.
   - `psutil.Process` captures process-level CPU%, memory RSS, thread count, and I/O or file descriptor metrics.
   - Thread snapshots correlate `threading.enumerate()` metadata with `sys._current_frames()` to identify blocked or long-running threads.
2. **Triggered / Manual `cProfile` Capture:**
   - An operator or latency threshold activates `cProfile.Profile()` for a bounded duration (e.g., a few seconds).
   - Upon completion, stats are extracted via `pstats`, normalized into top call sites (cumulative time, self time, call count), and persisted to SQLite.
3. **Persistence & Serving:**
   - Samples are batched or written asynchronously/off-loop to SQLite (`backend/data/`) to avoid stalling the event loop.
   - FastAPI serves aggregated time-series and snapshot endpoints to the React dashboard.

---

## 5. Key Architectural Trade-Offs

| Decision | Chosen Approach | Rationale |
| :--- | :--- | :--- |
| **Steady-state profiling** | Periodic sampling + loop-lag probes | Avoids the severe throughput penalty of continuous `sys.settrace` or always-on `cProfile`. |
| **Deep CPU profiling** | Gated / time-boxed `cProfile` | Provides exact call counts and inclusive/exclusive timings when needed, with zero idle cost. |
| **Persistence engine** | SQLite (with WAL mode) | Zero external infrastructure dependencies, transactional durability, and fast local analytical queries. |
| **Frontend charting** | Recharts + Tailwind CSS | Composable React-native charting primitives paired with rapid utility-first styling. |
