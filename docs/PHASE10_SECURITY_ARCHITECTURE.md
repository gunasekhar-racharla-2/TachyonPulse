# TachyonPulse — Phase 10 Multi-User Security Architecture (Audit & Proposed Design)

**Date:** `2026-12-14`  
**Status:** **Stage 1–2 Proposed Architecture (Pending Implementation Approval)**  
**Compatibility Target:** Python `3.14.2` (`stdlib` cryptography — zero fragile third-party crypto/auth dependencies required)

---

## 1. Stage 1 Audit Summary: Current Surface Exposure

| Endpoint Group | Current Auth | Ownership Isolated? | Risk Level | Required Phase 10 Control |
| :--- | :---: | :---: | :--- | :--- |
| `GET /health`, `GET /api/v1/health` | Public | N/A | Low | Keep public liveness probe (never leak host secrets/paths). |
| `GET /api/v1/capabilities` | None | N/A | Low/Med | Require authenticated user. |
| `GET /api/v1/processes*`, `POST /processes/{pid}/stack-samples` | None | Host-wide | **High** | Auth + PID scope policy + `cmdline` redaction for non-admins + rate limit. |
| `GET /profiler/{async,threads,resources}` | None | Global runtime | **High** | Auth + rate limit (`resources?pid=` obeys PID scope policy). |
| `POST /profiler/cprofile`, `/profiler/async/config`, `/async/simulate` | None | Global runtime | **Critical** | Auth + role (`admin` for simulator/global lag config) + rate limit. |
| `/api/v1/sessions*`, `/snapshots*`, `/comparisons*` | None | **None** | **Critical** | Auth + `owner_id` isolation across create/list/get/stop/export + active session cap + snapshot size cap. |
| `/api/v1/incidents*`, `/targets*` | None | **None** | **Critical** | Auth + `owner_id` isolation + Watchdog SSRF guard + target cap per user. |
| `WS /api/v1/ws/metrics` | Origin check only | Global PID switch | **Critical** | Preserved CSWSH Origin check + short-lived WS ticket / Bearer auth + PID scope policy + per-user connection cap. |

---

## 2. Stage 2 Proposed Authentication Architecture

### 2.1 Zero-Bloat Cryptography (CPython Standard Library)
No external password/JWT runtime dependencies are required:
- **Password Hashing (`auth/security.py`):** `hashlib.scrypt(password, salt=os.urandom(16), n=16384, r=8, p=1, dklen=32)` stored as `scrypt$16384$8$1$<salt_b64>$<digest_b64>`, verified with constant-time `hmac.compare_digest`.
- **Signed Access Tokens (HMAC-SHA256):** Compact JSON payload (`sub`, `username`, `role`, `iat`, `exp`, `jti`, `typ="access"`) encoded in URL-safe Base64 and signed with HMAC-SHA256 using `TACHYON_AUTH_SECRET_KEY`.
- **Token Expiration & Revocation:** Short default access-token lifetime (`3600s`, configurable `60s..86400s`), validated strictly on every request along with lookup of `jti` in SQLite `revoked_tokens` (auto-cleaning expired entries). `POST /api/v1/auth/logout` revokes active tokens immediately.
- **Scoped API Keys (`api_keys` table):** Format `tpk_<key_id>.<random_secret>`. Only `key_id`, `key_prefix`, `owner_id`, `role`, `expires_at`, and `sha256(secret)` (`key_hash`) are stored — never plaintext keys. Accepted via `X-API-Key` header or `Authorization: Bearer tpk_...`.
- **Bootstrap Admin Provisioning:** Configurable via `TACHYON_AUTH_BOOTSTRAP_ADMIN_USERNAME` and `TACHYON_AUTH_BOOTSTRAP_ADMIN_PASSWORD` (only seeded cleanly when `users` table is empty, or via explicit CLI/env without hardcoding default production credentials).

### 2.2 WebSocket Handshake Authentication (Ticket Pattern)
Passing long-lived JWTs in WebSocket query URLs exposes credentials in browser history and proxy access logs. Instead:
1. Authenticated client requests `POST /api/v1/auth/ws-ticket` (over HTTPS/REST with `Authorization: Bearer ...`).
2. Backend issues a **30-second single-use random ticket** (`secrets.token_urlsafe(32)`, bound in memory to `{user_id, username, role, allowed_origin, expires_at}`).
3. Browser opens `ws(s)://.../api/v1/ws/metrics?ticket=<ticket>`.
4. `LiveStreamManager.handle_client` validates:
   - CSWSH `Origin` check against `settings.cors_origins` (preserved from `DEF-P9-001`),
   - Valid, unexpired, single-use `ticket` (atomically consumed) **OR** valid `Authorization: Bearer <access_token>` header (for non-browser CLI clients),
   - Per-user concurrent WS limit (`ws_max_connections_per_user`),
   - PID permission checks on both initial `?pid=` and every `set_pid` WebSocket control frame!

