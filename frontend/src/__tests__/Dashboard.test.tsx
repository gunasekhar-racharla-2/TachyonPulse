import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AsyncAlertsPanel } from "../components/AsyncAlertsPanel";
import { CapabilitiesNotice } from "../components/CapabilitiesNotice";
import { FlamegraphPanel } from "../components/FlamegraphPanel";
import { MetricCards } from "../components/MetricCards";
import { OnboardingBanner } from "../components/OnboardingBanner";
import { ProcessSelectorPanel } from "../components/ProcessSelectorPanel";
import { ThreadDiagnosticsPanel } from "../components/ThreadDiagnosticsPanel";
import { App } from "../App";
import { DashboardPage } from "../pages/DashboardPage";
import type { TokenResponse } from "../types/auth";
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

  it("distinguishes Windows venv launcher stubs from child worker PIDs and indicates CPU warmup", () => {
    const hierarchy: ProcessSummary[] = [
      {
        pid: 5000,
        ppid: 1,
        name: "python.exe",
        status: "running",
        is_current_process: false,
        accessible: true,
        username: "dev",
        cpu_percent: 0,
        memory_rss_bytes: 3 * 1024 * 1024,
        num_threads: 1,
        create_time_epoch: 1700000000,
        cmdline_preview: ".venv\\Scripts\\python.exe -m uvicorn app:app",
        access_error: null,
      },
      {
        pid: 5001,
        ppid: 5000,
        name: "python.exe",
        status: "running",
        is_current_process: false,
        accessible: true,
        username: "dev",
        cpu_percent: 4.5,
        memory_rss_bytes: 64 * 1024 * 1024,
        num_threads: 5,
        create_time_epoch: 1700000001,
        cmdline_preview: ".venv\\Scripts\\python.exe -m uvicorn app:app",
        access_error: null,
      },
    ];

    render(
      <>
        <ProcessSelectorPanel
          processes={hierarchy}
          loading={false}
          error={null}
          selectedPid={5001}
          currentServerPid={1001}
          onSelectPid={vi.fn()}
          onRefresh={vi.fn()}
        />
        <MetricCards
          telemetry={{
            ...sampleTelemetry,
            target_pid: 5001,
            is_current_process: false,
            resources: {
              ...sampleTelemetry.resources,
              process: {
                ...sampleTelemetry.resources.process,
                pid: 5001,
                cpu_percent: 0,
                cpu_warmup: true,
              },
            },
          }}
        />
      </>,
    );

    expect(screen.getByText("LAUNCHER")).toBeInTheDocument();
    expect(screen.getByText("WORKER")).toBeInTheDocument();
    expect(screen.getByText("Child of PID 5000")).toBeInTheDocument();
    expect(screen.getByText("Spawns PID 5001")).toBeInTheDocument();
    expect(screen.getByText("Warming up")).toBeInTheDocument();
  });

  it("renders OnboardingBanner, sandbox simulator badge, and supports dismiss/restore", () => {
    window.localStorage.clear();
    const onSelectTab = vi.fn();
    const onNavigateView = vi.fn();

    render(
      <>
        <OnboardingBanner onSelectTab={onSelectTab} onNavigateView={onNavigateView} />
        <AsyncAlertsPanel asyncMetrics={sampleAsync} isCurrentProcess={true} />
      </>,
    );

    expect(screen.getByText("Getting Started with TachyonPulse Profiling")).toBeInTheDocument();
    expect(screen.getByText("Mode A: In-Process Runtime Profiling")).toBeInTheDocument();
    expect(screen.getByText("Mode B: External Python PID Monitoring")).toBeInTheDocument();
    expect(screen.getByText("SANDBOX TEST TOOL")).toBeInTheDocument();

    fireEvent.click(screen.getByText(/4\. Compare Baseline vs\. Fix/i));
    expect(onNavigateView).toHaveBeenCalledWith("differential");

    fireEvent.click(screen.getByRole("button", { name: /Dismiss quickstart guide/i }));
    expect(screen.getByText("Show Quickstart Guide")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Show Quickstart Guide"));
    expect(screen.getByText("Getting Started with TachyonPulse Profiling")).toBeInTheDocument();
  });

  it("sorts active threads ahead of idle waits, supports Copy Stack, and discloses cProfile overhead", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });

    const mixedThreads: ThreadMetricsSnapshot = {
      ...sampleThreads,
      active_thread_count: 2,
      threads: [
        {
          ident: 10,
          native_id: 100,
          name: "IdlePoolWorker",
          daemon: true,
          is_alive: true,
          first_seen_at: "2026-12-10T09:59:00Z",
          last_seen_at: "2026-12-10T10:00:00Z",
          observed_lifetime_seconds: 50,
        },
        {
          ident: 20,
          native_id: 200,
          name: "ActiveAppWorker",
          daemon: false,
          is_alive: true,
          first_seen_at: "2026-12-10T09:59:10Z",
          last_seen_at: "2026-12-10T10:00:00Z",
          observed_lifetime_seconds: 40,
        },
      ],
      thread_dumps: [
        {
          ident: 10,
          native_id: 100,
          name: "IdlePoolWorker",
          daemon: true,
          is_alive: true,
          frames: [
            {
              filename: "/usr/lib/python3.14/threading.py",
              lineno: 359,
              function: "wait",
              code_line: "waiter.acquire()",
            },
          ],
        },
        {
          ident: 20,
          native_id: 200,
          name: "ActiveAppWorker",
          daemon: false,
          is_alive: true,
          frames: [
            {
              filename: "/app/orders.py",
              lineno: 91,
              function: "compute_invoice",
              code_line: "return sum(items)",
            },
          ],
        },
      ],
    };

    render(
      <>
        <ThreadDiagnosticsPanel threadMetrics={mixedThreads} isCurrentProcess={true} />
        <FlamegraphPanel liveFlamegraph={sampleFlamegraph} isCurrentProcess={true} />
      </>,
    );

    expect(screen.getByText("active stack")).toBeInTheDocument();
    expect(screen.getByText("idle wait")).toBeInTheDocument();
    expect(
      screen.getByText(/On-demand cProfile adds tracing overhead while active/i),
    ).toBeInTheDocument();

    const activeRow = screen.getByText("ActiveAppWorker");
    const idleRow = screen.getByText("IdlePoolWorker");
    expect(activeRow.compareDocumentPosition(idleRow) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    fireEvent.click(activeRow);
    fireEvent.click(screen.getByRole("button", { name: /Copy Stack/i }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(expect.stringContaining("compute_invoice"));
      expect(screen.getByText("Copied Stack")).toBeInTheDocument();
    });
  });

  it("initializes and syncs dashboard view via ?view= query parameter", async () => {
    window.history.replaceState(null, "", "/?view=differential");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/v1/auth/ws-ticket")) {
          return new Response(
            JSON.stringify({
              ticket: "ws1_query_sync",
              expires_at: "2099-01-01T00:00:00Z",
              expires_in_seconds: 30,
            }),
            { status: 200 },
          );
        }
        return new Response(JSON.stringify([]), { status: 200 });
      }),
    );

    const token: TokenResponse = {
      access_token: "tp_test_dashboard_token",
      token_type: "bearer",
      expires_in: 3600,
      expires_at: "2099-01-01T00:00:00Z",
      user: {
        id: "usr-1",
        username: "alice",
        role: "operator",
        is_active: true,
        created_at: "2026-12-10T10:00:00Z",
        updated_at: "2026-12-10T10:00:00Z",
      },
    };

    render(<App initialTokenResponse={token} />);
    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: /Differential Profiling/i }),
      ).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Live Monitoring/i }));
    expect(window.location.search).toContain("view=live");
    window.history.replaceState(null, "", "/");
  });

  it("renders privilege level, py-spy version, and pending Python 3.15 adapter status in CapabilitiesNotice", () => {
    render(
      <CapabilitiesNotice
        capabilities={{
          python_version: "3.15.0",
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
          tachyon_sampling_available: true,
          tachyon_sampling_implemented: false,
          py_spy_available: true,
          py_spy_path: "C:/tools/py-spy.exe",
          py_spy_version: "py-spy 0.4.2",
          is_elevated: false,
          external_stack_mechanisms: ["self_current_frames", "py_spy"],
          limitations: ["Python 3.15 adapter pending."],
        }}
      />,
    );

    expect(screen.getByText("detected (adapter pending)")).toBeInTheDocument();
    expect(screen.getByText("py-spy 0.4.2")).toBeInTheDocument();
    expect(screen.getByText("standard user")).toBeInTheDocument();
  });

  it("hides Privilege row and degrades safely when optional capability fields are omitted or null", () => {
    const { rerender } = render(
      <CapabilitiesNotice
        capabilities={{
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
          py_spy_available: true,
          py_spy_path: null,
          external_stack_mechanisms: ["self_current_frames"],
          limitations: [],
        }}
      />,
    );

    expect(screen.queryByText("Privilege")).not.toBeInTheDocument();
    expect(screen.getByText("py-spy").parentElement).toHaveTextContent("available");
    expect(screen.getAllByText("available", { selector: "span.text-emerald-300" })).toHaveLength(2);

    rerender(
      <CapabilitiesNotice
        capabilities={{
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
          tachyon_sampling_available: true,
          tachyon_sampling_implemented: null,
          py_spy_available: true,
          py_spy_path: null,
          py_spy_version: null,
          is_elevated: null,
          external_stack_mechanisms: ["self_current_frames"],
          limitations: [],
        }}
      />,
    );

    expect(screen.queryByText("Privilege")).not.toBeInTheDocument();
    expect(screen.getByText("detected (adapter pending)")).toBeInTheDocument();
  });
});
