import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { AuthProvider } from "../auth/AuthContext";
import { AsyncAlertsPanel } from "../components/AsyncAlertsPanel";
import { FlamegraphPanel } from "../components/FlamegraphPanel";
import { IncidentMonitoringPanel } from "../components/IncidentMonitoringPanel";
import { useLiveTelemetry } from "../hooks/useLiveTelemetry";
import { AccessSecurityPage } from "../pages/AccessSecurityPage";
import { DifferentialProfilingPage } from "../pages/DifferentialProfilingPage";
import { SessionsSnapshotsPage } from "../pages/SessionsSnapshotsPage";
import {
  clearInMemoryAuthToken,
  getInMemoryAuthToken,
} from "../services/authTokenStore";
import type { ApiKeyResponse, TokenResponse } from "../types/auth";

class MockWebSocket {
  static instances: MockWebSocket[] = [];
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;

  readonly url: string;
  readyState = MockWebSocket.CONNECTING;
  sent: string[] = [];
  onopen: ((ev: Event) => void) | null = null;
  onmessage: ((ev: MessageEvent<string>) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  onclose: ((ev: CloseEvent) => void) | null = null;

  constructor(url: string) {
    this.url = url;
    MockWebSocket.instances.push(this);
  }

  send(data: string) {
    this.sent.push(data);
  }

  close() {
    this.readyState = MockWebSocket.CLOSED;
    this.onclose?.(new CloseEvent("close", { code: 1000 }));
  }
}

function makeToken(role: "viewer" | "operator" | "admin", username = `user_${role}`): TokenResponse {
  return {
    access_token: `tp_mem_secret_${role}`,
    token_type: "bearer",
    expires_in: 3600,
    expires_at: "2099-01-01T00:00:00Z",
    user: {
      id: `usr-${role}`,
      username,
      role,
      is_active: true,
      created_at: "2026-12-10T10:00:00Z",
      updated_at: "2026-12-10T10:00:00Z",
    },
  };
}

function WsHarness() {
  const { status, errorMessage } = useLiveTelemetry();
  return (
    <div>
      <span data-testid="ws-state">{status}</span>
      {errorMessage && <span data-testid="ws-err">{errorMessage}</span>}
    </div>
  );
}

describe("Phase 10 Day 5 Frontend Authentication & Security", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    clearInMemoryAuthToken();
    MockWebSocket.instances = [];
    vi.stubGlobal("WebSocket", MockWebSocket);
  });

  afterEach(() => {
    clearInMemoryAuthToken();
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("gates unauthenticated users to LoginView, keeps tokens in memory only, and authenticates REST + WS ticket", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/login") && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        if (body.password === "wrong-pass") {
          return new Response(
            JSON.stringify({ detail: "Invalid username or password." }),
            { status: 401 },
          );
        }
        return new Response(JSON.stringify(makeToken("operator", body.username)), {
          status: 200,
        });
      }
      if (url.includes("/api/v1/auth/ws-ticket")) {
        return new Response(
          JSON.stringify({
            ticket: "ws1_short_lived_ticket",
            expires_at: "2099-01-01T00:00:00Z",
            expires_in: 30,
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/v1/capabilities")) {
        return new Response(
          JSON.stringify({
            python_version: "3.14.2",
            python_implementation: "CPython",
            platform_system: "Windows",
            platform_release: "11",
            architecture: "AMD64",
            pid: 1001,
            sqlite_version: "3.50.4",
            psutil_available: true,
            sys_monitoring_available: true,
            sys_current_frames_available: true,
            sys_remote_exec_available: true,
            tachyon_sampling_available: false,
            py_spy_available: false,
            py_spy_path: null,
            external_stack_mechanisms: [],
            limitations: [],
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    // Unauthenticated renders login card without dashboard tabs
    expect(
      screen.getByText(/Sign in to access live profiling, sessions, and diagnostics/i),
    ).toBeInTheDocument();

    // Validation on empty submission (submit button is last "Sign In" button after mode tab)
    const signInButtons = screen.getAllByRole("button", { name: /^Sign In$/i });
    const submitSignInBtn = signInButtons[signInButtons.length - 1];
    fireEvent.click(submitSignInBtn);
    expect(screen.getByText("Username is required.")).toBeInTheDocument();

    // Invalid login renders backend error safely
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "alice" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "wrong-pass" } });
    fireEvent.click(submitSignInBtn);
    await waitFor(() => {
      expect(screen.getByText("Invalid username or password.")).toBeInTheDocument();
    });

    // Valid login enters dashboard, keeps token only in memory, attaches Bearer & uses WS ticket
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "CorrectPass123!" },
    });
    fireEvent.click(submitSignInBtn);

    await waitFor(() => {
      expect(screen.getByTestId("auth-username")).toHaveTextContent("alice");
      expect(screen.getByTestId("auth-role")).toHaveTextContent("operator");
    });

    expect(getInMemoryAuthToken()).toBe("tp_mem_secret_operator");
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
    expect(window.location.href).not.toContain("tp_mem_secret");

    await waitFor(() => {
      expect(MockWebSocket.instances.length).toBeGreaterThanOrEqual(1);
    });
    const wsUrl = MockWebSocket.instances[0].url;
    expect(wsUrl).toContain("ticket=ws1_short_lived_ticket");
    expect(wsUrl).not.toContain("tp_mem_secret");
    expect(wsUrl).not.toContain("api_key");

    const capCall = fetchMock.mock.calls.find(([u]) => String(u).includes("/api/v1/capabilities"));
    expect(capCall).toBeDefined();
    expect(new Headers(capCall?.[1]?.headers).get("Authorization")).toBe(
      "Bearer tp_mem_secret_operator",
    );
  });

  it("supports initial admin bootstrap and handles 409 already-initialized conflict", async () => {
    let bootstrapAttempt = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/bootstrap") && init?.method === "POST") {
        bootstrapAttempt += 1;
        if (bootstrapAttempt === 1) {
          return new Response(
            JSON.stringify({ detail: "Users already exist; bootstrap disabled." }),
            { status: 409 },
          );
        }
        return new Response(JSON.stringify(makeToken("admin", "root_admin").user), { status: 201 });
      }
      if (url.includes("/api/v1/auth/login") && init?.method === "POST") {
        return new Response(JSON.stringify(makeToken("admin", "root_admin")), { status: 200 });
      }
      if (url.includes("/api/v1/auth/ws-ticket")) {
        return new Response(
          JSON.stringify({
            ticket: "ws1_admin_ticket",
            expires_at: "2099-01-01T00:00:00Z",
            expires_in: 30,
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Admin Bootstrap" }));
    expect(
      screen.getByText(/Initialize the first administrator account/i),
    ).toBeInTheDocument();

    // Password mismatch check
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "root_admin" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "StrongPass123!" } });
    fireEvent.change(screen.getByLabelText("Confirm Administrator Password"), {
      target: { value: "DifferentPass123!" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Initialize Admin Account/i }));
    expect(screen.getByText("Password confirmation does not match.")).toBeInTheDocument();

    // First backend attempt returns 409 -> shows Switch to Sign In CTA
    fireEvent.change(screen.getByLabelText("Confirm Administrator Password"), {
      target: { value: "StrongPass123!" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Initialize Admin Account/i }));
    await waitFor(() => {
      expect(screen.getByText(/Users already exist; bootstrap disabled/i)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Switch to Sign In/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Switch to Sign In/i }));
    expect(
      screen.getByText(/Sign in to access live profiling, sessions, and diagnostics/i),
    ).toBeInTheDocument();

    // Switch back to bootstrap and succeed on 201
    fireEvent.click(screen.getByRole("button", { name: "Admin Bootstrap" }));
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "StrongPass123!" } });
    fireEvent.change(screen.getByLabelText("Confirm Administrator Password"), {
      target: { value: "StrongPass123!" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Initialize Admin Account/i }));
    await waitFor(() => {
      expect(screen.getByTestId("auth-username")).toHaveTextContent("root_admin");
      expect(screen.getByTestId("auth-role")).toHaveTextContent("admin");
    });
  });

  it("revokes session on logout, handles 401 session expiry, and rotates WS tickets on reconnect", async () => {
    vi.useFakeTimers();
    let ticketSeq = 0;
    let return401OnSessions = false;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/ws-ticket")) {
        ticketSeq += 1;
        return new Response(
          JSON.stringify({
            ticket: `ws1_seq_${ticketSeq}`,
            expires_at: "2099-01-01T00:00:00Z",
            expires_in: 30,
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/v1/auth/logout")) {
        return new Response(JSON.stringify({ revoked: true, jti: "jti-1" }), { status: 200 });
      }
      if (url.includes("/api/v1/sessions") && return401OnSessions) {
        return new Response(JSON.stringify({ detail: "Token revoked" }), { status: 401 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    // 1. Fresh ticket on every WS reconnect + cleanup on unmount
    const { unmount } = render(
      <AuthProvider initialTokenResponse={makeToken("operator")}>
        <WsHarness />
      </AuthProvider>,
    );

    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(MockWebSocket.instances).toHaveLength(1);
    expect(MockWebSocket.instances[0].url).toContain("ticket=ws1_seq_1");

    await act(async () => {
      MockWebSocket.instances[0].close();
      vi.advanceTimersByTime(1100);
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(MockWebSocket.instances).toHaveLength(2);
    expect(MockWebSocket.instances[1].url).toContain("ticket=ws1_seq_2");

    unmount();
    vi.useRealTimers();

    // 2. Logout calls revoke endpoint and clears token + returns to login
    const logoutRender = render(<App initialTokenResponse={makeToken("operator")} />);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Sign Out/i })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /Sign Out/i }));
    await waitFor(() => {
      expect(
        screen.getByText(/Sign in to access live profiling, sessions, and diagnostics/i),
      ).toBeInTheDocument();
    });
    expect(getInMemoryAuthToken()).toBeNull();
    const logoutCall = fetchMock.mock.calls.find(
      ([u, i]) => String(u).includes("/api/v1/auth/logout") && i?.method === "POST",
    );
    expect(logoutCall).toBeDefined();
    expect(new Headers(logoutCall?.[1]?.headers).get("Authorization")).toBe(
      "Bearer tp_mem_secret_operator",
    );
    logoutRender.unmount();

    // 3. 401 response clears token and redirects to Sign In with expiry notice
    return401OnSessions = true;
    render(<App initialTokenResponse={makeToken("operator")} />);
    fireEvent.click(screen.getByRole("button", { name: /Sessions & Snapshots/i }));
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent(/Token revoked/i);
    });
    expect(getInMemoryAuthToken()).toBeNull();
  });

  it("manages API keys with one-time secret display, clipboard copy, and revocation confirmation", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });

    const keysList: ApiKeyResponse[] = [
      {
        id: "key-existing",
        user_id: "usr-operator",
        name: "existing-ci",
        key_prefix: "tpk_abcd12",
        role: "viewer" as const,
        created_at: "2026-12-10T10:00:00Z",
        expires_at: null,
        revoked_at: null,
        last_used_at: null,
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/api-keys/key-new") && init?.method === "DELETE") {
        keysList[0] = { ...keysList[0], revoked_at: "2026-12-12T10:05:00Z" };
        return new Response(JSON.stringify(keysList[0]), { status: 200 });
      }
      if (url.includes("/api/v1/auth/api-keys") && (!init?.method || init.method === "GET")) {
        return new Response(JSON.stringify([...keysList]), { status: 200 });
      }
      if (url.includes("/api/v1/auth/api-keys") && init?.method === "POST") {
        const created = {
          api_key: {
            id: "key-new",
            user_id: "usr-operator",
            name: "nightly-ci",
            key_prefix: "tpk_new99",
            role: "operator" as const,
            created_at: "2026-12-12T10:00:00Z",
            expires_at: "2027-01-11T10:00:00Z",
            revoked_at: null,
            last_used_at: null,
          },
          secret_key: "tpk_new99.super_secret_once_only_value",
        };
        keysList.unshift(created.api_key);
        return new Response(JSON.stringify(created), { status: 201 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <AuthProvider initialTokenResponse={makeToken("operator")}>
        <AccessSecurityPage />
      </AuthProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("existing-ci")).toBeInTheDocument();
    });

    // Non-admin should NOT see Admin User Management or Legacy Ownership sections
    expect(screen.queryByText("User Account Management (Admin)")).not.toBeInTheDocument();
    expect(screen.queryByText("Legacy Historical Records (Admin)")).not.toBeInTheDocument();

    // Create new key -> reveals one-time secret + copy
    fireEvent.change(screen.getByLabelText("Key Name"), { target: { value: "nightly-ci" } });
    fireEvent.click(screen.getByRole("button", { name: /Create API Key/i }));

    await waitFor(() => {
      expect(screen.getByTestId("one-time-api-key-secret")).toHaveTextContent(
        "tpk_new99.super_secret_once_only_value",
      );
    });
    fireEvent.click(screen.getByRole("button", { name: /Copy Key/i }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith("tpk_new99.super_secret_once_only_value");
    });

    // Dismiss hides secret from DOM
    fireEvent.click(screen.getByRole("button", { name: /Dismiss Secret/i }));
    expect(screen.queryByTestId("one-time-api-key-secret")).not.toBeInTheDocument();

    // Revocation requires explicit confirmation before DELETE fires
    const revokeBtns = screen.getAllByRole("button", { name: /^Revoke$/i });
    fireEvent.click(revokeBtns[0]);
    expect(
      fetchMock.mock.calls.some(([u, i]) => String(u).includes("/key-new") && i?.method === "DELETE"),
    ).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Confirm Revoke" }));
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([u, i]) => String(u).includes("/key-new") && i?.method === "DELETE"),
      ).toBe(true);
    });
  });

  it("enforces viewer read-only UX and exposes admin user + legacy management tools for admins", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/users") && (!init?.method || init.method === "GET")) {
        return new Response(
          JSON.stringify([
            makeToken("admin", "admin_owner").user,
            makeToken("viewer", "alice_viewer").user,
          ]),
          { status: 200 },
        );
      }
      if (url.includes("/api/v1/auth/legacy/summary")) {
        return new Response(
          JSON.stringify({
            sessions: 2,
            snapshots: 1,
            comparisons: 1,
            incidents: 0,
            watch_targets: 0,
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/v1/auth/legacy/claim") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            target_user_id: "usr-admin",
            claimed_counts: {
              sessions: 2,
              snapshots: 1,
              comparisons: 1,
              incidents: 0,
              watch_targets: 0,
            },
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    // Viewer role hides/disables mutating controls across profiling pages & panels
    const { unmount } = render(
      <AuthProvider initialTokenResponse={makeToken("viewer")}>
        <AsyncAlertsPanel
          asyncMetrics={{
            captured_at: "2026-12-10T10:00:00Z",
            loop_running: true,
            probe_interval_ms: 100,
            current_lag_ms: 1,
            max_lag_ms: 1,
            avg_lag_ms: 1,
            lag_threshold_ms: 50,
            active_task_count: 1,
            total_tasks_tracked: 1,
            completed_tasks_count: 0,
            failed_tasks_count: 0,
            blocker_events_count: 0,
            profiler_overhead_ms: 0.1,
            tasks: [],
            recent_blockers: [],
          }}
          isCurrentProcess={true}
        />
        <FlamegraphPanel liveFlamegraph={null} isCurrentProcess={true} />
        <IncidentMonitoringPanel defaultPid={1001} />
        <SessionsSnapshotsPage />
        <DifferentialProfilingPage />
      </AuthProvider>,
    );

    expect(screen.getByRole("button", { name: "Set Threshold" })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Simulate Loop Blocker/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Capture" })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Add Watch Target/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Start Session/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Capture Snapshot/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Record Session \+ cProfile/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /^Compare$/i })).toBeDisabled();

    unmount();

    // Admin role sees User Management + Legacy Ownership claim workflow
    render(
      <AuthProvider initialTokenResponse={makeToken("admin", "admin_owner")}>
        <AccessSecurityPage />
      </AuthProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("User Account Management (Admin)")).toBeInTheDocument();
      expect(screen.getByText("alice_viewer")).toBeInTheDocument();
      expect(screen.getByText("Legacy Historical Records (Admin)")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Claim Legacy Ownership/i }));
    fireEvent.click(screen.getByRole("button", { name: /Confirm Audit Claim/i }));

    await waitFor(() => {
      expect(screen.getByText(/Claimed S:2/i)).toBeInTheDocument();
    });
  });
});