### 2.3 Auth Mode Configuration Guard (Development vs. Production)
- `TACHYON_AUTH_MODE`: `"required"` (recommended default) or `"local_dev_bypass"` (optional convenience for single-user local dev ONLY when `environment == "development"` and `host in {"127.0.0.1", "localhost", "::1"}`).
- **Fail-Closed Startup Rules:**
  - If `environment == "production"` and `auth_mode != "required"`, backend startup raises `RuntimeError` immediately.
  - If `host` is non-loopback (`0.0.0.0`, LAN IP) and `auth_mode != "required"`, startup refuses to boot.
  - If `auth_mode == "required"` and `TACHYON_AUTH_SECRET_KEY` is unset in `production`, startup refuses to boot (in `development`/`test`, generates an ephemeral CSPRNG secret per process and logs an explicit warning).

---

## 3. Stage 3 Authorization & Tenant Isolation Design

- **Roles:**
  - `viewer`: read own sessions/snapshots/comparisons/incidents; live telemetry for local runtime only.
  - `operator`: create/stop/export own sessions, snapshots, comparisons, watch targets/incidents; capture bounded `cprofile`; create/revoke own API keys.
  - `admin`: manage users (`POST /api/v1/auth/users`, deactivate users), trigger sandbox simulator (`/profiler/async/simulate`), inspect global process list (`cmdline` unredacted), revoke any API key.
- **SQLite Migration-Safe Schema Additions:**
  - New tables: `users`, `api_keys`, `revoked_tokens`.
  - Add `owner_id TEXT NOT NULL DEFAULT 'system'` (via `ALTER TABLE ... ADD COLUMN` idempotent migration) + indexes to:
    - `profiling_sessions`
    - `snapshots`
    - `session_comparisons`
    - `incidents`
    - `watch_targets`
  - **Strict Repository Predicate:** Every `get_*`, `list_*`, `stop_session`, `export_*`, `check_target`, `delete_target`, `update_incident_status` enforces `owner_id = current_user.id` unless `current_user.role == "admin"`. Cross-user lookups return `404 Resource not found` (preventing UUID existence enumeration).

---

## 4. Stage 4 Process Profiling, Quotas & SSRF Hardening

1. **PID Access Policy:**
   - Local backend runtime PID (`os.getpid()`) is permitted for authenticated users (`resources` / `threads` / `async`).
   - Non-admin inspection of arbitrary external host PIDs requires `TACHYON_ALLOW_EXTERNAL_PID_MONITORING=true` (and optional `TACHYON_ALLOWED_PIDS` allowlist + matching same-OS-user process check); `cmdline` arguments are **redacted** (executable path basename only) for non-admin roles.
2. **Resource Caps:**
   - Active sessions capped per user (`TACHYON_MAX_ACTIVE_SESSIONS_PER_USER=3`) and globally (`TACHYON_MAX_ACTIVE_SESSIONS_GLOBAL=10`).
   - Snapshot payload serialized size bounded (`TACHYON_MAX_SNAPSHOT_BYTES=524288`).
   - `cprofile` capped (`<= 10.0s`), concurrency-locked, and restricted to `operator` / `admin`.
   - `POST /profiler/async/simulate` restricted to `admin` role + `TACHYON_ALLOW_WORKLOAD_SIMULATOR` gate (prevents unprivileged event-loop blocking DoS).
3. **Watchdog SSRF Guard:**
   - Reject non-HTTP(S) schemes and optionally block link-local / cloud metadata IPs (`169.254.0.0/16`, `fe80::/10`) by default (`TACHYON_WATCHDOG_BLOCK_METADATA_IPS=true`), while still allowing explicitly permitted localhost/private services when `TACHYON_WATCHDOG_ALLOW_PRIVATE_IPS=true` for local/LAN health monitoring. Also cap watch targets per user (`TACHYON_WATCHDOG_MAX_TARGETS_PER_USER=5`).

---

## 5. Stage 5 API Protection, Frontend Auth Flow & Security Logging

- **Middleware & Rate Limiter:**
  - HTTP payload size guard rejecting `Content-Length` or streamed request bodies `> 1 MB` (`TACHYON_MAX_REQUEST_BODY_BYTES=1048576`) with HTTP `413`.
  - In-memory bounded sliding-window rate limiter (`auth`: `15 req/min/IP`, `heavy`: `20 req/min/user`, `default`: `120 req/min/user`).
- **Frontend UI Integration:**
  - Minimal clean sign-in overlay/screen triggered cleanly whenever `/api/v1/auth/me` or API calls return `401` (supports username/password login & API key sign-in; stores session access token in memory/sessionStorage cleanly without logging secrets).
  - Automatic `Authorization: Bearer ...` injection in `apiClient.ts` and `POST /auth/ws-ticket` fetch before opening `WebSocket` connections, plus clean `Sign Out` control calling `/auth/logout`!
  - Preserves existing Vite proxy / `CORS` / `wss://` deployment patterns.
- **Security Audit Log (`app.security` logger):** Emits structured JSON events (`auth_login_success`, `auth_login_failure`, `token_revoked`, `api_key_created`, `api_key_revoked`, `access_denied_ownership`, `ws_auth_rejected`, `ws_origin_rejected`, `rate_limit_exceeded`, `pid_policy_denied`, `ssrf_target_blocked`).
