import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AsyncAlertsPanel } from "../components/AsyncAlertsPanel";
import { FlamegraphPanel } from "../components/FlamegraphPanel";
import { ThreadDiagnosticsPanel } from "../components/ThreadDiagnosticsPanel";
import { DashboardPage } from "../pages/DashboardPage";
import type {
  AsyncMetricsSnapshot,
  CapabilitiesResponse,
  FlameNode,
  ProcessSummary,
  ThreadMetricsSnapshot,
  WsTelemetryMessage,
} from "../types/telemetry";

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
    this.onclose?.(new CloseEvent("close"));
  }

  triggerOpen() {
    this.readyState = MockWebSocket.OPEN;
    this.onopen?.(new Event("open"));
  }

  triggerMessage(payload: unknown) {
    this.onmessage?.(new MessageEvent("message", { data: JSON.stringify(payload) }));
  }

  triggerUnexpectedClose() {
    this.readyState = MockWebSocket.CLOSED;
    this.onclose?.(new CloseEvent("close", { wasClean: false }));
  }
}

const sampleCapabilities: CapabilitiesResponse = {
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
  limitations: ["Python 3.15 Tachyon API unavailable on 3.14.2."],
};

const sampleProcesses: ProcessSummary[] = [
  {
    pid: 1001,
    name: "python.exe",
    status: "running",
    is_current_process: true,
    accessible: true,
    username: "dev",
    cpu_percent: 4.2,
    memory_rss_bytes: 52 * 1024 * 1024,
    num_threads: 5,
    create_time_epoch: 1700000000,
    cmdline_preview: "uvicorn app.main:app",
    access_error: null,
  },
  {
    pid: 2002,
    name: "python.exe",
    status: "sleeping",
    is_current_process: false,
    accessible: true,
    username: "dev",
    cpu_percent: 1.1,
    memory_rss_bytes: 28 * 1024 * 1024,
    num_threads: 2,
    create_time_epoch: 1700000010,
    cmdline_preview: "worker.py",
    access_error: null,
  },
];

const sampleFlamegraph: FlameNode = {
  name: "Python Runtime (Live Thread Stacks)",
  value: 2,
  filename: null,
  lineno: null,
  code_line: null,
  self_value: 0,
  children: [
    {
      name: "MainThread (tid:1)",
      value: 2,
      filename: null,
      lineno: null,
      code_line: null,
      self_value: 0,
      children: [
        {
          name: "serve (main.py:42)",
          value: 2,
          filename: "/app/main.py",
          lineno: 42,
          code_line: "await server.serve()",
          self_value: 2,
          children: [],
        },
      ],
    },
  ],
};

const sampleThreads: ThreadMetricsSnapshot = {
  captured_at: "2026-12-10T10:00:00Z",
  active_thread_count: 1,
  total_threads_seen: 2,
  terminated_threads_seen: 1,
  collection_overhead_ms: 0.45,
  threads: [
    {
      ident: 1,
      native_id: 10,
      name: "MainThread",
      daemon: false,
      is_alive: true,
      first_seen_at: "2026-12-10T09:59:00Z",
      last_seen_at: "2026-12-10T10:00:00Z",
      observed_lifetime_seconds: 60,
    },
  ],
  thread_dumps: [
    {
      ident: 1,
      native_id: 10,
      name: "MainThread",
      daemon: false,
      is_alive: true,
      frames: [
        {
          filename: "/app/main.py",
          lineno: 42,
          function: "serve",
          code_line: "await server.serve()",
        },
      ],
    },
  ],
};

const sampleAsync: AsyncMetricsSnapshot = {
  captured_at: "2026-12-10T10:00:00Z",
  loop_running: true,
  probe_interval_ms: 100,
  current_lag_ms: 62.5,
  max_lag_ms: 142.5,
  avg_lag_ms: 15.2,
  lag_threshold_ms: 50,
  active_task_count: 2,
  total_tasks_tracked: 5,
  completed_tasks_count: 3,
  failed_tasks_count: 1,
  blocker_events_count: 1,
  profiler_overhead_ms: 0.2,
  tasks: [
    {
      task_id: "t1",
      name: "tp-sim-exception-task",
      coro_name: "_failing_worker",
      state: "done",
      first_seen_at: "2026-12-10T09:59:58Z",
      last_seen_at: "2026-12-10T09:59:59Z",
      observed_duration_ms: 12.4,
      done: true,
      cancelled: false,
      exception_type: "RuntimeError",
      exception_message: "Simulated async exception",
      current_frame: null,
    },
  ],
  recent_blockers: [
    {
      detected_at: "2026-12-10T09:59:59Z",
      lag_ms: 142.5,
      threshold_ms: 50,
      active_task_count: 2,
      suspected_tasks: ["tp-sim-blocking-1"],
    },
  ],
};

