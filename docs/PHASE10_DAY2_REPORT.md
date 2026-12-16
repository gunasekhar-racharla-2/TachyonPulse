# TachyonPulse — Phase 10 Day 2 Implementation & Test Report

- **Date:** `2026-12-16`
- **Milestone:** Phase 10 Day 2 — API Key Lifecycle, Online SQLite Backup/Migration & Multi-Tenant Data Isolation
- **Base Commit:** `0358b6d` (`main`)

---

## 1. Implementation Summary

### A. API Key Lifecycle (`auth/security.py`, `auth/service.py`, `routes/auth.py`, `dependencies.py`)
- **Secure Key Generation & Hashing:** Keys use `tpk_<12hex>.<32B_csprng_secret>`. Plaintext `secret_key` is returned **once** on `POST /api/v1/auth/api-keys` and never logged (`capsys` verified) or stored. SQLite `api_keys` persists `key_prefix` and SHA-256 hex digest (`key_hash`), checked in constant time (`hmac.compare_digest`).
- **Dual Header Support & Scope:** Supports `X-API-Key: tpk_...` and `Authorization: Bearer tpk_...`. Key role is capped cleanly to the caller's role (`403` on privilege escalation attempts), `last_used_at` updates on authentication, and expired keys, revoked keys, or deactivated owner accounts fail immediately with `401 Unauthorized`.
- **Ownership & Management:** `GET /api/v1/auth/api-keys` lists user's own keys without secret hashes; `DELETE /api/v1/auth/api-keys/{key_id}` revokes caller's own key (`404` across users; admin `admin_override=true` emits structured `api_key_admin_revoked` log).

### B. Multi-Tenant Ownership Isolation (`database.py`, `repository.py`, `session_manager.py`, `differential.py`, `watchdog.py`, routes)
- Added `owner_id` column + index (`idx_<table>_owner`) to `profiling_sessions`, `snapshots`, `session_comparisons`, `incidents`, and `watch_targets`.
- Enforced repository-level `owner_id` filtering on creates, lists, reads, metric queries, stops, comparisons (rejecting cross-user baseline/comparison pairing), watch-target checks/deletions, `cprofile?session_id=` captures (validated before running CPU capture), and JSON/HTML exports.
- Cross-user lookups consistently return **`404 Resource not found`** to prevent UUID enumeration.
- Deliberate admin cross-tenant oversight (`?include_all=true`, rejected with `403` for non-admins) and explicit `legacy_unowned` claims emit structured `app.security` audit logs.

### C. Pre-Migration Online SQLite Backup & Historical Data Recovery (`database.py`, `routes/auth.py`)
- Before executing any `ALTER TABLE ... ADD COLUMN owner_id` on an existing file-backed DB, `SQLiteDatabase.initialize()` creates a verified online backup via `sqlite3.Connection.backup()` (`<db_path>.bak-pre-p10-day2-<timestamp>`) and verifies `PRAGMA integrity_check == 'ok'`.
- Existing pre-migration records retain explicit `owner_id = 'legacy_unowned'` (never silently assigned to an arbitrary developer account), remaining inaccessible to `viewer`/`operator` users (`404`).
- Added admin-only `GET /api/v1/auth/legacy/summary` and `POST /api/v1/auth/legacy/claim` (audited via `admin_legacy_ownership_claimed`).

---

## 2. Migration & Recovery Procedure

1. **Automated Pre-Migration Backup:** Startup automatically saves `<db_path>.bak-pre-p10-day2-<YYYYMMDDTHHMMSSZ>` via SQLite online backup API before schema alteration.
2. **Verify Backup Integrity:** `sqlite3 <backup_file> "PRAGMA integrity_check;"` (already verified inside `create_online_backup`).
3. **Rollback / Recovery:** Stop the TachyonPulse backend, restore the timestamped `.bak-pre-p10-day2-*` file cleanly over `tachyonpulse.db` (removing matching `-wal`/`-shm` files from the failed run), and restart.
4. **Historical Record Claiming (Optional):** Bootstrap/log in as an `admin`, inspect `GET /api/v1/auth/legacy/summary`, and call `POST /api/v1/auth/legacy/claim` with `{"target_user_id": "<uid>"}` to deliberately assign historical records.

---

## 3. Verification Results (Post-Final Code Edit)

- **Isolated DB Copy + Local DB Migration Verification:**
  - Copy test & real `backend/data/tachyonpulse.db` both created verified `.bak-pre-p10-day2-*` backups, applied all `5` `owner_id` migrations idempotently, and passed integrity checks cleanly.
- **Day 2 New Security Tests (`pytest backend/tests/test_auth_api_keys_and_isolation_day2.py`):** **4 passed**:
  1. `test_api_key_lifecycle_headers_expiration_revocation_and_security`
  2. `test_legacy_db_online_backup_migration_and_explicit_admin_claim`
  3. `test_cross_user_isolation_and_idor_matrix` (17 cross-user IDOR `404` probes + `403` override rejections + audited admin `?include_all=true`)
  4. `test_migration_failure_raises_storage_error_without_losing_backup`
- **Full Backend Regression (`pytest backend/tests -v`):** **`56 passed`**, `1` Starlette deprecation warning in **`27.17s`**.
- **Frontend Regression (`npm test -- --run`):** **`15 passed`** across `4` test files in **`25.04s`**.
- **Frontend Production Build (`npm run build`):** Succeeded in **`6.99s`**.

---

## 4. API Key Usage & Security Limitations

- **API Key Authentication:** Pass `X-API-Key: tpk_<id>.<secret>` or `Authorization: Bearer tpk_<id>.<secret>`. Keys expire after configured `expires_in_days` (1–3650 days or null) and revoke immediately via `DELETE /api/v1/auth/api-keys/{key_id}`.
- **Remaining Limitations (Scheduled for Days 3–5):**
  1. Existing operational REST endpoints still allow unauthenticated local/test calls when **no** auth headers are passed (`get_optional_user`) until Day 4 enforces mandatory global auth + WebSocket tickets.
  2. Live WebSocket telemetry (`/api/v1/ws/metrics`) still streams global `active_incidents` and allows unauthenticated WS connections on `Origin`-approved hosts until Day 4 WebSocket ticket authentication.
  3. Host PID discovery still exposes full command lines and lacks per-user active session/snapshot quotas until Day 3.
  4. Frontend Sign-In & API Key management UI will be added on Day 5.
