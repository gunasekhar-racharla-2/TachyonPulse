# TachyonPulse — Phase 10 Threat Model

**Date:** `2026-12-14`  
**Scope:** Backend FastAPI REST APIs, WebSocket `/api/v1/ws/metrics`, SQLite persistence, Process/Thread/Async/`cProfile`/Watchdog profilers, and React frontend client  
**Baseline Audited:** Commit `f421cb5` + `DEF-P9-001` CSWSH Origin Validation Fix

---

## 1. System Assets & Trust Boundaries

| Asset / Trust Zone | Sensitivity | Current Protection (Pre-Phase 10) |
| :--- | :--- | :--- |
| **Live Thread Stacks, Async Tasks & Process `cmdline`** | **High** (may expose code paths, function args, file layout, CLI flags) | Restricted only by `127.0.0.1` binding + WS `Origin` allowlist (`DEF-P9-001`). No user auth or `cmdline` redaction. |
| **Profiling Sessions, Snapshots & HTML/JSON Exports** | **High** (captured CPU/memory profiles, stack traces, service URLs) | Stored globally in SQLite (`profiling_sessions`, `snapshots`, `session_comparisons`, `incidents`, `watch_targets`) with **no `owner_id`** column. |
| **Host Process Inspection (`psutil`) & Watchdog Probes** | **High** (host enumeration, CPU profiling lock, internal HTTP health URL probing) | `ExternalPidProfiler` probes all OS processes visible to backend UID; `Watchdog` accepts any `http`/`https` URL (`follow_redirects=False`). |
| **Shared Event Loop & CPU Availability** | **High** (`AsyncWorkloadSimulator` blocks loop intentionally; `cProfile` holds global trace lock) | Unauthenticated HTTP callers can trigger `POST /profiler/async/simulate` or back-to-back `cprofile` captures. |
| **Auth Secrets / Tokens (Target State)** | **Critical** | None implemented yet; `.env` excluded by `.gitignore`. |

---

## 2. Stage 1 Code-Verified Vulnerability & Gap Inventory

| Finding ID | Threat Category (STRIDE) | Audited Component | Verified Risk & Impact |
| :--- | :--- | :--- | :--- |
| **THREAT-01** | **Spoofing / Elevation of Privilege** | All `backend/app/api/routes/*` (except `/health`) | Zero authentication (`Depends`) on REST or `/api/v1/ws/metrics`. Any network caller reaching the port can profile, mutate async config, create watchdog targets, and export data (`DEF-P9-002`). |
| **THREAT-02** | **Information Disclosure (IDOR)** | `database.py`, `repository.py`, `sessions.py`, `comparisons.py`, `incidents.py` | No `owner_id` column or ownership scoping. Any caller knowing or enumerating UUIDs can read, stop, compare, export, or delete another user's sessions, snapshots, watch targets, and incidents. |
| **THREAT-03** | **Information Disclosure (Cross-Tenant Host Spying)** | `external_pid.py` (`list_python_processes`, `get_process_metadata`) | Returns host-wide Python PIDs including full `cmdline` arguments and `cwd` for every inspectable process on the host, risking leakage of CLI arguments or sibling tenant processes. |
| **THREAT-04** | **Denial of Service (Resource / Event Loop Exhaustion)** | `profilers.py`, `simulator.py`, `cprofile_runner.py`, `session_manager.py`, `main.py` | No per-user session limits, no request rate limiting, no HTTP body size cap middleware (5 MB JSON buffered before field validation), and public access to `AsyncWorkloadSimulator` (intentional blocking sleep on event loop). |
| **THREAT-05** | **SSRF / Internal Network Probing** | `watchdog.py`, `incidents.py` | Any user can register arbitrary `http://` or `https://` `watch_targets` (e.g., cloud metadata `169.254.169.254` or internal admin endpoints) and trigger probes via `POST /targets/{id}/check`. |
| **THREAT-06** | **WebSocket Auth & Control Bypass** | `routes/ws.py`, `core/ws_manager.py` | `Origin` check protects browsers against CSWSH (`DEF-P9-001`), but non-browser clients or allowed-origin users have no bearer token/ticket check on WS handshake and no authorization guard on `set_pid`. |
| **THREAT-07** | **Secret & Operational Hygiene** | `core/config.py`, `.env.example`, `logging.py` | Missing `TACHYON_AUTH_SECRET_KEY`, startup fail-closed guard against `auth_mode=disabled` on public interfaces (`0.0.0.0`), and dedicated security audit event logs. |

---

## 3. Threat Actors & Mitigation Mapping

| Actor | Capability | Key Controls Needed (Stages 2–5) |
| :--- | :--- | :--- |
| **Unauthenticated External / LAN Attacker** | Sends direct HTTP/WS requests if port exposed or proxied | Default `auth_mode=required`; fail-closed startup if non-loopback without auth; HTTP 401/WS 1008 rejection; IP rate limit; body size cap (`<= 1 MB`). |
| **malicious Browser Site (CSWSH)** | Cross-origin fetch/WS from developer's browser | Preserved HTTP `CORSMiddleware` + WebSocket `Origin` header check + explicit single-use WS ticket auth (`POST /auth/ws-ticket`). |
| **Authenticated Peer User (Horizontal Escalation)** | Valid token for User A attempting to read/modify User B's sessions, exports, or targets | SQLite `owner_id` isolation across `profiling_sessions`, `snapshots`, `session_comparisons`, `incidents`, `watch_targets`; strict ownership predicate returning `404` on mismatch. |
| **Authenticated Low-Privilege User (`viewer` / `operator`)** | Attempts host process spying, cloud metadata SSRF, or loop-blocking DoS | PID policy restricting non-admins (`self` + allowlist/owned processes, `cmdline` redaction), blocking `169.254.0.0/16` SSRF targets, locking `/async/simulate` to `admin`, enforcing per-user session & rate limits. |
