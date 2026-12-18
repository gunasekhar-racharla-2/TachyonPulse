# TachyonPulse — Phase 10 Endpoint Security Matrix (Day 4 Verified Inventory)

**Inspected Against:** `backend/app/main.py` (`app.router.routes`) after Phase 10 Day 4 hardening
**Total Application Routes:** 46 REST operations + 1 WebSocket endpoint (`/api/v1/ws/metrics`)

## 1. Public Health & Authentication Entry Endpoints (4)

| Method | Path | Auth Dependency | Role / Access Policy | Rate Limit Bucket | Tenant / Safety Controls |
|---|---|---|---|---|---|
| `GET` | `/health` | None (`get_container` only) | Public service liveness & SQLite status | Bypassed (unthrottled) | Safe minimal health payload |
| `GET` | `/api/v1/health` | None (`get_container` only) | Public v1 liveness & SQLite status | Bypassed (unthrottled) | Safe minimal health payload |
| `POST` | `/api/v1/auth/bootstrap` | Public bootstrap only when `users == 0` | Returns `409 Conflict` once first admin exists | `auth_bootstrap` (`5 / 300s` per transport IP) | Min password policy & audit logged |
| `POST` | `/api/v1/auth/login` | Username + scrypt password | Active accounts only | `auth_login` (`10 / 60s` per transport IP) | Constant-cost dummy scrypt on miss |

## 2. Authenticated Auth & Key Management Endpoints (10)

| Method | Path | Auth Dependency | Role Requirement | Rate Limit Bucket | Isolation & Safety Controls |
|---|---|---|---|---|---|
| `POST` | `/api/v1/auth/logout` | `get_current_auth` (Bearer only) | Any active user | — | Revokes token `jti` immediately; invalidates bound WS tickets |
| `POST` | `/api/v1/auth/ws-ticket` | `get_current_user` (Bearer or API key) | Any active user | `ws_ticket` (`20 / 60s` per user) | Issues single-use 30s SHA-256 hashed ticket bound to `user_id` + optional `jti` |
| `GET` | `/api/v1/auth/me` | `get_current_user` | Any active user | — | Returns normalized principal (scoped to API key role if API key) |
| `POST` | `/api/v1/auth/api-keys` | `get_current_user` | Any active user (`role <= caller.role`) | `api_key_manage` (`20 / 60s` per user) | One-time `tpk_<id>.<secret>`; stores SHA-256 hash only |
| `GET` | `/api/v1/auth/api-keys` | `get_current_user` | Own keys; `?include_all=true` requires `admin` | `api_key_manage` (`20 / 60s` per user) | Strips secret hashes; audits cross-tenant admin views |
| `DELETE` | `/api/v1/auth/api-keys/{key_id}` | `get_current_user` | Owner (`404` other); `admin_override` for `admin` | `api_key_manage` (`20 / 60s` per user) | Immediate revocation |
| `GET` | `/api/v1/auth/users` | `require_roles("admin")` | `admin` only (`403`) | — | Strips password hashes |
| `POST` | `/api/v1/auth/users` | `require_roles("admin")` | `admin` only (`403`) | — | Validated roles & password policy |
| `PATCH` | `/api/v1/auth/users/{user_id}` | `require_roles("admin")` | `admin` only (`403`) | — | Deactivation immediately blocks tokens, keys & WS tickets |
| `GET` / `POST` | `/api/v1/auth/legacy/{summary,claim}` | `require_roles("admin")` | `admin` only (`403`) | — | Explicit audited reassignment of `legacy_unowned` rows |

## 3. Authenticated Operational Profiling & Diagnostics Endpoints (32)

