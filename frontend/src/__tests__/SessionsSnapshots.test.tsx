import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { SessionsSnapshotsPage } from "../pages/SessionsSnapshotsPage";
import type { TokenResponse } from "../types/auth";
import type {
  SessionDetailResponse,
  SessionResponse,
  SnapshotResponse,
} from "../types/telemetry";

const sampleSessions: SessionResponse[] = [
  {
    id: "sess-hist-1",
    name: "checkout-baseline",
    target_pid: 4242,
    status: "stopped",
    sample_interval_ms: 500,
    created_at: "2026-12-10T10:00:00Z",
    stopped_at: "2026-12-10T10:02:00Z",
    notes: "Baseline capture",
    metrics_count: 6,
    snapshots_count: 1,
  },
  {
    id: "sess-active-2",
    name: "live-worker-profile",
    target_pid: 4242,
    status: "active",
    sample_interval_ms: 1000,
    created_at: "2026-12-10T10:05:00Z",
    stopped_at: null,
    notes: null,
    metrics_count: 3,
    snapshots_count: 0,
  },
];

const sampleSnapshots: SnapshotResponse[] = [
  {
    id: "snap-diag-1",
    session_id: "sess-hist-1",
    label: "hang-checkout-worker",
    snapshot_type: "diagnostic_hang",
    created_at: "2026-12-10T10:01:30Z",
    pid: 4242,
    metadata: { captured_sections: ["resources", "async", "threads"] },
    payload: {
      resources: {
        process: { pid: 4242, cpu_percent: 44.5, memory_rss_bytes: 96 * 1024 * 1024 },
      },
      async: { current_lag_ms: 145.2, active_task_count: 4 },
      threads: {
        thread_dumps: [
          {
            ident: 101,
            name: "MainThread",
            frames: [
              { filename: "/app/orders.py", lineno: 88, function: "slow_lookup", code_line: "pass" },
            ],
          },
        ],
      },
      unavailable_capabilities: {
        external_stack: "External stack trace unavailable without py-spy.",
      },
    },
  },
];

const sampleDetail: SessionDetailResponse = {
  session: sampleSessions[0],
  summary: {
    session_id: "sess-hist-1",
    session_name: "checkout-baseline",
    status: "stopped",
    target_pid: 4242,
    resource_samples: 4,
    async_samples: 2,
    thread_samples: 2,
    cprofile_snapshots: 1,
    manual_snapshots: 0,
    avg_cpu_percent: 19.4,
    max_cpu_percent: 28.2,
    avg_memory_rss_bytes: 72 * 1024 * 1024,
    max_memory_rss_bytes: 80 * 1024 * 1024,
    avg_event_loop_lag_ms: 14.5,
    max_event_loop_lag_ms: 21.0,
    avg_active_threads: 5,
    total_cprofile_time_ms: 120.5,
    total_cprofile_calls: 850,
  },
  recent_metrics: [
    {
      id: 1,
      session_id: "sess-hist-1",
      recorded_at: "2026-12-10T10:00:10Z",
      metric_type: "resource",
      cpu_percent: 19.4,
      memory_rss_bytes: 72 * 1024 * 1024,
      event_loop_lag_ms: null,
      active_async_tasks: null,
      active_threads: 5,
      payload: {},
    },
    {
      id: 2,
      session_id: "sess-hist-1",
      recorded_at: "2026-12-10T10:00:11Z",
      metric_type: "async",
      cpu_percent: null,
      memory_rss_bytes: null,
      event_loop_lag_ms: 14.5,
      active_async_tasks: 3,
      active_threads: null,
      payload: {},
    },
  ],
  snapshots: [sampleSnapshots[0]],
};

class NoopWebSocket {
  static OPEN = 1;
  readyState = NoopWebSocket.OPEN;
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: ((ev: { code: number; wasClean: boolean }) => void) | null = null;
  onerror: (() => void) | null = null;
  send = vi.fn();
  close = vi.fn();
}

