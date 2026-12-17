# TachyonPulse — Phase 10 Day 3 Report: Process Security & Resource Protection

**Date:** 2026-12-16
**Milestone:** Phase 10 Day 3 — Process Profiling Permissions, Sensitive Data Redaction, Atomic Resource Quotas & CPU/Simulator Safeguards
**Baseline Commit:** `cbd2a59ae8187fd4b9e46dd96106ead9f030236d` (`main`)

## 1. Threats Addressed

| Threat / Weakness | Root Cause Prior to Day 3 | Day 3 Mitigation |
|---|---|---|
| Arbitrary host PID inspection & enumeration oracle | Any caller passing `?pid=...` received distinct `404 ProcessNotFoundError`, `403 ProcessPermissionError`, or full `ProcessMetadata` / `cmdline` across unrelated OS processes | Enforced `ExternalPidProfiler.ensure_pid_authorized` returning uniform `403 AuthorizationError` before checking process existence for unauthorized PIDs |
| Secret & local-path leakage in process command lines | Full `cmdline` arrays exposed `--token=...`, `--password ...`, `KEY=val`, database URI credentials, and local user home paths (`C:\Users\<name>`, `/home/<name>`) | Added `redact_cmdline`, `redact_cli_arg`, and `redact_sensitive_paths` (`<redacted>`, `<user-home>`) and role-based filtering in `list_python_processes`, `get_process_metadata`, and `sample_stacks` |
| Unbounded session creation & concurrent quota race | Unlimited simultaneous active profiling sessions could accumulate in SQLite and starve host resources | Added atomic SQLite transaction quota checks (`max_active_sessions_per_user=3`, `max_active_sessions_global=10`) returning `429 quota_exceeded` + startup stale active session recovery |
| Oversized diagnostic snapshots & HTTP request bodies | Manual/watchdog snapshot persistence and request parsing had no serialized payload byte limits; export routes accepted arbitrary ID strings | Added HTTP middleware rejecting `Content-Length > max_request_body_bytes` (`1 MiB`, `413`), snapshot serialized byte validation (`512 KiB`, `413`), per-user snapshot cap (`100`, `429`), and `sanitize_resource_id` validation |
| Unauthenticated / abuse-prone workload simulator & CPU profiler | `POST /api/v1/profiler/async/simulate` could be triggered by non-admins or stacked concurrently; concurrent `cProfile` captures were unrestricted beyond a lock wait | Restricted simulator to `admin` (and disabled by default via `allow_workload_simulator=False` and in `production`), bounded blocking budget (`<= 1500 ms`), added single-flight `asyncio.Lock` (`429`), bounded `asyncio.wait_for(..., timeout=12.0)` + `finally` task cleanup, restricted `cProfile`/async-config/stack-sampling mutations to `operator`/`admin`, and added explicit `overhead_warning` & `simulated=True` disclosures |

## 2. Security Policies & Configuration Options

### Role Matrix (When Authenticated Caller Present)

| Capability | `viewer` | `operator` | `admin` |
|---|---|---|---|
| `GET /api/v1/processes` | Self-process / `allowed_pids` only; `username` and `cmdline_preview` scrubbed | Self + `allowed_pids` + same-OS-user processes (when `allow_external_pid_monitoring=true`); secrets & user home paths scrubbed | Full discoverable Python process list (`redact_*` skipped for admin) |
| Inspect PID (`metadata`, `cpu-memory`, `stack-samples` read, `sessions`, `targets` w/ `pid`) | Self-process / `allowed_pids` only; uniform `403` for other/nonexistent PIDs | Self + `allowed_pids` + same-OS-user processes (when `allow_external_pid_monitoring=true`); uniform `403` for protected/missing/foreign PIDs | Allowed subject to OS permissions; missing/inaccessible PIDs handled cleanly |
| Mutations (`sessions`, `snapshots`, `cprofile`, `async/config`, `comparisons`, `incidents`) | `403 authorization_denied` | Allowed within tenant ownership & quota bounds | Allowed (with explicit `?include_all=true` audit logging for cross-tenant views) |
| `POST /api/v1/profiler/async/simulate` | `403 authorization_denied` | `403 authorization_denied` | Allowed only when `allow_workload_simulator=true` (blocked in `environment=production` unless explicitly allowed + `admin`) |

### Configuration Settings Added (`backend/app/core/config.py`, `backend/.env.example`)

