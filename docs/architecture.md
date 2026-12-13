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

    subgraph API["backend/app/api & core"]
        FAST["FastAPI REST Endpoints"]
        WSM["LiveStreamManager (WS /api/v1/ws/metrics)"]
    end

    subgraph UI["frontend/src (React + Vite + Tailwind + Recharts + D3)"]
        DASH["Live Telemetry, Charts & D3 Flamegraph UI"]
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
    COORD --> WSM
    FAST --> DASH
    WSM <--> DASH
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
  - `DifferentialProfiler` (`differential.py`) and standalone HTML report renderer (`report_html.py`) comparing stored SQLite sessions across function-level execution times, call counts, CPU, memory, and event-loop lag with configurable thresholds and `DiffFlameNode` trees.
  - `HungProcessMonitor` (`watchdog.py`) executing bounded HTTP health checks, OS process liveness probes, and event-loop hang detection with cooldown-guarded diagnostic snapshot capture, deduplicated SQLite `incidents` persistence, and automatic recovery tracking.
- `backend/app/models/` — Strongly typed Pydantic v2 schemas for telemetry samples, thread snapshots, `cProfile` function stats, and profiling session metadata.
- `backend/app/storage/` — SQLite connection management (configured for WAL mode to support concurrent reads and writes), schema migrations/initialization, and repository classes.
- `backend/app/api/` — FastAPI routers exposing health checks, profiler lifecycle controls, historical queries, and live metric feeds.
- `backend/tests/` — `pytest` unit, concurrency, overhead-regression, and end-to-end live-Uvicorn integration tests (`test_e2e_workflows.py`).
- `backend/benchmarks/` — Reproducible benchmark server (`bench_app.py`), microbenchmark / ASGI / live Uvicorn HTTP+WS runner (`run_benchmarks.py`), bottleneck-to-fix demo (`demo_bottleneck_workflow.py`), Markdown report generator (`generate_report.py`), and saved JSON results.

### Frontend (`frontend/`)

- `frontend/src/services/` — Environment-driven REST and WebSocket URL/client helpers (`apiClient.ts`).
- `frontend/src/hooks/` — Live WebSocket telemetry subscription hook (`useLiveTelemetry.ts`) with exponential-backoff reconnection and bounded 60-point chart ring buffer.
- `frontend/src/components/` — Modular dark-mode observability widgets:
  - `StatusHeader.tsx`, `MetricCards.tsx`, `CapabilitiesNotice.tsx`
  - `ResourceCharts.tsx` (Recharts CPU, RSS/system RAM, and event-loop lag + concurrency charts)
  - `FlamegraphPanel.tsx` (D3 `d3.hierarchy` + `d3.partition` interactive zoom/search flamegraph over live thread stacks and on-demand `cProfile` captures) and `DifferentialFlamegraph.tsx` (color-coded regression/improvement differential D3 flamegraph)
  - `ProcessSelectorPanel.tsx`, `ThreadDiagnosticsPanel.tsx`, `AsyncAlertsPanel.tsx`, and `IncidentMonitoringPanel.tsx` (watch targets, live WebSocket incident banners, incident search/filtering, snapshot thread/coroutine inspection, and JSON/HTML report downloads)
- `frontend/src/pages/` — Top-level responsive views: `DashboardPage.tsx` (live telemetry), lazy-loaded `SessionsSnapshotsPage.tsx` (historical session browsing, metric timelines, snapshot details & JSON/HTML exports), and lazy-loaded `DifferentialProfilingPage.tsx` (baseline vs. comparison session analysis, findings, history, and HTML report download). Vite `manualChunks` (`vendor-react`, `vendor-charts`, `vendor-d3`, `vendor-icons`) keep all production JS chunks under Vite's 500 kB warning limit.
- `frontend/src/styles/` — Tailwind CSS setup and dark theme styles.
- `frontend/src/utils/` — Byte, duration, millisecond, timestamp, and file-path formatting helpers.

---

## 4. Data & Control Flow

