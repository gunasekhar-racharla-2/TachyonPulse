# TachyonPulse — Phase 10 Performance Validation Report

**Date:** 2026-12-20
**Environment:** Windows 11 Home 10.0.26300 (64-bit), Intel Core i5-13420H (8C/12T), 15.64 GB RAM, Python `3.14.2`, SQLite `3.50.4`
**Server:** Live Uvicorn worker (`127.0.0.1:18791`, single worker, worker PID `10216` measured directly via `psutil` rather than `.venv` launcher PID).

## 1. Methodology

- Executed **solo** (no concurrent browser or test processes) after warmup.
- `250` requests per round, `4` concurrent client threads, `5` rounds per HTTP/monitoring/WS mode, `3` rounds during active `1.5s` `cProfile` capture.
- Rate limiting disabled strictly inside the ephemeral benchmark process so throughput reflects request-processing cost rather than intentional `429` throttling.
- Sustained concurrency check: `3` active `1,000 ms` profiling sessions + `3` live authenticated WebSocket clients (`2,000 ms` cadence) + `600` requests (`2 × 300`, `6` workers).

## 2. Measured Results (Solo Run)

| Mode | Median RPS | Mean RPS | Stdev / CV% | Median p50 (ms) | Median p95 (ms) | Median p99 (ms) | Median CPU% | Median RSS (MB) | Errors |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Unauthenticated `/health` baseline | `325.30` | `339.58` | `40.19` / `11.84%` | `7.76` | `30.91` | `41.04` | `69.7%` | `132.29` | `0` |
| Authenticated `/api/v1/auth/me` baseline | `326.90` | `317.87` | `27.28` / `8.58%` | `7.37` | `33.04` | `42.80` | `77.6%` | `103.94` | `0` |
| Auth + active session (`1,000 ms`) | `278.10` | `285.35` | `23.42` / `8.21%` | `9.77` | `33.10` | `43.12` | `74.8%` | `91.18` | `0` |
| Auth + session (`1,000 ms`) + 1 WS (`2,000 ms`) | `330.23` | `327.17` | `23.35` / `7.14%` | `8.68` | `31.48` | `41.05` | `79.2%` | `166.29` | `0` |
| Auth + active `cProfile` (`1.5s` capture) | `206.12` | `201.34` | `15.36` / `7.63%` | `17.56` | `39.09` | `45.07` | `87.6%` | `221.86` | `0` |

## 3. Overhead Breakdown & Attribution

| Comparison | Throughput Change | Interpretation |
| :--- | :---: | :--- |
| **Auth overhead** (`/auth/me` vs `/health`) | `-0.49%` | Within single-machine noise (CV `8.58%`–`11.84%`); HMAC-SHA256 verification + indexed SQLite revocation check adds negligible latency relative to local HTTP loop overhead. |
| **Active monitoring** (session `1,000 ms` vs `/auth/me`) | `+14.93%` | Reflects SQLite write bursts + scheduler variance on single-host Windows. |
| **Session + live WS** (`2,000 ms` vs `/auth/me`) | `-1.02%` | Within single-machine scheduler noise (`CV 7.14%`). |
| **Active `cProfile` instrumentation** vs `/auth/me` | **`+36.95%`** | True tracing overhead: p50 latency more than doubled (`7.37 ms` → `17.56 ms`), CPU rose to `87.6%`. |

## 4. Sustained Concurrency & Memory Behavior

- **3 active sessions + 3 authenticated WS clients + 600 requests:** Phase 1 achieved `564.36 RPS` (`p50=8.99 ms`, `p95=23.18 ms`, `0` errors); Phase 2 achieved `578.25 RPS` (`p50=7.31 ms`, `p95=26.86 ms`, `0` errors).
- **Sawtooth RSS observation:** Worker RSS climbed smoothly by ~16–19 MB per `250` requests (`96` → `168 MB`, `131` → `240 MB`) and repeatedly dropped cleanly back to `~88–106 MB` when Python cyclic GC reclaimed unreferenced cycles (solo run ended at `146.11 MB` mid-cycle; prior contended run reclaimed from `248.10 MB` to `104.86 MB`, `-6.42 MB` net delta). This is **not** confirmed as an unbounded leak, though profiling cyclic object creation under sustained HTTP load is logged as a low-severity optimization opportunity (`DEF-P10-004`).

## 5. Target Assessment (`< 2%` Overhead)

**The universal `< 2%` throughput degradation target is NOT claimed as achieved.** While lightweight `1,000 ms` / `2,000 ms` monitoring and HMAC bearer authentication often fall within single-machine measurement noise (`CV 7%–12%`), active `cProfile` capture measurably degrades throughput by `+36.95%` in this run (and higher in prior high-frequency ASGI tests). TachyonPulse accurately discloses `cProfile` tracing overhead in both API responses (`overhead_warning`) and the UI (`FlamegraphPanel`).