| Method | Path | Auth Dependency | Role Requirement | Rate Limit Bucket | Tenant, PID & SSRF Protections |
|---|---|---|---|---|---|
| `GET` | `/api/v1/capabilities` | `get_current_user` | `viewer`, `operator`, `admin` | — | Authentication enforced (`401` unauth) |
| `GET` | `/api/v1/processes` | `get_current_user` | `viewer` (self/allowed), `operator` (own OS user), `admin` (all) | — | Sensitive CLI secrets & OS user paths redacted for non-admin |
| `GET` | `/api/v1/processes/{pid}` | `get_current_user` | `ensure_pid_authorized` policy | — | Uniform `403` without enumeration; metadata redacted for non-admin |
| `POST` | `/api/v1/processes/{pid}/stack-samples` | `get_current_user` | `operator`, `admin` + `ensure_pid_authorized` | `profiling_exec` (`20 / 60s` per user) | `viewer` rejected (`403`) |
| `GET` | `/api/v1/profiler/async` | `get_current_user` | `viewer`, `operator`, `admin` | — | Authentication enforced (`401` unauth) |
| `POST` | `/api/v1/profiler/async/config` | `get_current_user` | `operator`, `admin` | `profiling_exec` (`20 / 60s` per user) | `viewer` rejected (`403`) |
| `POST` | `/api/v1/profiler/async/simulate` | `get_current_user` | `admin` only + `allow_workload_simulator=true` | `profiling_exec` (`20 / 60s` per user) | Forbidden in `production`; single-flight lock + 1500ms budget |
| `GET` | `/api/v1/profiler/threads` | `get_current_user` | `viewer`, `operator`, `admin` | — | Authentication enforced (`401` unauth) |
| `GET` | `/api/v1/profiler/resources` | `get_current_user` | Optional `pid` gated by `ensure_pid_authorized` | — | Authentication & PID policy enforced |
| `POST` | `/api/v1/profiler/cprofile` | `get_current_user` | `operator`, `admin` + `session_id` owner check | `profiling_exec` (`20 / 60s` per user) | Single-flight `429`; snapshot bytes/quota enforced |
| `POST` | `/api/v1/sessions` | `get_current_user` | `operator`, `admin` + `ensure_pid_authorized` | `session_create` (`20 / 60s` per user) | Atomic per-user (`3`) & global (`10`) quota (`429`) |
| `GET` | `/api/v1/sessions` | `get_current_user` | Owner filtered; `?include_all=true` `admin` only | — | Tenant isolated |
| `GET` | `/api/v1/sessions/{session_id}` | `get_current_user` | Owner or audited `admin` override (`404` other) | — | Tenant isolated |
| `GET` | `/api/v1/sessions/{session_id}/export` | `get_current_user` | Owner or audited `admin` override (`404` other) | `export_report` (`30 / 60s` per user) | `sanitize_resource_id` path safety + HTML escaping |
| `POST` | `/api/v1/sessions/{session_id}/stop` | `get_current_user` | `operator`, `admin` + owner (`404` other) | — | Releases active session quota slot |
| `GET` | `/api/v1/sessions/{session_id}/metrics` | `get_current_user` | Owner or audited `admin` override (`404` other) | — | Tenant isolated |
| `POST` | `/api/v1/snapshots` | `get_current_user` | `operator`, `admin` + session/PID ownership | `profiling_exec` (`20 / 60s` per user) | `max_snapshot_payload_bytes` (`413`) + per-user cap (`100`) |
| `GET` | `/api/v1/snapshots` | `get_current_user` | Owner filtered; `?include_all=true` `admin` only | — | Tenant isolated |
| `GET` | `/api/v1/snapshots/{snapshot_id}` | `get_current_user` | Owner or audited `admin` override (`404` other) | — | Tenant isolated |
| `GET` | `/api/v1/snapshots/{snapshot_id}/export` | `get_current_user` | Owner or audited `admin` override (`404` other) | `export_report` (`30 / 60s` per user) | `sanitize_resource_id` + HTML escaping |
| `POST` | `/api/v1/comparisons` | `get_current_user` | `operator`, `admin` + both sessions owned | `profiling_exec` (`20 / 60s` per user) | Cross-tenant baseline/comparison sessions return `404` |
| `GET` | `/api/v1/comparisons` | `get_current_user` | Owner filtered; `?include_all=true` `admin` only | — | Tenant isolated |
| `GET` | `/api/v1/comparisons/{comparison_id}` | `get_current_user` | Owner or audited `admin` override (`404` other) | — | Tenant isolated |
| `GET` | `/api/v1/comparisons/{comparison_id}/report` | `get_current_user` | Owner or audited `admin` override (`404` other) | `export_report` (`30 / 60s` per user) | `sanitize_resource_id` + HTML escaping |
| `GET` | `/api/v1/incidents/targets` | `get_current_user` | Owner filtered; `?include_all=true` `admin` only | — | Tenant isolated |
| `POST` | `/api/v1/incidents/targets` | `get_current_user` | `operator`, `admin` + `pid` policy + **SSRF policy** | `watchdog_manage` (`20 / 60s` per user) | Blocks loopback/private/link-local/metadata URLs |
| `DELETE` | `/api/v1/incidents/targets/{target_id}` | `get_current_user` | `operator`, `admin` + owner (`404` other) | `watchdog_manage` (`20 / 60s` per user) | Tenant isolated |
| `POST` | `/api/v1/incidents/targets/{target_id}/check` | `get_current_user` | `operator`, `admin` + owner (`404` other) | `watchdog_manage` (`20 / 60s` per user) | Live DNS revalidation + pinned IP + redirect SSRF guard |
| `GET` | `/api/v1/incidents` | `get_current_user` | Owner filtered; `?include_all=true` `admin` only | — | Tenant isolated |
| `GET` | `/api/v1/incidents/{incident_id}` | `get_current_user` | Owner or audited `admin` override (`404` other) | — | Tenant isolated |
| `POST` | `/api/v1/incidents/{incident_id}/status` | `get_current_user` | `operator`, `admin` + owner (`404` other) | `watchdog_manage` (`20 / 60s` per user) | Tenant isolated |

## 4. Authenticated WebSocket Endpoint (1)

| Protocol | Path | Auth Mechanism | Controls & Limits |
|---|---|---|---|
| `WS` | `/api/v1/ws/metrics` | Mandatory Origin validation + single-use `ticket` (`POST /api/v1/auth/ws-ticket`) | Rejects `?token=` / `?api_key=`; enforces global/per-user WS connection caps, PID authorization on connect & `set_pid`, tenant-scoped incidents, metadata redaction, 8192-char frame limit, and inbound message rate limit |