const sampleTelemetry: WsTelemetryMessage = {
  type: "telemetry",
  timestamp: "2026-12-10T10:00:00Z",
  target_pid: 1001,
  is_current_process: true,
  profiler_status: {
    async_profiler_running: true,
    database_connected: true,
    database_wal_enabled: true,
    uptime_seconds: 125.4,
    active_ws_clients: 1,
    stream_interval_ms: 2000,
  },
  process_metadata: {
    pid: 1001,
    ppid: 100,
    name: "python.exe",
    exe: "python.exe",
    cmdline: ["uvicorn", "app.main:app"],
    cwd: "/app",
    status: "running",
    username: "dev",
    create_time_epoch: 1700000000,
    uptime_seconds: 125.4,
    num_threads: 5,
    cpu_percent: 6.5,
    memory_rss_bytes: 52 * 1024 * 1024,
    memory_vms_bytes: 120 * 1024 * 1024,
    memory_percent: 0.4,
    is_python_process: true,
    is_current_process: true,
    stack_sampling_supported: true,
    stack_sampling_mechanism: "self_current_frames",
    stack_sampling_reason: "In-process sampling.",
  },
  resources: {
    captured_at: "2026-12-10T10:00:00Z",
    collection_overhead_ms: 0.7,
    system: {
      cpu_percent: 18.2,
      cpu_count_logical: 8,
      cpu_count_physical: 4,
      memory_total_bytes: 16 * 1024 ** 3,
      memory_available_bytes: 8 * 1024 ** 3,
      memory_used_bytes: 8 * 1024 ** 3,
      memory_percent: 50.0,
    },
    process: {
      pid: 1001,
      cpu_percent: 6.5,
      memory_rss_bytes: 52 * 1024 * 1024,
      memory_vms_bytes: 120 * 1024 * 1024,
      memory_percent: 0.4,
      num_threads: 5,
      uptime_seconds: 125.4,
      open_handles_or_fds: 90,
    },
  },
  async_metrics: sampleAsync,
  thread_metrics: sampleThreads,
  flamegraph: sampleFlamegraph,
  unavailable_reasons: {},
};

describe("TachyonPulse Dashboard & Components", () => {
  beforeEach(() => {
    MockWebSocket.instances = [];
    vi.stubGlobal("WebSocket", MockWebSocket);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/v1/capabilities")) {
          return new Response(JSON.stringify(sampleCapabilities), { status: 200 });
        }
        if (url.includes("/api/v1/processes")) {
          return new Response(JSON.stringify(sampleProcesses), { status: 200 });
        }
        return new Response(JSON.stringify({}), { status: 404 });
      }),
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("streams live WebSocket telemetry, filters processes, and handles reconnects", async () => {
    render(<DashboardPage />);

    expect(screen.getByTestId("ws-status-badge")).toHaveTextContent("Connecting...");
    expect(MockWebSocket.instances).toHaveLength(1);

    const ws = MockWebSocket.instances[0];
    await act(async () => {
      ws.triggerOpen();
      ws.triggerMessage(sampleTelemetry);
    });

    await waitFor(() => {
      expect(screen.getByTestId("ws-status-badge")).toHaveTextContent("Live Stream Connected");
    });
    expect(screen.getByText("6.5%")).toBeInTheDocument();
    expect(screen.getByText("62.50 ms")).toBeInTheDocument();
    expect(screen.getByTestId("last-updated-time")).not.toHaveTextContent("—");

    // Process filtering & PID switch over WebSocket.
    await waitFor(() => {
      expect(screen.getByText("PID 2002")).toBeInTheDocument();
    });
    fireEvent.change(screen.getByPlaceholderText("Search PID, name, cmdline..."), {
      target: { value: "2002" },
    });
    expect(screen.queryByText("PID 1001")).not.toBeInTheDocument();
    fireEvent.click(screen.getByText("PID 2002"));
    expect(ws.sent.some((raw) => raw.includes('"set_pid"') && raw.includes("2002"))).toBe(true);

    // Unexpected disconnect transitions to Reconnecting; Reconnect Now opens fresh WebSocket.
    await act(async () => {
      ws.triggerUnexpectedClose();
    });
    expect(screen.getByTestId("ws-status-badge")).toHaveTextContent("Reconnecting (#1)");

    fireEvent.click(screen.getByTitle("Force WebSocket reconnect"));
    expect(MockWebSocket.instances).toHaveLength(2);
  });

  it("renders interactive D3 flamegraph and zooms on frame click", () => {
    render(
      <FlamegraphPanel liveFlamegraph={sampleFlamegraph} isCurrentProcess={true} />,
    );

    const svg = screen.getByTestId("d3-flamegraph-svg");
    const rects = svg.querySelectorAll("rect");
    expect(rects.length).toBeGreaterThanOrEqual(3);

    fireEvent.click(rects[2]);
    expect(screen.getByText("Reset Zoom")).toBeInTheDocument();
    expect(screen.getByText(/Zoomed into:/)).toBeInTheDocument();

    fireEvent.click(screen.getByText("Reset Zoom"));
    expect(screen.queryByText("Reset Zoom")).not.toBeInTheDocument();
  });

  it("shows honest unavailable state when inspecting external PID in FlamegraphPanel", () => {
    render(
      <FlamegraphPanel
        liveFlamegraph={null}
        isCurrentProcess={false}
        unavailableReason="External stack attachment requires profiling.sampling or py-spy."
      />,
    );
    expect(screen.getByText("Flamegraph Unavailable for External PID")).toBeInTheDocument();
    expect(
      screen.getByText(/External stack attachment requires profiling.sampling or py-spy/),
    ).toBeInTheDocument();
  });

  it("renders expandable thread stack traces and async blocker alerts", () => {
    render(
      <>
        <ThreadDiagnosticsPanel threadMetrics={sampleThreads} isCurrentProcess={true} />
        <AsyncAlertsPanel asyncMetrics={sampleAsync} isCurrentProcess={true} />
      </>,
    );

    fireEvent.click(screen.getByText("MainThread"));
    expect(screen.getByText("serve()")).toBeInTheDocument();
    expect(screen.getByText("await server.serve()")).toBeInTheDocument();

    expect(screen.getByText("+142.5 ms lag")).toBeInTheDocument();
    expect(screen.getByText(/Simulated async exception/)).toBeInTheDocument();
  });
});
