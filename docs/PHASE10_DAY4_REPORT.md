# TachyonPulse — Phase 10 Day 4 Report: Mandatory Auth, WebSocket Tickets & Network Hardening

**Date:** 2026-12-17
**Milestone:** Phase 10 Day 4 — Mandatory REST Auth, Single-Use WebSocket Tickets, SSRF Protection, SQLite Rate Limiting, Chunked Body Caps, Audit Logging & Fail-Closed Production Validation
**Baseline Commit:** `b9cd8d7a12c7fd1090ca79e9f6062482aee19268` (`main`)

## 1. Implementation Summary

- **Mandatory REST Authentication & Route Inventory (`backend/app/api/dependencies.py`, all route modules):** Removed `get_optional_user` across the entire codebase and enforced `Depends(get_current_user)` (plus role/ownership checks) across all 42 operational REST endpoints, including previously unauthenticated `GET /api/v1/capabilities`, `GET /api/v1/profiler/async`, and `GET /api/v1/profiler/threads`. Only `GET /health` and `GET /api/v1/health` remain public health endpoints, alongside rate-limited `POST /api/v1/auth/bootstrap` (one-time) and `POST /api/v1/auth/login`.
- **Single-Use WebSocket Tickets & Control Authorization (`auth/service.py`, `storage/repository.py`, `routes/auth.py`, `routes/ws.py`, `core/ws_manager.py`):** Implemented `POST /api/v1/auth/ws-ticket` issuing 30-second SHA-256 hashed tickets bound to `user_id`, role, and bearer `jti`. `LiveStreamManager` validates CORS `Origin`, rejects legacy `?token=`/`?api_key=` URL params, consumes tickets atomically before `accept()`, scopes WS incidents/metadata per principal + role, enforces per-user & global socket quotas, authorizes `pid`/`set_pid`, and rate-limits inbound control messages.
- **Watchdog SSRF Protection (`backend/app/profiler/ssrf.py`, `backend/app/profiler/watchdog.py`):** Blocked loopback, RFC1918 private IPv4, link-local / cloud metadata (`169.254.169.254`, `fd00:ec2::254`, `metadata.google.internal`), CG-NAT (`100.64.0.0/10`), IPv6 ULA/loopback/IPv4-mapped addresses, internal DNS suffixes (`.local`, `.internal`), embedded URL credentials, and non-HTTP(S) schemes unless explicitly opted into `TACHYON_WATCHDOG_ALLOWED_HOSTS`. Live HTTP and HTTPS probes validate DNS once per hop, connect strictly to the pinned validated IP without a second unpinned DNS lookup (passing HTTP `Host` header plus TLS `extensions={"sni_hostname": hostname}` for strict X.509 certificate hostname verification without disabling TLS verification), isolate HTTP client pools per redirect hop, revalidate every redirect target, and fail closed without fallback if pinning yields no validated IP.
- **Atomic SQLite Rate Limiting (`backend/app/core/rate_limit.py`, `storage/database.py`, `exceptions.py`):** Added atomic `rate_limit_buckets` counters inside SQLite transactions returning HTTP `429 rate_limit_exceeded` with `Retry-After` headers across login, bootstrap, API-key management, sessions, profiling, exports, watchdog management, and WebSocket handshakes/tickets without throttles on `/health` or `/api/v1/health`, using hashed bucket keys (`sha256[:32]`) and transport `request.client.host` (immune to `X-Forwarded-For` spoofing).
- **Chunked & Content-Length Request Body Protection (`backend/app/main.py`):** Upgraded request size enforcement to pure-ASGI `RequestBodyLimitMiddleware` wrapping `receive()` and `send()` so both explicit `Content-Length` headers and unbounded `Transfer-Encoding: chunked` streams exceeding `TACHYON_MAX_REQUEST_BODY_BYTES` (`1 MiB` default) abort cleanly with HTTP `413 payload_too_large` (suppressing FastAPI's downstream 400 body-parse wrapper error).
- **Structured Security Audit Logging & Production Fail-Closed Config (`backend/app/core/audit.py`, `logging.py`, `config.py`):** Bound per-request `X-Request-ID` correlation IDs across JSON logs, scrubbed sensitive credential kwargs automatically, logged 14+ distinct `app.security` audit events, and expanded `Settings.validate_security_configuration()` to fail closed in `production` if `auth_mode != 'required'`, `auth_secret_key` is missing/weak, `debug=true`, `allow_workload_simulator=true`, `rate_limit_enabled=false`, `watchdog_ssrf_protection=false`, or wildcard/empty `cors_origins` are configured.

## 2. Configuration Added (`backend/app/core/config.py`, `backend/.env.example`)

- **WebSocket:** `ws_ticket_ttl_seconds` (`30`), `ws_max_connections_per_user` (`10`), `ws_message_rate_limit_count` (`30`), `ws_message_rate_limit_window_sec` (`10`).
- **SSRF Guard:** `watchdog_ssrf_protection` (`true`), `watchdog_allowed_hosts` (`[]`), `watchdog_max_redirects` (`0`).
- **Rate Limits:** `rate_limit_enabled` (`true`), plus `login` (`10/60s`), `bootstrap` (`5/300s`), `api_key` (`20/60s`), `session` (`20/60s`), `profiling` (`20/60s`), `export` (`30/60s`), `watchdog` (`20/60s`), `ws_connect` (`20/60s`).

## 3. Automated Test & Build Results (Observed Post-Final Code Edit)

| Verification Suite | Scope | Result |
|---|---|---|
| `test_mandatory_auth_day4.py` | Route inventory, 42 operational REST 401 probes, API key & role/revocation checks, production fail-closed checks | **3 passed** |
| `test_websocket_ticket_security_day4.py` | Single-use WS ticket lifecycle, expiry, reuse, logout invalidation, Origin/URL checks, tenant incident isolation, WS limits | **2 passed** |
| `test_watchdog_ssrf_day4.py` | 19 SSRF URL vectors, DNS rebinding switch, live HTTPS pinned IP + TLS SNI/SAN verification + mismatch rejection, multi-hop HTTPS/HTTP redirects & fail-closed pinning | **23 passed** |
| `test_rate_limits_day4.py` | Concurrent atomic SQLite throttling, `Retry-After` headers, header/credential spoof resistance, user isolation, unthrottled health | **1 passed** |
| `test_request_body_limits_day4.py` | HTTP `413` on `Content-Length`, ASGI chunked generator, and raw TCP `Transfer-Encoding: chunked` against live Uvicorn | **2 passed** |
| `test_security_audit_day4.py` | Structured JSON events, `X-Request-ID` correlation, zero secret leakage across tokens/passwords/keys/tickets | **1 passed** |
| **Full Backend (`pytest backend/tests -v`)** | **62 prior tests (updated for real auth + allowlisted local test fixture) + 32 new Day 4 tests** | **94 passed** |
| **Frontend Suite (`npm test -- --run`)** | **All 4 Vitest component/dashboard test files** | **15 passed in 8.02s** |
| **Frontend Build (`npm run build`)** | **TypeScript + Vite production bundle** | **Built cleanly in 5.81s** |

## 4. Known Limitations & Remaining Security Risks (Scheduled for Day 5+)

1. **Frontend Login/Ticket UI Deferred to Day 5:** Existing Vite + React dashboard components do not yet include the login form, API-key management UI, or `/api/v1/auth/ws-ticket` WebSocket client integration (all scheduled strictly for Phase 10 Day 5); live backend dev/test against the SPA requires either API auth headers or explicit loopback `TACHYON_AUTH_MODE=local_dev_bypass` during Day 4 until Day 5 ships.
2. **Primary Pinned-IP Selection on Multi-A DNS Answers:** When DNS resolves multiple public IPs for a single host, `_probe_http_health` pins to `validated.pinned_urls[0]` (`resolved_ips[0]`) after verifying every returned IP passes SSRF policy; it does not iterate across secondary `A`/`AAAA` addresses if the primary IP is unreachable.
3. **Single-Process / Single-Host SQLite Deployment Model:** Rate limits and WS connection quotas share one SQLite WAL database on one host; horizontal multi-node deployments would need external Redis/shared state and trusted reverse-proxy header configuration.
4. **Remote TLS / Cloud Deployment & `<2%` Universal Overhead:** Remote HTTPS/WSS termination via Nginx/Caddy remains documented rather than executed on a remote cloud host, and universal profiling overhead below 2% is not claimed.

## 5. Related Documentation

- [`docs/PHASE10_ENDPOINT_SECURITY_MATRIX.md`](./PHASE10_ENDPOINT_SECURITY_MATRIX.md)
- [`docs/PHASE10_WEBSOCKET_SECURITY.md`](./PHASE10_WEBSOCKET_SECURITY.md)
- [`docs/DEVELOPMENT_LOG.md`](./DEVELOPMENT_LOG.md)
