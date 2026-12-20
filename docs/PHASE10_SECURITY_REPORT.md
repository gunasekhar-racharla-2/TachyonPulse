# TachyonPulse — Phase 10 Security Acceptance Report

**Date:** 2026-12-20
**Baseline Commit:** `2d704bbce22ab2fcb894a60da0997ae12db0048e`
**Verification Scope:** Isolated automated harness (`run_security_and_reliability.py`) + Phase 10 backend pytest suites (`94 passed`) + headless Chrome browser E2E.

## 1. Security Acceptance Matrix

| Domain | Check | Expected | Observed | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Authentication** | Public `/health` & `/api/v1/health` | `200` / `200` | `200` / `200` | **PASS** |
| **Authentication** | Bootstrap after admin exists | `409 Conflict` | `409` | **PASS** |
| **Authentication** | Invalid login credentials | `401 Unauthorized` | `401` | **PASS** |
| **Authentication** | Logout revokes bearer token (`jti`) | `200` logout → `401` `/auth/me` | `200` → `401` | **PASS** |
| **Authentication** | Expired bearer token rejected | `401 Unauthorized` | `401` | **PASS** |
| **Authentication** | Inactive user token & login blocked | `401` / `401` | `401` / `401` | **PASS** |
| **Authentication** | Full reload clears memory-only token | Returns to LoginView | Verified in Chrome E2E | **PASS** |
| **RBAC** | Viewer mutation attempts (session/snapshot/cProfile/simulate/target) | All `403` | `403`/`403`/`403`/`403`/`403` | **PASS** |
| **RBAC** | Operator admin-only routes (users/legacy summary/legacy claim/simulate) | All `403` | `403`/`403`/`403`/`403` | **PASS** |
| **Tenant Isolation** | Cross-user session, JSON/HTML exports, snapshot, comparison, target check/delete | All `404` (no enumeration) | All 9 returned `404` | **PASS** |
| **API Keys** | Creation returns `tpk_...` once; list omits secret & hash | `201`, absent from list | `201`, `secret_absent_from_list: true` | **PASS** |
| **API Keys** | Role escalation above caller role | `403` | `403` | **PASS** |
| **API Keys** | Valid `X-API-Key` auth / cross-user revoke | `200` / `404` | `200` / `404` | **PASS** |
| **API Keys** | Post-revoke / expired / inactive owner | `401` / `401` / `401` | `401` / `401` / `401` | **PASS** |
| **WebSocket** | Valid single-use ticket first frame | `telemetry` frame | `telemetry` | **PASS** |
| **WebSocket** | Missing / invalid / reused / expired / logged-out ticket | Close `1008` | All closed `1008` | **PASS** |
| **WebSocket** | Invalid `Origin` (`https://evil.example`) | Close `1008` | Closed `1008` | **PASS** |
| **WebSocket** | Bearer token passed in WS URL (`?token=...`) | Close `1008` | Closed `1008` | **PASS** |
| **WebSocket** | Oversized control message & viewer `set_pid` | Error frame | `invalid_ws_message`, `authorization_denied` | **PASS** |
| **SSRF** | Loopback (`127.0.0.1`, `[::1]`), RFC1918 (`10.0.0.1`), metadata (`169.254.169.254`, `[fd00:ec2::254]`, `metadata.google.internal`) | Rejected `422` | All 6 returned `422` | **PASS** |
| **SSRF (pytest)** | DNS rebinding, multi-hop redirects, HTTPS pinned-IP TLS SNI/SAN verification, fail-closed pinning | Blocked / verified | Verified in `test_watchdog_ssrf_day4.py` | **PASS** |
| **Request Protection** | Oversized `Content-Length` body | `413` | `413` | **PASS** |
| **Request Protection (pytest)** | Chunked `Transfer-Encoding` oversized TCP body | `413` | Verified in `test_request_body_limits_day4.py` | **PASS** |
| **Rate Limiting** | Login threshold (`max=3`) / health unthrottled | `[401,401,401,429]` / `200` | `[401,401,401,429]` / `200` | **PASS** |
| **Audit Logging (pytest)** | Zero credential leakage in `app.security` JSON logs | Pass | Verified in `test_security_audit_day4.py` | **PASS** |
| **Frontend Auth** | Memory-only token, zero Web Storage tokens, Blob downloads | Pass | Verified in Vitest + Chrome E2E | **PASS** |
| **External Cloud / TLS Proxy** | Live Nginx/Caddy HTTPS/WSS deployment | — | Not executed locally | **NOT TESTED** |

## 2. Residual Security Observations

1. **CORS Wildcard Methods/Headers (`backend/app/main.py`):** `allow_methods=["*"]` and `allow_headers=["*"]` are paired with `allow_credentials=True` alongside strict `allow_origins=resolved_settings.cors_origins` (production fails closed if `*` or empty). Because browsers never grant credentialed cross-origin responses to disallowed origins, this creates no cross-origin bypass and is accepted unchanged for this release (`DEF-P10-005`). Tightening explicit method/header allowlists remains an optional enterprise hardening enhancement.
2. **In-Memory Session Scope:** Without `HttpOnly` refresh cookies, browser page refreshes intentionally drop the token and prompt sign-in.
3. **Single-Node Rate Limiting & Quotas:** Rate-limit buckets and WS connection quotas live in single-host SQLite WAL; horizontal scaling would require shared external state (e.g., Redis).
4. **No Public Penetration Test or Cloud TLS Verification Performed:** All testing ran locally on loopback with synthetic fixtures.