describe("Sessions & Snapshots Browsing Page", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", NoopWebSocket);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("browses historical sessions, inspects metrics, captures snapshots, and views diagnostics", async () => {
    let sessionsState = [...sampleSessions];
    let snapshotsState = [...sampleSnapshots];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/sessions/sess-hist-1?metrics_limit=100&snapshots_limit=25")) {
        return new Response(JSON.stringify(sampleDetail), { status: 200 });
      }
      if (url.includes("/api/v1/sessions?") && method === "GET") {
        return new Response(JSON.stringify(sessionsState), { status: 200 });
      }
      if (url.endsWith("/api/v1/sessions") && method === "POST") {
        const created: SessionResponse = {
          id: "sess-new-3",
          name: "new-audit-run",
          target_pid: 4242,
          status: "active",
          sample_interval_ms: 1000,
          created_at: "2026-12-10T10:08:00Z",
          stopped_at: null,
          notes: null,
          metrics_count: 0,
          snapshots_count: 0,
        };
        sessionsState = [created, ...sessionsState];
        return new Response(JSON.stringify(created), { status: 201 });
      }
      if (url.endsWith("/api/v1/sessions/sess-new-3?metrics_limit=100&snapshots_limit=25")) {
        return new Response(
          JSON.stringify({ session: sessionsState[0], recent_metrics: [], snapshots: [] }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/v1/sessions/sess-active-2/stop") && method === "POST") {
        sessionsState = sessionsState.map((s) =>
          s.id === "sess-active-2" ? { ...s, status: "stopped", stopped_at: "2026-12-10T10:07:00Z" } : s,
        );
        return new Response(JSON.stringify(sessionsState.find((s) => s.id === "sess-active-2")), {
          status: 200,
        });
      }
      if (url.includes("/api/v1/snapshots?") && method === "GET") {
        return new Response(JSON.stringify(snapshotsState), { status: 200 });
      }
      if (url.endsWith("/api/v1/snapshots/snap-diag-1")) {
        return new Response(JSON.stringify(sampleSnapshots[0]), { status: 200 });
      }
      if (url.endsWith("/api/v1/snapshots") && method === "POST") {
        const createdSnap: SnapshotResponse = {
          id: "snap-manual-2",
          session_id: "sess-hist-1",
          label: "after-fix-check",
          snapshot_type: "manual",
          created_at: "2026-12-10T10:09:00Z",
          pid: 4242,
          metadata: {},
          payload: {},
        };
        snapshotsState = [createdSnap, ...snapshotsState];
        return new Response(JSON.stringify(createdSnap), { status: 201 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<SessionsSnapshotsPage />);

    await waitFor(() => {
      expect(screen.getByText("checkout-baseline")).toBeInTheDocument();
      expect(screen.getByText("hang-checkout-worker")).toBeInTheDocument();
    });

    // Select a historical session to load metrics & attached snapshots
    fireEvent.click(screen.getByText("checkout-baseline"));
    await waitFor(() => {
      expect(screen.getByText("19.4%")).toBeInTheDocument();
      expect(screen.getByText("14.50")).toBeInTheDocument();
    });

    // Stop the active session
    fireEvent.click(screen.getByRole("button", { name: /^Stop$/i }));
    await waitFor(() => {
      expect(screen.getByText(/Stopped session/i)).toBeInTheDocument();
    });

    // Select a snapshot and verify diagnostic details, limitations & export links
    fireEvent.click(screen.getByText("hang-checkout-worker"));
    await waitFor(() => {
      expect(screen.getByText(/slow_lookup/i)).toBeInTheDocument();
      expect(screen.getByText(/External stack trace unavailable without py-spy/i)).toBeInTheDocument();
    });

    const createObjectUrl = vi.fn(() => "blob:snap-test");
    const revokeObjectUrl = vi.fn();
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: createObjectUrl,
      revokeObjectURL: revokeObjectUrl,
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    const jsonBtn = screen.getByRole("button", { name: /Export JSON/i });
    const htmlBtn = screen.getByRole("button", { name: /Export HTML/i });
    fireEvent.click(jsonBtn);
    await waitFor(() => {
      expect(createObjectUrl).toHaveBeenCalledTimes(1);
      expect(revokeObjectUrl).toHaveBeenCalledWith("blob:snap-test");
    });
    fireEvent.click(htmlBtn);
    await waitFor(() => {
      expect(createObjectUrl).toHaveBeenCalledTimes(2);
    });
    const snapFetchUrls = vi.mocked(fetch).mock.calls.map(([arg]) => String(arg));
    expect(
      snapFetchUrls.some((u) => u.includes("/api/v1/snapshots/snap-diag-1/export?format=json")),
    ).toBe(true);
    expect(
      snapFetchUrls.some((u) => u.includes("/api/v1/snapshots/snap-diag-1/export?format=html")),
    ).toBe(true);

    // Capture manual snapshot
    fireEvent.change(screen.getByLabelText(/Manual snapshot label/i), {
      target: { value: "after-fix-check" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Capture Snapshot/i }));
    await waitFor(() => {
      expect(screen.getByText(/Captured snapshot "after-fix-check"/i)).toBeInTheDocument();
    });
  });

  it("navigates to Sessions & Snapshots from the top navbar in App", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/ws-ticket")) {
        return new Response(
          JSON.stringify({
            ticket: "ws1_sess_test",
            expires_at: "2099-01-01T00:00:00Z",
            expires_in_seconds: 30,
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
            pid: 4242,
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
      if (url.includes("/api/v1/sessions/sess-hist-1/export")) {
        return new Response("{}", { status: 200 });
      }
      if (url.includes("/api/v1/sessions/sess-hist-1")) {
        return new Response(JSON.stringify(sampleDetail), { status: 200 });
      }
      if (url.includes("/api/v1/sessions")) {
        return new Response(JSON.stringify(sampleSessions), { status: 200 });
      }
      if (url.includes("/api/v1/snapshots")) {
        return new Response(JSON.stringify(sampleSnapshots), { status: 200 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: vi.fn(() => "blob:sess-json"),
      revokeObjectURL: vi.fn(),
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    const token: TokenResponse = {
      access_token: "tp_test_sessions_token",
      token_type: "bearer",
      expires_in: 3600,
      expires_at: "2099-01-01T00:00:00Z",
      user: {
        id: "usr-op",
        username: "operator1",
        role: "operator",
        is_active: true,
        created_at: "2026-12-10T10:00:00Z",
        updated_at: "2026-12-10T10:00:00Z",
      },
    };

    render(<App initialTokenResponse={token} />);
    fireEvent.click(screen.getByRole("button", { name: /Sessions & Snapshots/i }));

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: /Profiling Sessions & Diagnostic Snapshots/i }),
      ).toBeInTheDocument();
    });

    // Trigger session summary + authenticated export + direct compare handoff to Differential Profiling
    fireEvent.click(screen.getByText("checkout-baseline"));
    await waitFor(() => {
      expect(screen.getByLabelText("Session Performance Summary")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByLabelText("Export Session JSON"));
    await waitFor(() => {
      const exportCall = fetchMock.mock.calls.find(([arg]) =>
        String(arg).includes("/api/v1/sessions/sess-hist-1/export?format=json"),
      );
      expect(exportCall).toBeDefined();
      expect(new Headers(exportCall?.[1]?.headers).get("Authorization")).toBe(
        "Bearer tp_test_sessions_token",
      );
    });

    fireEvent.click(screen.getByRole("button", { name: /Compare Session/i }));
    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: /Differential Profiling/i }),
      ).toBeInTheDocument();
    });
  });
});
