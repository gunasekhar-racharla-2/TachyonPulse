# TachyonPulse — Phase 10 Day 4 WebSocket Security Architecture

## 1. Handshake & Authentication Flow

```
Authenticated Client                   FastAPI REST (/auth/ws-ticket)        SQLite (ws_tickets)          WS (/api/v1/ws/metrics)
        |                                         |                                    |                           |
        |--- POST /api/v1/auth/ws-ticket -------->|                                    |                           |
        |    (Authorization: Bearer / X-API-Key)  |-- rate_limit(ws_ticket) ---------->|                           |
        |                                         |-- INSERT sha256(ws1_...), exp ---->|                           |
        |<-- 201 {ticket, expires_in: 30} --------|                                    |                           |
        |                                                                              |                           |
        |--- WS Upgrade /api/v1/ws/metrics?ticket=ws1_... ---------------------------->|                           |
        |                                                                              |<- 1. Check Origin Header  |
        |                                                                              |<- 2. Reject ?token / key  |
        |                                                                              |<- 3. Rate-limit ws_connect|
        |<- UPDATE ws_tickets SET used_at=now WHERE ticket_hash=? AND used_at IS NULL -|                           |
        |   (Verify active user + unbound/non-revoked session_jti before accept())     |                           |
        |<== 101 Switching Protocols ==================================================|                           |
```

## 2. Implemented Protections

- **No Long-Lived Credentials in URLs:** Connections supplying `?token=...` or `?api_key=...` query parameters are immediately closed (`1008`) prior to `websocket.accept()`, with a `ws_auth_failure` security audit event (`reason="credential_in_query_url_forbidden"`).
- **Pre-Accept Origin Validation (CSWSH Defense):** Untrusted browser `Origin` headers outside `TACHYON_CORS_ORIGINS` are rejected (`1008`) before upgrade and ticket consumption.
- **Cryptographically Random Single-Use Tickets:** Tickets (`ws1_<32B urlsafe>`) expire after `TACHYON_WS_TICKET_TTL_SECONDS` (`30` seconds default), are stored strictly as SHA-256 hex digests in `ws_tickets`, never appear in logs (only a 12-char hash fingerprint is logged), and are burned atomically via `UPDATE ... WHERE ticket_hash = ? AND used_at IS NULL`.
- **Session Revocation & Account Binding:** Each ticket issued via Bearer login binds `bound_session_jti`; calling `POST /api/v1/auth/logout` or disabling the user immediately invalidates unconsumed tickets.
- **Connection Quotas & Cleanup:** Both global (`ws_max_connections`, default `50`) and per-user (`ws_max_connections_per_user`, default `10`) caps are tracked under `LiveStreamManager._lock` and cleaned up deterministically inside `finally:`.
- **Inbound Control Authorization & Rate Limiting:**
  - Supported actions are restricted strictly to `ping`, `set_interval`, and `set_pid` via `WsControlMessage`.
  - Payloads `> 8192` characters return `{type: "error", code: "message_too_large"}`.
  - Per-socket sliding-window rate limit (`ws_message_rate_limit_count=30` per `10s`) prevents control-frame flooding (`rate_limit_exceeded` + `ws_rate_limit_exceeded` audit event).
  - Both initial `pid` subscription and runtime `set_pid` requests run `ExternalPidProfiler.ensure_pid_authorized(...)` against the authenticated WebSocket principal; `viewer` users or unauthorized external PIDs return `authorization_denied`.
- **Zero Cross-Tenant Telemetry Leakage:**
  - `_build_telemetry` queries `repository.list_incidents(limit=20, owner_id=caller.id)` so one tenant's outage/incident alerts are never broadcast to another user.
  - `process_metadata` passes through `ExternalPidProfiler.redact_metadata(..., caller=caller)`.
  - `_telemetry_cache` keys snapshots by `(target_pid, caller.id, caller.role)` and cache comparison includes `(target_pid, interval_ms, active_clients, caller.id, caller.role)`.

## 3. Verified Behavior (`test_websocket_ticket_security_day4.py` & `test_websocket_streaming.py`)

- Rejects missing, malformed, unknown, expired, reused, revoked-session, URL-token/API-key, and untrusted-origin handshakes before `accept()`.
- Proves Alice's incidents appear on Alice's socket and are absent (`[]`) from Bob's concurrent socket on the same PID.
- Verifies per-user connection limits (`too_many_connections`), disconnect slot release, viewer redaction (`<redacted>`), unauthorized `set_pid` denial (`authorization_denied`), and message flood rate limiting (`rate_limit_exceeded`).