1. **Steady-State Telemetry Loop (Optimized in Task 6):**
   - A dedicated lightweight probe measures actual vs. expected `asyncio.sleep(interval)` wake-up delta to quantify event-loop lag (default `TACHYON_ASYNC_PROBE_INTERVAL_MS=200`), scanning tasks with `extract_frames=False` in background ticks and extracting frames via direct `frame.f_code` + `linecache` lookups only on API/WebSocket snapshots.
   - `psutil.Process` captures process-level CPU%, memory RSS, thread count, and I/O or file descriptor metrics. `ExternalPidProfiler` uses two-stage `psutil.process_iter(attrs=["pid", "name"])` pre-filtering and a bounded `(pid, create_time)` static metadata cache (`OrderedDict`, max 128), while `detect_capabilities()` is `@lru_cache`d.
   - Thread snapshots correlate `threading.enumerate()` metadata with `sys._current_frames()` to identify blocked or long-running threads.
2. **Triggered / Manual `cProfile` Capture:**
   - An operator or latency threshold activates `cProfile.Profile()` for a bounded duration (e.g., a few seconds).
   - Upon completion, stats are extracted via `pstats`, normalized into top call sites (cumulative time, self time, call count), and persisted to SQLite.
3. **Persistence, Streaming & Serving:**
   - `SessionManager` batches `resource`, `async`, and `thread` metrics per collection tick into a single SQLite WAL transaction via `ProfilerRepository.record_metrics_batch()` using compact payloads and frame-free async scans.
   - `LiveStreamManager` (`WS /api/v1/ws/metrics`) coalesces snapshot collection and `model_dump_json()` serialization via a short-TTL cache keyed by `(target_pid, interval_ms, active_ws_clients)`, enforces an `8192`-character control payload size cap (`message_too_large`), pushes bounded telemetry every 2 seconds (configurable 500ms–10s) to concurrent WebSocket clients, supports control messages (`set_pid`, `set_interval`, `ping`), and cleanly closes clients on shutdown.
   - `HungProcessMonitor` executes HTTP probes with explicit `follow_redirects=False` and `http`/`https` scheme validation, while FastAPI restricts default `cors_origins` to explicit localhost dev (`5173`) and preview (`4173`) origins.
   - FastAPI serves REST telemetry, workload simulation, and on-demand `cProfile` captures to the React + Recharts + D3 dashboard.

---

## 5. Key Architectural Trade-Offs

| Decision | Chosen Approach | Rationale |
| :--- | :--- | :--- |
| **Steady-state profiling** | Periodic sampling + loop-lag probes | Avoids the severe throughput penalty of continuous `sys.settrace` or always-on `cProfile`. |
| **Deep CPU profiling** | Gated / time-boxed `cProfile` | Provides exact call counts and inclusive/exclusive timings when needed, with zero idle cost. |
| **Persistence engine** | SQLite (with WAL mode) | Zero external infrastructure dependencies, transactional durability, and fast local analytical queries. |
| **Frontend charting** | Recharts + Tailwind CSS | Composable React-native charting primitives paired with rapid utility-first styling. |

---

## 6. Phase 8 Additions: Watchdog Persistence, External CPU Priming & Production Proxy Topology

1. **Persistent Watchdog Registry (`watch_targets` Table):**
   - Registered health targets persist in SQLite alongside `incidents` and `snapshots`. On lifespan startup, `HungProcessMonitor.restore_targets()` validates persisted records, reconciles stale `active_incident_id` references if resolved externally, safely skips malformed records, and resumes health probes for enabled targets across backend restarts.
2. **Thread-Safe `psutil.Process` Priming & Warmup Disclosure:**
   - `ResourceMonitor` maintains a lock-guarded bounded `OrderedDict` (`max 512`) of `(psutil.Process, create_time)` instances (`_primed_pids`) and `ExternalPidProfiler` maintains an analogous bounded process handle cache (`max 256`) alongside `ppid` hierarchy discovery. This preserves `psutil`'s internal per-process CPU counter baseline across non-blocking polls while annotating initial un-primed external samples with `cpu_warmup=True`.
3. **Production Deployment Topology (Single-Worker + TLS Proxy):**
   - Because `AsyncProfiler`, `ThreadProfiler`, and `HungProcessMonitor` inspect the local ASGI process event loop and maintain active watchdog loops, deploy FastAPI with `--workers 1` behind Nginx or Caddy terminating TLS and forwarding HTTP/1.1 WebSocket upgrades (`wss://`).
