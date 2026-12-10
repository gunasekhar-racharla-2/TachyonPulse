# TachyonPulse — Performance Validation Report

**Generated:** `2026-12-10T11:45:38.286417+00:00`  
**Environment:** Windows 11 (10.0.26300), Python `3.14.2`, `12` logical / `8` physical CPUs, `15.64 GB` RAM.

---

## 1. Live Uvicorn Multi-Round Throughput & Latency Benchmarks

Workload: `3 rounds × 900 requests` (`concurrency=8`, `session_sample_interval_ms=1000`, `ws_interval_ms=2000`).

| Scenario | Mean RPS (Stdev, CV%) | Throughput Delta vs Baseline | Avg | p50 | p95 | p99 | Server CPU | Server RSS |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline (Profiling Disabled) | 384.36 (±34.57, 8.99% CV) | 0.00% | 20.01 ms | 18.35 ms | 35.73 ms | 54.26 ms | 27.50% | 67.72 MB |
| TachyonPulse Attached + Session (1s) | 403.58 (±17.23, 4.27% CV) | -5.00% | 18.98 ms | 18.22 ms | 32.25 ms | 43.56 ms | 30.26% | 71.08 MB |
| TachyonPulse + Live WebSocket (2s) | 400.21 (±12.66, 3.16% CV) | -4.12% | 19.13 ms | 18.39 ms | 32.62 ms | 45.74 ms | 35.11% | 78.51 MB |
| TachyonPulse + Active On-Demand cProfile | 527.66 (±12.59, 2.39% CV) | -37.28% | 14.41 ms | 12.54 ms | 24.99 ms | 38.26 ms | 41.62% | 71.10 MB |

---

## 2. Deterministic In-Process ASGI Benchmark (Zero TCP Jitter)

5 rounds × 1,000 requests via `httpx.ASGITransport` isolating pure Python/ASGI runtime overhead:

| Mode | Mean RPS | Stdev (CV%) | Mean Latency | Throughput Degradation |
| :--- | ---: | ---: | ---: | ---: |
| **Plain FastAPI Baseline** | 967.29 | ±76.40 (7.90%) | 4.635 ms | 0.00% |
| **TachyonPulse + Active SQLite Session (500 ms)** | 961.53 | ±216.26 (22.49%) | 4.760 ms | +0.60% |
| **TachyonPulse + Continuous `cProfile`** | 493.20 | ±35.22 (7.14%) | 9.245 ms | **+49.01%** |

---

## 3. Collector Microbenchmarks & Stack Sampling Overhead

- `AsyncProfiler.scan_tasks()` (25 tasks, routine): `0.0788 ms`
- `ThreadProfiler.collect_snapshot(include_dumps=True)`: `0.2631 ms`
- `ThreadProfiler.collect_snapshot(include_dumps=False)`: `0.0161 ms`
- `ExternalPidProfiler.list_python_processes()`: `92.3039 ms`
- `ExternalPidProfiler.get_process_metadata()`: `25.4915 ms`
- `collect_stack_samples(sample_count=3)` API call: `128.28 ms` wall (`85.714 ms` sampler internal duration)

---

## 4. Resource Stability Across Churn (`STAB-01`)

- Initial server RSS: `73.96 MB`
- Post-churn RSS (10 sessions + 10 snapshots + 12 WS cycles): `84.01 MB` (**+10.05 MB**)
- Health status after churn: `ok` (`wal=True`, `async_profiler_running=True`)

---

## 5. Honest `< 2%` Throughput Target Verdict

- **Steady-State Monitoring (`1000ms` session, `2000ms` WebSocket):** Live Uvicorn throughput stayed at or above baseline (`-5.00%` attached, `-4.12%` WS; both `exceeds_noise_floor=False` against `8.99%` baseline CV).
- **Continuous Tracing / High-Frequency Persistence:** Continuous `cProfile` caused **+49.01%** deterministic ASGI throughput loss, and prior Task 6/7 runs at `500 ms` WAL interval reached up to `+27%`–`+36%` variance under tight in-process loops (`22.49%` CV in this run).
- **Conclusion:** Universal `< 2%` degradation is **NOT** claimed for continuous `cProfile` or high-frequency persistence modes; `cProfile` must remain bounded and on-demand.
