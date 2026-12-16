# TachyonPulse — Phase 9 Security Audit Report

- **Date:** `2026-12-14`
- **Runner:** [`qa/phase9/scripts/run_stage6_security.py`](../qa/phase9/scripts/run_stage6_security.py)
- **Machine-Readable Evidence:** [`qa/phase9/reports/stage6_security.json`](../qa/phase9/reports/stage6_security.json) | Pre-fix capture: [`qa/phase9/reports/stage6_security_pre_fix.json`](../qa/phase9/reports/stage6_security_pre_fix.json)

---

## 1. Stage 6 Security Test Matrix

| Test ID | Control Tested | Pre-Fix Result | Post-Fix Result | Verification Detail |
| :--- | :--- | :--- | :--- | :--- |
| `P9-S6-01` | Authentication & profiling exposure boundary | **PASS (Audit Logged)** | **PASS** | Unauthenticated `GET /processes`, `GET /profiler/threads`, `POST /profiler/cprofile`, `POST /sessions`, `POST /incidents/targets` all returned `200`/`201` because no auth layer exists; default binding is strictly `127.0.0.1`. |
| `P9-S6-02` | HTTP CORS strict origin allowlist | **PASS** | **PASS** | `OPTIONS /health` echoed `Access-Control-Allow-Origin` for configured origin (`http://127.0.0.1:19173`) and omitted it (`""`) for `https://evil.example`. |
| `P9-S6-03` | WebSocket `Origin` validation (CSWSH) | **FAIL (DEF-P9-001)** | **PASS** | Pre-fix accepted `Origin: https://evil.example` (`28,119` bytes streamed). Post-fix rejects untrusted `Origin` before `accept()` with close code `1008` / HTTP `403`. |
| `P9-S6-04` | XSS payload escaping across HTML exports | **PASS** | **PASS** | `<script>alert('xss')</script><img src=x onerror=alert(2)><svg/onload=alert(3)>` escaped to `&lt;script&gt;` across session, snapshot, and comparison HTML reports (`0` raw tags). |
| `P9-S6-05` | SQL injection resistance | **PASS** | **PASS** | `' OR '1'='1'; DROP TABLE telemetry_metrics; --` cleanly parameterized; all 7 SQLite schema tables and rows preserved. |
| `P9-S6-06` | Path traversal rejection | **PASS** | **PASS** | URL-encoded `../../etc/passwd` and `..\..\win.ini` IDs returned controlled HTTP `404` with zero filesystem read. |
| `P9-S6-07` | Oversized HTTP JSON payload & error hygiene | **PASS** | **PASS** | `5,000,000`-byte JSON request rejected cleanly with HTTP `422` and zero Python tracebacks or local machine paths in response bodies. |
| `P9-S6-08` | Repository secret & build/runtime hygiene | **PASS** | **PASS** | Scanned `159` Git-tracked files (`git ls-files`): `0` `.env`/`.db`/`.sqlite3`/`.venv`/`node_modules` files tracked and `0` API key, private key, or user home path hits. |

---

## 2. Threat Boundaries & Production Exposure Guidance

1. **Cross-Site WebSocket Hijacking (Resolved):** Fixed via `_is_origin_allowed()` in `backend/app/core/ws_manager.py` and verified by `test_websocket_origin_validation`. Browsers on untrusted origins can no longer connect to a developer's local TachyonPulse instance even when CORS is restricted.
2. **Unauthenticated Profiling Endpoints (Deployment Gate):**
   - `TachyonPulse` exposes process enumeration, thread stack frames, on-demand `cProfile`, and SSRF-capable HTTP health checks (`watch_targets`) without built-in API authentication.
   - **Rule:** Do **not** bind `TACHYON_HOST=0.0.0.0` or expose port `8000` directly to an untrusted network. Remote team deployments **must** sit behind a TLS-terminating reverse proxy (`Nginx` / `Caddy` as documented in [`README.md`](../README.md)) with authentication/mTLS and network firewall rules.
3. **SSRF & Redirect Surface on Watchdog Health Probes:** Watchdog HTTP probes enforce `http`/`https` URL schemes and `follow_redirects=False`, preventing open redirect traversal to non-HTTP schemes, though private-IP targets (`127.0.0.1` / LAN) are intentionally permitted because monitoring local services is the core feature.
