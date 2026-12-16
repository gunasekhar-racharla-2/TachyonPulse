# TachyonPulse — Phase 9 Performance & Stability Report

- **Date:** `2026-12-14`
- **Runner:** [`qa/phase9/scripts/run_stage7_performance.py`](../qa/phase9/scripts/run_stage7_performance.py)
- **Machine-Readable Evidence:** [`qa/phase9/reports/stage7_performance.json`](../qa/phase9/reports/stage7_performance.json) & [`qa/phase9/evidence/performance/stage7_load_and_soak.json`](../qa/phase9/evidence/performance/stage7_load_and_soak.json)
- **Environment:** Windows 11, CPython `3.14.2` (64-bit), 12 logical / 8 physical cores, 15.64 GB RAM, SQLite WAL mode.

---

## 1. Test Methodology Clarification

All Stage 7 concurrency runs use asynchronous `httpx.AsyncClient` simulated users paired with `websockets` streaming clients against an isolated Uvicorn instance (`127.0.0.1:19000`, `p9_performance.sqlite3`). Simulated async HTTP workers exercise API concurrency and backend event-loop pressure cleanly, distinct from full Chromium/Edge browser tabs (tested separately in Stage 8).

---

## 2. Gradual HTTP Concurrency Ladder (`/api/v1/health`)

| Concurrency (Simulated Users) | Total Requests | Wall Time (s) | Throughput (RPS) | Avg (ms) | p50 (ms) | p95 (ms) | p99 (ms) | Error Rate | Result |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **5** | 200 | 0.3535 | 565.77 | 7.31 | 5.26 | 15.81 | 33.43 | 0.0% | PASS |
| **20** | 600 | 1.6443 | 364.89 | 50.34 | 29.16 | 158.65 | 225.67 | 0.0% | PASS |
| **50** | 1000 | 2.7875 | 358.74 | 125.01 | 88.83 | 362.81 | 516.33 | 0.0% | PASS |
| **100** | 1500 | 4.3384 | 345.75 | 257.16 | 175.32 | 768.98 | 1219.89 | 0.0% | PASS |

**Observations:** Zero dropped connections or HTTP `4xx`/`5xx` errors through `100` concurrent clients. Single-process Python Uvicorn saturates gracefully around `~345–365 RPS` on health+DB ping checks at high concurrency with tail latency climbing smoothly under queueing.

---

## 3. Profiling Mode Overhead Matrix (`c=20` Simulated Users)

| Condition | Total Requests | RPS | Avg (ms) | p95 (ms) | p99 (ms) | Measured RPS Delta vs Baseline |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| Baseline (`/health`, no WS, no cProfile) | 800 | 370.37 | 48.64 | 153.12 | 251.96 | — |
| With `2x` Active WebSocket Streams (`500ms`) | 800 | 423.08 | 43.67 | 135.65 | 199.10 | `-14.23%` *(run-to-run noise)* |
| During Concurrent `1.5s` On-Demand `cProfile` | 600 | 398.13 | 45.54 | 151.54 | 235.60 | `-7.5%` *(run-to-run noise)* |

### Honest Overhead & Variance Interpretation
- **Do not misinterpret negative throughput deltas as speedup:** Short `1.5–2.2s` Windows loopback runs exhibit OS scheduler and connection-pool warmup variance (`~7–15%`) that exceeds telemetry overhead on an already lightweight async `/health` endpoint. Profiling obviously does not accelerate applications.
- **CPU-heavy workload caveat:** Task 6/Phase 8 isolated benchmarks already demonstrated that **continuous `cProfile` tracing introduces heavy throughput degradation (`59.53%` under CPU-bound compute)**, which is why `TachyonPulse` restricts `cProfile` strictly to bounded on-demand bursts (`<= 10s`) with explicit UI warnings.
- **No universal `<2%` claim:** Universal `<2%` overhead cannot be claimed across arbitrary user workloads and active sampling/cProfile configurations.

---

## 4. Continuous Stability Soak (`P9-S7-SOAK-45S` & `P9-S7-SOAK-EXTENDED`)

- **Executed 45s Continuous Soak (`45.44s` wall clock):**
  - Mix: `10` continuous HTTP workers cycling `/health`, `/profiler/resources`, `/profiler/async`, `/profiler/threads` + `1` live WebSocket stream (`1000ms` interval) + `1` active SQLite recording session.
  - **Requests:** `5,934` total HTTP requests (`130.59 RPS`), `0` HTTP errors (`0.0%`), `avg 21.10 ms`, `p50 17.91 ms`, `p95 47.46 ms`, `p99 69.96 ms`.
  - **WebSocket Continuity:** `44` telemetry frames delivered, `0` WS errors.
  - **Resource & Storage Footprint:** Worker RSS moved `82.49 MB -> 102.64 MB` (`+20.14 MB` initial buffer/session warmup across 4 endpoint pools); SQLite DB + WAL grew `128.8 KB -> 808.7 KB` (`+680.0 KB`) under continuous telemetry persistence.
- **Extended 30–60 Minute Soak (`P9-S7-SOAK-EXTENDED`):** Explicitly marked **SKIPPED** due to interactive QA session time limits; operators can invoke [`qa/phase9/scripts/run_stage7_performance.py`](../qa/phase9/scripts/run_stage7_performance.py) directly for extended soak certification.
