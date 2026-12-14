# TachyonPulse — Phase 10 Day 1 Implementation & Test Report

**Date:** `2026-12-14`  
**Milestone:** Phase 10 Day 1 — Authentication Foundation, Password Hashing, Signed Tokens, Expiration & Revocation  
**Base Commit:** `f421cb5` (`main`)

---

## 1. Day 1 Implemented Scope

| Requirement | Implementation Summary | Files Modified / Created |
| :--- | :--- | :--- |
| **User Storage & Roles** | Added SQLite `users` (`viewer`, `operator`, `admin` CHECK constraints, unique normalized lowercase `username`, `is_active` flag) and `revoked_tokens` (`jti` PK, indexed `expires_at`). | [`backend/app/storage/database.py`](../backend/app/storage/database.py), [`backend/app/storage/repository.py`](../backend/app/storage/repository.py), [`backend/app/models/schemas.py`](../backend/app/models/schemas.py) |
| **Password Hashing** | Implemented CPython `stdlib` `hashlib.scrypt` (`n=16384, r=8, p=1, dklen=32`) with per-password random 16-byte CSPRNG salts and constant-time `hmac.compare_digest` verification (plus constant-cost dummy check on unknown usernames). | [`backend/app/auth/security.py`](../backend/app/auth/security.py), [`backend/app/auth/service.py`](../backend/app/auth/service.py) |
| **Signed Bearer Tokens & Expiry** | Implemented compact HMAC-SHA256 tokens (`tp1.<payload>.<sig>`) carrying `sub`, `usr`, `role`, `jti`, `iat`, `exp`, with strict signature, format, expiration, and active-account verification. | [`backend/app/auth/security.py`](../backend/app/auth/security.py), [`backend/app/auth/service.py`](../backend/app/auth/service.py) |
| **Token Revocation & Auth Routes** | Added `POST /api/v1/auth/bootstrap` (first-admin setup returning `409` once populated), `POST /api/v1/auth/login`, `POST /api/v1/auth/logout` (persisting `jti` revocation + pruning expired entries), `GET /api/v1/auth/me`, and admin-guarded `/api/v1/auth/users` (`GET`, `POST`, `PATCH`). | [`backend/app/api/routes/auth.py`](../backend/app/api/routes/auth.py), [`backend/app/api/dependencies.py`](../backend/app/api/dependencies.py), [`backend/app/api/router.py`](../backend/app/api/router.py) |
| **Fail-Closed Auth Configuration** | Added `TACHYON_AUTH_MODE`, `TACHYON_AUTH_SECRET_KEY`, `TACHYON_AUTH_TOKEN_TTL_SECONDS`, and env bootstrap variables; startup raises `RuntimeError` if `production` or non-loopback `host` runs without `auth_mode="required"` or production omits `TACHYON_AUTH_SECRET_KEY`. | [`backend/app/core/config.py`](../backend/app/core/config.py), [`backend/app/core/container.py`](../backend/app/core/container.py), [`backend/app/core/lifespan.py`](../backend/app/core/lifespan.py), [`backend/app/core/exceptions.py`](../backend/app/core/exceptions.py), [`backend/app/main.py`](../backend/app/main.py), [`backend/.env.example`](../backend/.env.example) |
| **Initial Authentication Tests** | Added 5 tests covering scrypt salt uniqueness/verification, token tampering & expiration, fail-closed startup guards, bootstrap/login/role RBAC (`403` non-admin)/`401` logout revocation/deactivation, and SQLite persistence across restarts. | [`backend/tests/test_auth_day1.py`](../backend/tests/test_auth_day1.py) |

---

## 2. Executed Verification & Regression Results

| Check | Scope | Result | Timing |
| :--- | :--- | :---: | :---: |
| `pytest backend/tests -v` | 47 existing backend tests + 5 new Day 1 auth tests | **52 passed** (`1` Starlette deprecation warning) | `14.02s` |
| `npm test -- --run` (Vitest) | All frontend unit/component test suites (`4` files) | **15 passed** | `5.91s` |
| `npm run build` | TypeScript compilation (`tsc -b`) + Vite bundle | **Succeeded** | `4.37s` |

---

## 3. Known Day 1 Scope Boundaries (Upcoming Days)

- **Day 2:** API key management (`tpk_...`), `owner_id` column migrations across profiling/incident tables, and cross-user isolation checks.
- **Day 3:** Process profiling permissions, `cmdline` redaction, active session/snapshot quotas.
- **Day 4:** Enforcing `get_current_user` across existing REST routes, WebSocket ticket handshake authentication, rate limiting, HTTP body size limits, and Watchdog SSRF protection.
- **Day 5–6:** Frontend Sign-In / Sign-Out & role-aware UI integration, full security regression & browser E2E suite, final documentation.
