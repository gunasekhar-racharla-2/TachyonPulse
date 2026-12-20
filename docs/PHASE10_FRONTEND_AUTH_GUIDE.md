# TachyonPulse — Frontend Authentication, Session & RBAC Architecture Guide

This guide documents how the TachyonPulse React frontend (`frontend/src/`) integrates with Phase 10 backend authentication (`POST /api/v1/auth/*`, `Authorization: Bearer`, and `POST /api/v1/auth/ws-ticket`).

## 1. First-Time Login & Admin Bootstrap

1. On initial load, unauthenticated users see `<LoginView />` (`frontend/src/components/LoginView.tsx`) instead of dashboard navigation or telemetry panels.
2. **Initial Setup (`Admin Bootstrap` tab):** Calls `POST /api/v1/auth/bootstrap` once on a fresh database to provision the initial `admin` user and then signs in via `POST /api/v1/auth/login`. If accounts already exist, the backend returns HTTP `409 Conflict` and the UI offers a one-click **Switch to Sign In** action.
3. **Sign In:** Calls `POST /api/v1/auth/login` with trimmed username and password, disables duplicate submits while loading, displays structured errors on HTTP `401`/`429`, and clears plaintext password state after submission. Public self-registration is intentionally disabled; new users are provisioned solely by administrators.

## 2. In-Memory Token Session & Lifecycle

- **Memory-Only Token Store (`frontend/src/services/authTokenStore.ts`):** Bearer tokens reside strictly in module-scoped JavaScript variables. Nothing authentication-related is stored in `window.localStorage`, `window.sessionStorage`, cookies, or URL query strings.
- **Full-Page Refresh:** Reloading the browser clears JavaScript heap state and cleanly returns the user to `<LoginView />`, avoiding long-lived token persistence in XSS-accessible Web Storage.
- **Expiration & 401 Interception (`frontend/src/auth/AuthContext.tsx` & `apiClient.ts`):** `AuthContext` schedules an automatic client-side expiry timer (capped cleanly at 24h to respect 32-bit `setTimeout` limits) and registers an unauthorized callback triggered whenever an authenticated REST call returns HTTP `401`, returning the user to `<LoginView />` with a session-expiration notice.
- **Explicit Sign Out:** Clicking **Sign Out** calls `POST /api/v1/auth/logout` with the active bearer token so the backend revokes its `jti`, clears in-memory state immediately, and stops live WebSocket reconnections.

## 3. Authenticated REST Calls & Blob Downloads

- All REST requests route through `performAuthorizedFetch` in `frontend/src/services/apiClient.ts`, attaching `Authorization: Bearer <token>` and using bounded `AbortController` timeouts.
- All JSON and HTML diagnostic exports (Sessions, Snapshots, Incident Reports, and Differential Comparisons) execute via authenticated `fetch` -> `Blob` -> temporary `URL.createObjectURL` -> synthetic click -> immediate `URL.revokeObjectURL`, rather than unauthenticated `<a href>` navigation.

## 4. Short-Lived WebSocket Ticket Handshake

1. Before opening `/api/v1/ws/metrics`, `useLiveTelemetry` (`frontend/src/hooks/useLiveTelemetry.ts`) requests `POST /api/v1/auth/ws-ticket` using the in-memory Bearer token.
2. The resulting single-use, 30-second ticket (`ws1_...`) is passed cleanly as `?ticket=...`. Bearer tokens and API keys are never embedded in WebSocket URLs.
3. Every reconnect obtains a fresh single-use ticket. On logout, `401`, or component unmount, timers are cleared and active sockets closed.

## 5. Role-Based UI & Access Management (`Access & API Key Security`)

| Role | Live Telemetry & Accessible Exports | Profiling Mutations, Watchdog & Sessions | Loop Blocker Simulator (`SANDBOX`) | API Key Creation Scope | User & Legacy Ownership Admin |
|---|---|---|---|---|---|
| **`viewer`** | Yes (read-only notice shown) | Disabled | Disabled | Up to `viewer` | Hidden |
| **`operator`** | Yes | Enabled | Disabled (admin-only on backend) | Up to `operator` | Hidden |
| **`admin`** | Yes | Enabled | Enabled (when backend permits) | Up to `admin` (+ team view) | Full management + confirmed `legacy_unowned` claim |

Programmatic API keys created in `AccessSecurityPage.tsx` reveal their `secret_key` **once** upon creation (stored server-side only as SHA-256 hashes), provide one-click clipboard copy, and require two-step confirmation prior to revocation (`DELETE /api/v1/auth/api-keys/{key_id}`).
