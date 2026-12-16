# TachyonPulse — Phase 9 Defect Register & Triage Log

- **Date:** `2026-12-14`
- **Target Baseline:** Commit `f421cb5` (`main`)
- **Verification Campaign:** Phase 9 Real-World Customer QA

---

## 1. Severity Definitions

| Severity | Definition |
| :--- | :--- |
| **P0** | Critical data corruption, unrecoverable crash, or uncontained remote RCE/arbitrary read. |
| **P1** | Major security boundary flaw or broken primary customer workflow. |
| **P2** | Important reliability, deployment, or usability gap requiring operator mitigation. |
| **P3** | Minor issue, platform boundary limitation, or future enhancement. |

---

## 2. Discovered Defects & Disposition

| ID | Severity | Source Test | Status | Summary |
| :--- | :--- | :--- | :--- | :--- |
| **DEF-P9-001** | **P1 (Security)** | `P9-S6-03` | **Fixed & Reverified** | WebSocket `/api/v1/ws/metrics` accepted cross-site handshakes with untrusted `Origin` headers (e.g., `https://evil.example`), creating a Cross-Site WebSocket Hijacking (CSWSH) vector despite strict HTTP `CORSMiddleware`. |
| **DEF-P9-002** | **P2 (Security / Deployment)** | `P9-S6-01` | **Open — Mitigated by Architecture & Documented** | REST and WebSocket endpoints require no bearer token or session authentication. Safe when bound exclusively to `127.0.0.1` (`TACHYON_HOST=127.0.0.1`), but unsafe for public internet exposure without reverse-proxy auth / VPN / firewalling. |
| **DEF-P9-003** | **P3 (Platform Capability)** | `P9-S3-01` | **Open (Environment / Runtime)** | External Python PID stack sampling and async coroutine inspection remain unavailable on CPython `3.14.2` Windows without `py-spy` or Python `3.15` `profiling.sampling`. UI/API disclose this honestly instead of fabricating stack frames. |
| **DEF-P9-004** | **P3 (Test Coverage Bound)** | `P9-S8-03`, `P9-S8-04`, `P9-S7-SOAK-EXTENDED` | **Open (Host / Session Bounds)** | Firefox/WebKit binaries are absent on this Windows host (`BLOCKED`), and a 30–60 minute continuous production soak was bounded to a 45-second continuous mixed soak (`SKIPPED` extended duration). |

---

## 3. Detailed Defect Record: `DEF-P9-001` (Fixed)

- **Discovery Evidence (Preserved):** [`qa/phase9/reports/stage6_security_pre_fix.json`](../qa/phase9/reports/stage6_security_pre_fix.json) (`P9-S6-03`: `"Accepted cross-origin handshake (received 28119 bytes)"` with header `Origin: https://evil.example`).
- **Root Cause:** Starlette/FastAPI `CORSMiddleware` only inspects HTTP preflight/CORS headers; WebSocket upgrade handlers must explicitly validate the browser-supplied `Origin` header before calling `websocket.accept()`.
- **Fix Applied:**
  - Updated [`backend/app/core/ws_manager.py`](../backend/app/core/ws_manager.py) with `_is_origin_allowed(origin)` checking browser `Origin` headers against `settings.cors_origins` (while allowing non-browser clients that omit `Origin`). Untrusted origins are rejected before `accept()` with WebSocket close code `1008` (HTTP `403`).
  - Added automated unit/integration regression test `test_websocket_origin_validation` in [`backend/tests/test_websocket_streaming.py`](../backend/tests/test_websocket_streaming.py).
- **Post-Fix Reverification:**
  - `qa/phase9/scripts/run_stage6_security.py` -> [`qa/phase9/reports/stage6_security.json`](../qa/phase9/reports/stage6_security.json): `8/8 PASSED` (`P9-S6-03`: `"Rejected cross-origin handshake"`).
  - `pytest backend/tests -v`: `47 passed` (up from `46`).
  - `qa/phase9/scripts/run_stages_2_3_8_browser.py` -> Chrome & Edge live WebSocket streaming verified post-fix (`23/25 passed, 0 failed, 2 blocked`).

---

## 4. Phase 9 QA Harness Fixes (Non-Application Code)

During test script development, initial harness bugs in `qa/phase9/scripts/` (placeholder mismatches, unexpanded accordion click, `clean_db=True` wiping DB on backend restart tests, and missing `TACHYON_CORS_ORIGINS` for isolated port `19173`) were corrected inside `qa/phase9/scripts/`. Application code was only modified for **DEF-P9-001**.
