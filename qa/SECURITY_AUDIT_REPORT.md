# TachyonPulse — Security Audit Report

**Generated:** `2026-12-10T11:48:42.315492+00:00`

---

## Security & Input Boundary Controls Verified

| Test ID | Control Tested | Status | Verified Result |
| :--- | :--- | :---: | :--- |
| `INP-02` | Invalid PID 0 rejected | **PASS** | HTTP 400 code=invalid_pid |
| `INP-10` | Malformed health URL rejected | **PASS** | HTTP 422 |
| `INP-11` | Unsupported URL scheme ftp:// rejected | **PASS** | HTTP 422 |
| `INP-16` | HTTP 302 redirect NOT followed (follow_redirects=False) | **PASS** | healthy=True, failure_kind=None, reason=Target passed health check. |
| `WS-01` | Concurrent WS clients, intervals, invalid/oversized payloads, ping/pong, PID switch, and target crash pause | **PASS** | clients=2, delta=624.1ms, codes=[invalid_ws_message,message_too_large], reconnect_ok=True, paused_on_exit=True |
| `DIFF-02` | Real two-session differential comparison, persistence, history, diff flamegraph, and HTML XSS escaping | **PASS** | compat=compatible, fn_count=20, in_history=True, xss_escaped=True |
| `DIFF-04` | Open generated HTML comparison & diagnostic reports in real Chrome browser and assert zero XSS alert dialogs | **PASS** | cmp_ok=True (alerts=0), diag_ok=True (alerts=0) |
| `SEC-01` | CORS preflight allows configured local origins and rejects disallowed untrusted origins | **PASS** | evil_header=None, allowed_header=http://127.0.0.1:15173 |
| `SEC-02` | Error responses return structured JSON without Python stack trace or internal file path leakage | **PASS** | statuses=[400, 404, 422], leaks=0 |
| `SEC-03` | Secret scan, zero staged files, and gitignore verification (.env, .venv, *.db*, node_modules) | **PASS** | secret_hits=0, staged='', db_isolation=True |

---

## Key Security Audit Findings

1. **WebSocket Frame Protection:** Oversized inbound control frames (`9,000` chars > `8,192` cap) cleanly returned `message_too_large` error frames; malformed JSON returned `invalid_ws_message`.
2. **Watchdog URL & Redirect Safety:** Unsupported URL schemes (`ftp://`, `javascript:`) failed Pydantic/backend validation (`HTTP 422`); HTTP health probes use explicit `follow_redirects=False`; `DEF-01` external URL `event_loop_hang` misattribution was identified and fixed.
3. **HTML Report XSS Protection:** Injecting `<script>alert('xss')</script>` into session & comparison names escaped cleanly (`&lt;script&gt;...`) with **0** Chrome alert dialogs when opened directly in Playwright.
4. **CORS & Error Sanitization:** Untrusted origin (`https://evil.example`) received no `Access-Control-Allow-Origin` header (`None`), while error payloads returned structured JSON without stack tracebacks.
5. **Secrets & Git Hygiene:** Repository scan found **0** API keys/secrets; `0` changes staged; `.venv/`, `qa/.venv/`, `.env*`, `node_modules/`, `dist/`, and `*.db*` are verified ignored.
