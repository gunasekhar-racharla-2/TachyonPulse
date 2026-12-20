# TachyonPulse — Phase 10 QA Plan

**Date:** 2026-12-20
**Project:** TachyonPulse — Zero-Overhead Production Async & Thread Profiler
**Branch / Baseline Commit:** `main` @ `2d704bbce22ab2fcb894a60da0997ae12db0048e`
**Phase:** Phase 10 Day 6 — Final QA, Security Regression & Submission Readiness

## 1. Scope & Objectives

Validate the complete TachyonPulse platform after Phase 10 Days 1–5 to establish readiness for internship submission and customer demonstration without modifying working security controls or introducing new features.

## 2. Test Environment & Tool Versions

| Component | Observed Value |
| :--- | :--- |
| **Operating System** | Microsoft Windows 11 Home Single Language, 10.0.26300, 64-bit |
| **CPU / Memory** | 13th Gen Intel Core i5-13420H (8 cores / 12 logical processors), 15.64 GB RAM |
| **Python / Backend** | Python `3.14.2`, FastAPI `0.166.0`, Pydantic `2.14.4`, `psutil 7.2.2`, SQLite `3.50.4` |
| **Node.js / Frontend** | Node `v24.16.0`, npm `11.18.0`, Vitest `3.2.7`, Vite `6.4.6` |
| **Browser Automation** | Google Chrome (headless via Playwright in isolated QA venv) |
| **Database Isolation** | Ephemeral temp SQLite WAL databases; `backend/data/` and `qa/phase9/` untouched |

## 3. Execution Stages

| Stage | Activity | Verification Method |
| :--- | :--- | :--- |
| **Stage 1** | Repository & product audit | Git baseline/remote check, live FastAPI route-table enumeration (`46` REST + `1` WS), config & docs review |
| **Stage 2** | Full regression testing | `pytest backend/tests -v`, `npm test -- --run`, `npx tsc --noEmit`, `npm run build` |
| **Stage 3** | Security acceptance matrix | Isolated harness covering auth, RBAC, IDOR, API keys, WS tickets/Origin/controls, SSRF, `413` body limits, `429` rate limits |
| **Stage 4** | Reliability & recovery | SQLite WAL integrity (`PRAGMA integrity_check`), restart watch-target restoration, stale active-session recovery |
| **Stage 5** | Reproducible performance validation | Solo live Uvicorn multi-round benchmarks (`250` reqs/round, `4` workers, `5` rounds/mode; `3` rounds `cProfile`; sustained `3` sessions + `3` WS) |
| **Stage 6** | Customer acceptance (E2E) | 10 real customer workflows in headless Chrome with screenshots & JSON report under `qa/phase10/` |
| **Stage 7** | Final documentation | 7 Phase 10 Day 6 reports under `docs/` |
| **Stage 8** | Final review | `git diff --check`, secret/path/artifact scan, git status verification (zero staging/commits) |

## 4. Safety & Integrity Rules

- Zero `git add`, `git commit`, `git push`, `amend`, `reset`, or `clean`.
- `qa/phase9/` preserved untouched.
- Zero external metadata/private network requests; SSRF checks use validation & local fixtures.
- Universal `< 2%` profiling overhead is not claimed without supporting measurements.
- External cloud/TLS deployment is marked **NOT TESTED** / **BLOCKED** where not executed.