| Setting | Default | Validated Range / Behavior |
|---|---|---|
| `TP_ALLOW_EXTERNAL_PID_MONITORING` (`allow_external_pid_monitoring`) | `true` | Enables/disables non-self external PID discovery and attachment for non-admin operators |
| `TP_ALLOWED_PIDS` (`allowed_pids`) | `[]` | Explicit integer PID allow-list accessible to non-admin users |
| `TP_REDACT_SENSITIVE_PROCESS_DATA` (`redact_sensitive_process_data`) | `true` | Enables CLI secret scrubbing & OS user home path masking |
| `TP_MAX_ACTIVE_SESSIONS_PER_USER` (`max_active_sessions_per_user`) | `3` | `[1, 50]`; must be `<= max_active_sessions_global` (validated in `validate_security_configuration`) |
| `TP_MAX_ACTIVE_SESSIONS_GLOBAL` (`max_active_sessions_global`) | `10` | `[1, 200]`; atomic global cap checked in SQLite transaction |
| `TP_MAX_SNAPSHOTS_PER_USER` (`max_snapshots_per_user`) | `100` | `[5, 5000]`; manual snapshot cap per owner |
| `TP_MAX_SNAPSHOT_PAYLOAD_BYTES` (`max_snapshot_payload_bytes`) | `524288` (512 KiB) | `[1024, 10485760]`; checked before SQLite write (watchdog falls back to compact diagnostic metadata if exceeded) |
| `TP_MAX_REQUEST_BODY_BYTES` (`max_request_body_bytes`) | `1048576` (1 MiB) | `[4096, 10485760]`; enforced by HTTP middleware via `Content-Length` (`413 payload_too_large`) |
| `TP_ALLOW_WORKLOAD_SIMULATOR` (`allow_workload_simulator`) | `false` | Fail-safe default; enables `/profiler/async/simulate` |

## 3. Files Modified & Added

- **Security exceptions & config:** `backend/app/core/exceptions.py`, `backend/app/core/config.py`, `backend/.env.example`, `backend/app/main.py`
- **Process policy & redaction:** `backend/app/profiler/external_pid.py`
- **Quotas, storage & lifecycle recovery:** `backend/app/storage/repository.py`, `backend/app/core/session_manager.py`, `backend/app/core/container.py`, `backend/app/core/lifespan.py`, `backend/app/profiler/watchdog.py`
- **Simulator, cProfile & schemas:** `backend/app/profiler/simulator.py`, `backend/app/profiler/cprofile_runner.py`, `backend/app/models/schemas.py`
- **API enforcement:** `backend/app/api/dependencies.py`, `backend/app/api/routes/processes.py`, `backend/app/api/routes/profilers.py`, `backend/app/api/routes/sessions.py`, `backend/app/api/routes/comparisons.py`, `backend/app/api/routes/incidents.py`
- **Tests:** `backend/tests/conftest.py`, `backend/tests/test_auth_api_keys_and_isolation_day2.py`, `backend/tests/test_process_security_day3.py` (new)
- **Documentation:** `docs/PHASE10_DAY3_REPORT.md` (new), `docs/DEVELOPMENT_LOG.md`

## 4. Test Execution Results

All checks below were run after the final application and test edits:

1. **Focused Day 3 Security Suite (`pytest backend/tests/test_process_security_day3.py -v`):**
   - **6 passed, 1 warning in 4.64s** (`test_cmdline_and_path_redaction_primitives`, `test_pid_policy_enumeration_prevention_and_redaction`, `test_operator_blocked_when_external_pid_monitoring_disabled`, `test_session_per_user_global_concurrent_quotas_and_stale_recovery`, `test_snapshot_payload_size_and_http_body_and_export_path_protection`, `test_simulator_authorization_budget_responsiveness_and_cprofile_guards`).
   - Verified uniform `403` PID responses without enumeration across protected/missing PIDs, secret/path redaction, atomic `5`-request concurrency quota enforcement (`[201, 201, 429, 429, 429]`), global cap (`3`), slot release on stop, crash stale-session cleanup on restart, `413` HTTP body and snapshot payload caps, export path traversal sanitization, simulator `admin` + budget + non-blocking event-loop responsiveness checks, and concurrent `cProfile` `429` guard.
2. **Full Backend Suite (`pytest backend/tests -v`):**
   - **62 passed, 1 warning in 26.09s** (56 prior tests + 6 new Day 3 tests).
   - Fixed one Day 2 regression assertion in `test_cross_user_isolation_and_idor_matrix` (`backend/tests/test_auth_api_keys_and_isolation_day2.py`), which previously passed bogus nonexistent PID `99999992` as operator `alice`; updated it to pair Alice's own authorized `os.getpid()` with a closed localhost port so PID policy and cross-user IDOR isolation are both enforced truthfully.
3. **Frontend Suite (`npm test -- --run` in `frontend/`):**
   - **15 passed across 4 test files** (`Duration 8.59s`; no frontend edits made).
4. **Frontend Production Build (`npm run build` in `frontend/`):**
   - **Built cleanly in `8.70s`** (`tsc -b && vite build`).

## 5. Known Limitations & Remaining Gaps (Scheduled for Day 4)

- **Mandatory Global Auth Enforcement:** `get_optional_user` still permits unauthenticated callers in `auth_mode=optional` (the test/dev default) until Day 4 enforces authenticated access across all operational REST routes and transitions WebSocket telemetry to short-lived single-use tickets (`auth_mode=required` already fails closed cleanly on protected Day 3 roles when configured).
- **WebSocket & HTTP Rate Limiting / Watchdog SSRF Protection:** Per-client rate limiting, WebSocket single-use ticket exchange, and SSRF IP-range filtering for `health_url` remain Day 4 deliverables.
- **Middleware Request Size Check:** `enforce_request_size_limit` validates declared `Content-Length` headers prior to JSON parsing; streaming chunked uploads without `Content-Length` remain bounded by Uvicorn/server limits and repository payload checks (`max_snapshot_payload_bytes`).
