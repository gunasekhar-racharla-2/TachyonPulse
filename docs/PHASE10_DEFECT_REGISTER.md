# TachyonPulse — Phase 10 Defect & Observation Register

**Date:** 2026-12-20
**Baseline Commit:** `2d704bbce22ab2fcb894a60da0997ae12db0048e`

No **Critical (P0)** or **High (P1)** security or functional defects were found during Phase 10 Day 6 validation. All items below are minor/low-severity observations or documented environmental limitations.

| ID | Severity | Area | Description | Impact / Status |
| :--- | :---: | :--- | :--- | :--- |
| **DEF-P10-001** | Low (Doc) | `README.md` | `README.md` previously listed pre-Phase-10 test counts (`46` backend / `15` frontend) and omitted Phase 10 auth/RBAC/WS-ticket setup & report links. | **Resolved** during Final Submission Polish (`README.md` updated to `94`/`20`, Phase 10 endpoints, and all 7 Day 6 report links). |
| **DEF-P10-002** | Low (Meta) | `backend/app/core/config.py`, `backend/.env.example` | `Settings.app_version` and `TACHYON_APP_VERSION` in `.env.example` were `"0.2.0"` while `frontend/package.json` and `StatusHeader.tsx` reported `0.3.0`. | **Resolved** during Final Submission Polish (both aligned to `"0.3.0"`; local untracked `backend/.env` can be updated manually to match). |
| **DEF-P10-003** | Low (UX) | Frontend Logout | Under heavy CPU contention, signing out immediately after login allowed one already-dispatched background request to hit FastAPI right after token revocation, logging a single browser `401 (Unauthorized)` console message (not reproduced in clean solo run; `0` errors). | Confirms immediate server-side revocation; optional polish: abort active fetch controllers on `logout()`. **Open**. |
| **DEF-P10-004** | Low (Perf) | Backend Memory | Under sustained loopback HTTP bursts (`250` req/round), worker RSS exhibits a sawtooth pattern (~16–19 MB climb before cyclic GC drops RSS back to `~88–106 MB`). | Not an unbounded leak (reclaimed cleanly), but worth investigating cyclic references in future optimization work. **Open**. |
| **DEF-P10-005** | Low (Hardening) | `backend/app/main.py` | `CORSMiddleware` uses `allow_methods=["*"]` and `allow_headers=["*"]` with `allow_credentials=True` while strictly restricting `allow_origins` (and failing closed on `*` or empty origins in production). | **Accepted (No Proven Defect)**: Browsers block credentialed CORS responses for any disallowed origin regardless of method/header wildcards. Optional enterprise hardening: tighten to explicit `GET,POST,PATCH,DELETE,OPTIONS` and `Authorization,Content-Type,X-API-Key,X-Request-ID` allowlists. |
| **LIM-P10-001** | Info (Limit) | External PID Profiling | Out-of-process stack sampling is unavailable on CPython `3.14.2` Windows without `py-spy` or Python 3.15 `profiling.sampling`. | Handled honestly via `/api/v1/capabilities` and `501`/unavailable UI disclosures. **Documented Limitation**. |
| **LIM-P10-002** | Info (Limit) | Deployment / TLS | Remote HTTPS/WSS reverse-proxy deployment (Nginx/Caddy) was not executed against a public cloud host. | Local/loopback verification complete; remote deployment remains **NOT TESTED**. |
| **LIM-P10-003** | Info (Limit) | Overhead Target | Universal `< 2%` throughput overhead is not achieved under active `cProfile` (`+36.95%` degradation measured). | Disclosed transparently in API and UI. **Documented Limitation**. |
