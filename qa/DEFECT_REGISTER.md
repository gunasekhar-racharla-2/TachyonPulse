# TachyonPulse — QA Defect Register

Defects discovered during real browser, API, input validation, and end-to-end execution. Pre-fix failure evidence is preserved under `qa/evidence/` prior to applying fixes.

---

## Defect Summary

| ID | Severity | Component | Discovery Test | Status | Pre-Fix Evidence |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **DEF-01** | **High** | `backend/app/profiler/watchdog.py` (`HungProcessMonitor`) | `INP-16` (Section 2) | **Fixed & Verified** | `qa/evidence/api/section2_inputs_pre_fix.json` |
| **DEF-02** | **Medium** | `frontend/src/App.tsx`, `DashboardPage.tsx` (Mobile Layout) | `UI-09` (Section 1) | **Fixed & Verified** | `qa/evidence/screenshots/pre_fix_DEF02_mobile_overflow.png`, `qa/evidence/browser/section1_ui_pre_fix.json` |
| **DEF-03** | **Low** | `frontend/index.html` (Missing Favicon Icon) | `UI-11` (Section 1) | **Fixed & Verified** | `qa/evidence/browser/section1_ui_pre_fix.json` |
| **OBS-01** | **Info** | `frontend/src/App.tsx` (Navigation State on Hard Reload) | `UI-08` (Section 1) | **Open (Documented UX Limitation)** | `qa/evidence/screenshots/12_browser_reload_state.png` |

---

## Detailed Defect Records

### DEF-01: External `health_url` Watch Targets Falsely Trigger Local `event_loop_hang`
- **Severity:** High
- **Discovered By:** `INP-16` (`run_section2_inputs_validation.py`)
- **Preconditions:** Register an external HTTP watch target with `pid=None` and `health_url="http://127.0.0.1:18050/redirect"` while `check_event_loop` defaults to `True`.
- **Expected Result:** Only the configured HTTP `health_url` probe determines health (`follow_redirects=False` without chasing external redirects).
- **Actual Result (Pre-Fix):** `HungProcessMonitor.check_target_now()` evaluated `(target.pid is None or target.pid == self._current_pid)` and inspected TachyonPulse's own 5-second local asyncio lag buffer, falsely failing the external HTTP target with `"Event-loop scheduling lag (332.5 ms) exceeded timeout threshold (150 ms)"`.
- **Root Cause:** `backend/app/profiler/watchdog.py` line 269 enabled local event-loop lag attribution whenever `target.pid is None`, even when monitoring an external `health_url`.
- **Planned Safe Fix:** Restrict local asyncio lag attribution to `(target.pid == self._current_pid or (target.pid is None and target.health_url is None))` so external URL targets without a local PID never inherit TachyonPulse's local loop history.
- **Verification Post-Fix:** Fixed in `backend/app/profiler/watchdog.py`. Re-ran `INP-16` (`PASS`: `healthy=True, failure_kind=None`), full Section 2 validation (`31/31 PASS`), and backend `pytest -v` (`40/40 passed`).

### DEF-02: Horizontal Page Overflow on `390x844` Mobile Viewport (`scrollWidth = 434 > clientWidth = 390`)
- **Severity:** Medium
- **Discovered By:** `UI-09` (`run_section1_ui_browser.py`)
- **Evidence:** `qa/evidence/screenshots/pre_fix_DEF02_mobile_overflow.png` shows the top navigation bar clipping horizontally on a `390px` mobile screen (`scrollWidth: 434`, `clientWidth: 390`) across both Live Monitoring and Sessions & Snapshots views.
- **Root Cause:** Top `<nav>` row and tab strip in `frontend/src/App.tsx` lacked `flex-wrap`, and CSS Grid columns in `DashboardPage.tsx` (`lg:col-span-4`, `lg:col-span-8`) lacked `min-w-0`.
- **Planned Safe Fix:** Add `flex-wrap` and compact responsive spacing on `<nav>` and nav pill buttons in `frontend/src/App.tsx`, plus `min-w-0` on grid tracks in `frontend/src/pages/DashboardPage.tsx` and `frontend/src/pages/SessionsSnapshotsPage.tsx`.
- **Verification Post-Fix:** Fixed in `frontend/src/App.tsx` and `frontend/src/pages/DashboardPage.tsx`. Re-ran `UI-09` (`PASS`: `scrollWidth=390 <= clientWidth=390` across both `14_mobile_viewport_390x844.png` and `15_mobile_sessions_390x844.png`), `npm test` (`10/10 passed`), and `npm run build` (`4.52s`, zero warnings).

### DEF-03: Console `404 Not Found` on Initial Page Load Due to Missing Favicon
- **Severity:** Low
- **Discovered By:** `UI-11` (`run_section1_ui_browser.py`)
- **Expected Result:** Zero unintended console/resource errors on page load.
- **Actual Result (Pre-Fix):** Browser logged `"Failed to load resource: the server responded with a status of 404 (Not Found)"` for automatic `/favicon.ico` lookup.
- **Root Cause:** `frontend/index.html` defined no `<link rel="icon">`.
- **Planned Safe Fix:** Add a lightweight inline SVG `<link rel="icon" type="image/svg+xml" ...>` in `frontend/index.html`.
- **Verification Post-Fix:** Fixed in `frontend/index.html`. Re-ran `UI-11` (`PASS`: `page_errors=0, unintended_console=0, unintended_http_4xx_5xx=0`) across full Section 1 browser traversal.

### OBS-01: Top-Level Tab State Resets to Live Monitoring on Hard Browser Refresh
- **Severity:** Info (Documented UX Limitation)
- **Discovered By:** `UI-08`
- **Observation:** Because `App.tsx` tracks `view` via React `useState<AppView>("live")` rather than URL path routing, reloading the page on Sessions & Snapshots or Differential Profiling cleanly loads the SPA without 404 errors, returning the user to the default Live Monitoring tab. Preserved intentionally to avoid global `window.location` mutations across isolated tests; documented clearly for users.
