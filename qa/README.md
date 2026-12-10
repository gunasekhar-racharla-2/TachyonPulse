# TachyonPulse — Automated QA & Acceptance Audit Suite

This directory contains the isolated automated QA harness, browser E2E suite, controlled workload fixtures, captured evidence, and audit reports for **TachyonPulse**.

## Baseline Environment (Section 0 Verified)

- **OS:** Windows 11 (`10.0.26300`)
- **Python:** `3.14.2` (`backend/.venv`, isolated `qa/.venv`)
- **SQLite:** `3.50.4`
- **Node.js / npm:** `v24.16.0` / `11.18.0`
- **Browser Engine:** Google Chrome `158.0.8127.109` (`playwright 1.65.3` in `qa/.venv`; Microsoft Edge `158.0.4370.61` also available)
- **Git Branch:** `main` (all working-tree changes preserved unstaged)

## Directory Layout

- `config/` — Isolated QA ports, browser settings, viewports, and database configuration.
- `scripts/` — Process orchestration, QA result/defect JSON collectors, and report compilers.
- `tests/` — Section-by-section automated QA runners covering Sections 1 through 9.
- `fixtures/` — Standalone controlled FastAPI target application (`controlled_app.py`) for real external PID, HTTP status, timeout, redirect, bottleneck, and recovery testing.
- `evidence/` — Generated artifacts segregated from source code:
  - `screenshots/` — Desktop, tablet, mobile, interaction, and E2E workflow PNG screenshots.
  - `api/` — Saved HTTP & WebSocket JSON request/response traces.
  - `browser/` — Playwright console logs, failed network logs, overflow checks, and page assertions.
  - `logs/` — Isolated backend, frontend, and demo server stdout/stderr logs.
  - `performance/` — Multi-round throughput, latency percentile, overhead, and memory stability measurements.
  - `database/` — Isolated temporary SQLite databases & schema/row verification snapshots.
- `reports/` — Machine-readable `qa_results.json` and aggregated section outputs.
- Root QA deliverables (`qa/*.md`) — `FINAL_QA_REPORT.md`, `DEFECT_REGISTER.md`, `TEST_EXECUTION_SUMMARY.md`, `PRODUCT_INPUT_OUTPUT_CATALOG.md`, `DEMO_EXECUTION_REPORT.md`, `PERFORMANCE_VALIDATION_REPORT.md`, and `SECURITY_AUDIT_REPORT.md`.

## Isolation Guarantees

1. QA processes bind to dedicated non-conflicting ports (`18000` backend, `15173` frontend dev, `14173` Vite preview, `18050`/`18060` controlled apps).
2. All SQLite databases are created inside `qa/evidence/database/` and never touch `backend/data/tachyonpulse.db`.
3. Browser automation installs live solely in `qa/.venv/`.
