import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { IncidentMonitoringPanel } from "../components/IncidentMonitoringPanel";
import { DashboardPage } from "../pages/DashboardPage";
import type {
  IncidentDetailResponse,
  IncidentResponse,
  WatchTargetResponse,
} from "../types/telemetry";

class MockWebSocket {
  static instances: MockWebSocket[] = [];
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;

  readyState = MockWebSocket.CONNECTING;
  onopen: ((ev: Event) => void) | null = null;
  onmessage: ((ev: MessageEvent<string>) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  onclose: ((ev: CloseEvent) => void) | null = null;

  constructor(public readonly url: string) {
    MockWebSocket.instances.push(this);
  }
  send() {}
  close() {
    this.readyState = MockWebSocket.CLOSED;
  }
  triggerOpen() {
    this.readyState = MockWebSocket.OPEN;
    this.onopen?.(new Event("open"));
  }
  triggerMessage(payload: unknown) {
    this.onmessage?.(new MessageEvent("message", { data: JSON.stringify(payload) }));
  }
}

const sampleTargets: WatchTargetResponse[] = [
  {
    id: "tgt-1",
    name: "payment-worker",
    pid: 2222,
    health_url: "http://127.0.0.1:9001/health",
    check_interval_ms: 2000,
    timeout_ms: 500,
    cooldown_sec: 30,
    failure_threshold: 1,
    check_event_loop: false,
    enabled: true,
    consecutive_failures: 1,
    last_checked_at: "2026-12-10T10:30:00Z",
    last_status: "unresponsive",
    last_latency_ms: 505,
    last_error: "Health check timed out after 500 ms",
    active_incident_id: "inc-1",
  },
];

const sampleIncidents: IncidentResponse[] = [
  {
    id: "inc-1",
    target_id: "tgt-1",
    target_name: "payment-worker",
    pid: 2222,
    health_url: "http://127.0.0.1:9001/health",
    status: "investigating",
    severity: "critical",
    failure_kind: "unresponsive_timeout",
    detection_reason: "Health check timed out after 500 ms while PID 2222 remains alive.",
    detected_at: "2026-12-10T10:30:00Z",
    last_seen_at: "2026-12-10T10:30:02Z",
    recovered_at: null,
    occurrence_count: 2,
    snapshot_id: "snap-1",
    capabilities: {},
    details: {},
  },
  {
    id: "inc-2",
    target_id: "tgt-2",
    target_name: "local-api",
    pid: 1001,
    health_url: null,
    status: "recovered",
    severity: "warning",
    failure_kind: "event_loop_hang",
    detection_reason: "Event-loop lag exceeded 100 ms.",
    detected_at: "2026-12-10T10:15:00Z",
    last_seen_at: "2026-12-10T10:15:05Z",
    recovered_at: "2026-12-10T10:16:00Z",
    occurrence_count: 1,
    snapshot_id: "snap-2",
    capabilities: {},
    details: {},
  },
];

const sampleDetail: IncidentDetailResponse = {
  incident: sampleIncidents[0],
  snapshot: {
    id: "snap-1",
    session_id: null,
    label: "hang-payment-worker",
    snapshot_type: "diagnostic_hang",
    created_at: "2026-12-10T10:30:00Z",
    pid: 2222,
    metadata: {},
    payload: {
      resources: {
        process: { cpu_percent: 42.5, memory_rss_bytes: 80 * 1024 * 1024, num_threads: 6 },
      },
      threads: {
        thread_dumps: [
          {
            ident: 10,
            name: "WorkerThread-1",
            daemon: true,
            frames: [
              {
                filename: "/app/worker.py",
                lineno: 77,
                function: "wait_for_lock",
                code_line: "lock.acquire()",
              },
            ],
          },
        ],
      },
      async: {
        current_lag_ms: 0,
        tasks: [],
      },
      unavailable_capabilities: {
        async: "Coroutine states are only inspectable for the local FastAPI process.",
      },
    },
  },
};

describe("Incident Monitoring Panel & Live WebSocket Alerts", () => {
  beforeEach(() => {
    MockWebSocket.instances = [];
    vi.stubGlobal("WebSocket", MockWebSocket);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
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
              external_stack_mechanisms: ["self_current_frames"],
              limitations: [],
            }),
            { status: 200 },
          );
        }
        if (url.includes("/api/v1/processes")) {
          return new Response(JSON.stringify([]), { status: 200 });
        }
        if (url.includes("/api/v1/incidents/targets") && init?.method === "POST") {
          return new Response(
            JSON.stringify({
              ...sampleTargets[0],
              id: "tgt-new",
              name: "new-service",
            }),
            { status: 201 },
          );
        }
        if (url.includes("/api/v1/incidents/targets")) {
          return new Response(JSON.stringify(sampleTargets), { status: 200 });
        }
        if (url.includes(`/api/v1/incidents/${sampleIncidents[0].id}`)) {
          return new Response(JSON.stringify(sampleDetail), { status: 200 });
        }
        if (url.includes("/api/v1/incidents")) {
          return new Response(JSON.stringify(sampleIncidents), { status: 200 });
        }
        return new Response(JSON.stringify([]), { status: 200 });
      }),
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("displays incident history, filters, snapshot diagnostics, limitations, and exports", async () => {
    render(<IncidentMonitoringPanel defaultPid={1001} />);

    await waitFor(() => {
      expect(screen.getAllByText("payment-worker").length).toBeGreaterThanOrEqual(2);
    });
    expect(screen.getByText("local-api")).toBeInTheDocument();

    // Filter to recovered only
    fireEvent.click(screen.getByRole("button", { name: "recovered" }));
    expect(screen.getByText("local-api")).toBeInTheDocument();

    // Reset to all and search for payment-worker
    fireEvent.click(screen.getByRole("button", { name: "all" }));
    fireEvent.change(screen.getByPlaceholderText("Search target, PID, reason..."), {
      target: { value: "payment" },
    });
    expect(screen.queryByText("local-api")).not.toBeInTheDocument();

    // Click incident to load diagnostic snapshot detail, capability limitation, and exports
    fireEvent.click(
      screen.getByText(/Health check timed out after 500 ms while PID 2222 remains alive/),
    );
    await waitFor(() => {
      expect(screen.getByText("WorkerThread-1")).toBeInTheDocument();
    });
    expect(screen.getByText("wait_for_lock()")).toBeInTheDocument();
    expect(screen.getByText("Capability Limitations for Target Process")).toBeInTheDocument();
    const createObjectUrl = vi.fn(() => "blob:inc-snap");
    const revokeObjectUrl = vi.fn();
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: createObjectUrl,
      revokeObjectURL: revokeObjectUrl,
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    fireEvent.click(screen.getByRole("button", { name: "JSON" }));
    await waitFor(() => {
      expect(createObjectUrl).toHaveBeenCalledTimes(1);
      expect(revokeObjectUrl).toHaveBeenCalledWith("blob:inc-snap");
    });
    fireEvent.click(screen.getByRole("button", { name: "HTML Report" }));
    await waitFor(() => {
      expect(createObjectUrl).toHaveBeenCalledTimes(2);
    });
    const fetchUrls = vi.mocked(fetch).mock.calls.map(([arg]) => String(arg));
    expect(fetchUrls.some((u) => u.includes("/api/v1/snapshots/snap-1/export?format=json"))).toBe(
      true,
    );
    expect(fetchUrls.some((u) => u.includes("/api/v1/snapshots/snap-1/export?format=html"))).toBe(
      true,
    );
  });

  it("integrates live WebSocket active_incidents into DashboardPage alert banner", async () => {
    render(<DashboardPage />);
    const ws = MockWebSocket.instances[0];

    await act(async () => {
      ws.triggerOpen();
      ws.triggerMessage({
        type: "telemetry",
        timestamp: "2026-12-10T10:30:02Z",
        target_pid: 1001,
        is_current_process: true,
        profiler_status: {
          async_profiler_running: true,
          database_connected: true,
          database_wal_enabled: true,
          uptime_seconds: 10,
          active_ws_clients: 1,
          stream_interval_ms: 2000,
        },
        process_metadata: {
          pid: 1001,
          ppid: 1,
          name: "python.exe",
          exe: "python.exe",
          cmdline: [],
          cwd: "/app",
          status: "running",
          username: "dev",
          create_time_epoch: 1700000000,
          uptime_seconds: 10,
          num_threads: 4,
          cpu_percent: 2,
          memory_rss_bytes: 20 * 1024 * 1024,
          memory_vms_bytes: 40 * 1024 * 1024,
          memory_percent: 0.2,
          is_python_process: true,
          is_current_process: true,
          stack_sampling_supported: true,
          stack_sampling_mechanism: "self_current_frames",
          stack_sampling_reason: "In-process",
        },
        resources: {
          captured_at: "2026-12-10T10:30:02Z",
          collection_overhead_ms: 0.5,
          system: {
            cpu_percent: 10,
            cpu_count_logical: 8,
            cpu_count_physical: 4,
            memory_total_bytes: 16 * 1024 ** 3,
            memory_available_bytes: 8 * 1024 ** 3,
            memory_used_bytes: 8 * 1024 ** 3,
            memory_percent: 50,
          },
          process: {
            pid: 1001,
            cpu_percent: 2,
            memory_rss_bytes: 20 * 1024 * 1024,
            memory_vms_bytes: 40 * 1024 * 1024,
            memory_percent: 0.2,
            num_threads: 4,
            uptime_seconds: 10,
            open_handles_or_fds: 50,
          },
        },
        async_metrics: null,
        thread_metrics: null,
        flamegraph: null,
        unavailable_reasons: {},
        active_incidents: [sampleIncidents[0]],
      });
    });

    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent(/active hung-process\/health incident/i);
    });
    fireEvent.click(screen.getByRole("button", { name: "Inspect Incidents" }));
    await waitFor(() => {
      expect(screen.getByText(/Hung Process Watchdog/i)).toBeInTheDocument();
    });
  });

  it("pre-fills PID and target name from Quick-Pick Python Process dropdown", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify([]), { status: 200 })),
    );

    render(
      <IncidentMonitoringPanel
        processes={[
          {
            pid: 7777,
            ppid: 1,
            name: "python.exe",
            status: "running",
            is_current_process: false,
            accessible: true,
            username: "dev",
            cpu_percent: 1.5,
            memory_rss_bytes: 32 * 1024 * 1024,
            num_threads: 4,
            create_time_epoch: 1700000000,
            cmdline_preview: "uvicorn demo_app:app",
            access_error: null,
          },
        ]}
      />,
    );

    const select = await screen.findByLabelText("Quick-Pick Python Process");
    fireEvent.change(select, { target: { value: "7777" } });

    expect(screen.getByPlaceholderText("PID (optional)")).toHaveValue("7777");
    expect(screen.getByPlaceholderText("Target name...")).toHaveValue("python-7777");
  });
});
