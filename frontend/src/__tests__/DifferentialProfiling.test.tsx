import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { DifferentialProfilingPage } from "../pages/DifferentialProfilingPage";
import type { TokenResponse } from "../types/auth";
import type {
  ComparisonResultResponse,
  ComparisonSummaryResponse,
  SessionResponse,
} from "../types/telemetry";

const sampleSessions: SessionResponse[] = [
  {
    id: "sess-comp-2",
    name: "release-v2",
    target_pid: 1001,
    status: "stopped",
    sample_interval_ms: 500,
    created_at: "2026-12-10T10:10:00Z",
    stopped_at: "2026-12-10T10:11:00Z",
    notes: null,
    metrics_count: 12,
    snapshots_count: 1,
  },
  {
    id: "sess-base-1",
    name: "baseline-v1",
    target_pid: 1001,
    status: "stopped",
    sample_interval_ms: 500,
    created_at: "2026-12-10T10:00:00Z",
    stopped_at: "2026-12-10T10:01:00Z",
    notes: null,
    metrics_count: 12,
    snapshots_count: 1,
  },
];

const sampleComparison: ComparisonResultResponse = {
  id: "cmp-abc123",
  name: "baseline-v1 vs release-v2",
  baseline_session_id: "sess-base-1",
  comparison_session_id: "sess-comp-2",
  created_at: "2026-12-10T10:15:00Z",
  compatibility_status: "compatible",
  overall_status: "regressed",
  regression_count: 1,
  improvement_count: 1,
  thresholds_used: {
    exec_time_pct_warning: 15,
    exec_time_pct_critical: 40,
    min_time_delta_ms: 1,
    call_count_pct_warning: 25,
    call_count_pct_critical: 75,
    cpu_pct_warning: 15,
    cpu_pct_critical: 35,
    memory_pct_warning: 15,
    memory_pct_critical: 35,
    lag_ms_warning: 15,
    lag_ms_critical: 40,
  },
  function_comparison_available: true,
  flamegraph_source: "cprofile",
  compatibility_warnings: [],
  baseline_summary: {
    session_id: "sess-base-1",
    session_name: "baseline-v1",
    status: "stopped",
    target_pid: 1001,
    resource_samples: 4,
    async_samples: 4,
    thread_samples: 4,
    cprofile_snapshots: 1,
    manual_snapshots: 0,
    avg_cpu_percent: 8.5,
    max_cpu_percent: 12.0,
    avg_memory_rss_bytes: 50 * 1024 * 1024,
    max_memory_rss_bytes: 52 * 1024 * 1024,
    avg_event_loop_lag_ms: 2.5,
    max_event_loop_lag_ms: 4.0,
    avg_active_threads: 4,
    total_cprofile_time_ms: 45,
    total_cprofile_calls: 200,
  },
  comparison_summary: {
    session_id: "sess-comp-2",
    session_name: "release-v2",
    status: "stopped",
    target_pid: 1001,
    resource_samples: 4,
    async_samples: 4,
    thread_samples: 4,
    cprofile_snapshots: 1,
    manual_snapshots: 0,
    avg_cpu_percent: 16.0,
    max_cpu_percent: 24.0,
    avg_memory_rss_bytes: 54 * 1024 * 1024,
    max_memory_rss_bytes: 58 * 1024 * 1024,
    avg_event_loop_lag_ms: 3.1,
    max_event_loop_lag_ms: 5.5,
    avg_active_threads: 4,
    total_cprofile_time_ms: 82,
    total_cprofile_calls: 310,
  },
  session_metric_deltas: [
    {
      metric_name: "Average Process CPU",
      unit: "%",
      baseline_value: 8.5,
      comparison_value: 16.0,
      absolute_change: 7.5,
      percent_change: 88.24,
      status: "regressed",
      severity: "critical",
    },
  ],
  function_comparisons: [
    {
      function_name: "decode_batch",
      filename: "/app/decoder.py",
      lineno: 44,
      baseline_calls: 100,
      comparison_calls: 200,
      calls_delta: 100,
      calls_pct_change: 100,
      baseline_self_time_ms: 15,
      comparison_self_time_ms: 45,
      self_time_delta_ms: 30,
      self_time_pct_change: 200,
      baseline_cumulative_time_ms: 20,
      comparison_cumulative_time_ms: 60,
      cumulative_time_delta_ms: 40,
      cumulative_time_pct_change: 200,
      status: "regressed",
      severity: "critical",
    },
    {
      function_name: "cache_lookup",
      filename: "/app/cache.py",
      lineno: 18,
      baseline_calls: 100,
      comparison_calls: 110,
      calls_delta: 10,
      calls_pct_change: 10,
      baseline_self_time_ms: 25,
      comparison_self_time_ms: 10,
      self_time_delta_ms: -15,
      self_time_pct_change: -60,
      baseline_cumulative_time_ms: 25,
      comparison_cumulative_time_ms: 10,
      cumulative_time_delta_ms: -15,
      cumulative_time_pct_change: -60,
      status: "improved",
      severity: "improvement",
    },
  ],
  findings: [
    {
      id: "f1",
      category: "execution_time",
      severity: "critical",
      title: "Execution Time Regression: decode_batch",
      description: "decode_batch cumulative time jumped +200%.",
      subject: "decode_batch (decoder.py:44)",
      baseline_value: 20,
      comparison_value: 60,
      absolute_change: 40,
      percent_change: 200,
      unit: "ms",
      supporting_measurements: {},
    },
  ],
  differential_flamegraph: {
    name: "cProfile Differential Root (ms)",
    value: 70,
    baseline_value: 45,
    comparison_value: 70,
    delta_value: 25,
    pct_change: 55.6,
    self_baseline_value: 0,
    self_comparison_value: 0,
    self_delta_value: 0,
    diff_status: "regressed",
    filename: null,
    lineno: null,
    code_line: null,
    children: [
      {
        name: "decoder.py",
        value: 60,
        baseline_value: 20,
        comparison_value: 60,
        delta_value: 40,
        pct_change: 200,
        self_baseline_value: 15,
        self_comparison_value: 45,
        self_delta_value: 30,
        diff_status: "regressed",
        filename: "/app/decoder.py",
        lineno: 44,
        code_line: "calls: 100 -> 200",
        children: [],
      },
    ],
  },
};

const sampleHistory: ComparisonSummaryResponse[] = [
  {
    id: sampleComparison.id,
    name: sampleComparison.name,
    baseline_session_id: sampleComparison.baseline_session_id,
    comparison_session_id: sampleComparison.comparison_session_id,
    created_at: sampleComparison.created_at,
    compatibility_status: sampleComparison.compatibility_status,
    overall_status: sampleComparison.overall_status,
    regression_count: sampleComparison.regression_count,
    improvement_count: sampleComparison.improvement_count,
  },
];

describe("Differential Profiling Page & App Navigation", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "WebSocket",
      class {
        close() {}
      },
    );
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.includes("/api/v1/auth/ws-ticket")) {
          return new Response(
            JSON.stringify({
              ticket: "ws1_diff_test",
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
        if (url.includes("/api/v1/sessions")) {
          return new Response(JSON.stringify(sampleSessions), { status: 200 });
        }
        if (url.includes("/api/v1/comparisons") && init?.method === "POST") {
          return new Response(JSON.stringify(sampleComparison), { status: 201 });
        }
        if (url.endsWith(`/api/v1/comparisons/${sampleComparison.id}`)) {
          return new Response(JSON.stringify(sampleComparison), { status: 200 });
        }
        if (url.includes("/api/v1/comparisons")) {
          return new Response(JSON.stringify(sampleHistory), { status: 200 });
        }
        return new Response(JSON.stringify([]), { status: 200 });
      }),
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("compares two sessions, renders regression findings, D3 diff flamegraph, and HTML export", async () => {
    render(<DifferentialProfilingPage />);

    await waitFor(() => {
      expect(screen.getByLabelText("Baseline Session")).toHaveValue("sess-base-1");
    });

    fireEvent.click(screen.getByRole("button", { name: "Compare" }));

    await waitFor(() => {
      expect(screen.getByText("REGRESSED")).toBeInTheDocument();
    });

    expect(screen.getByText("Execution Time Regression: decode_batch")).toBeInTheDocument();
    expect(screen.getByText("Average Process CPU")).toBeInTheDocument();
    expect(screen.getByText("decode_batch")).toBeInTheDocument();
    expect(screen.getByText("cache_lookup")).toBeInTheDocument();

    // Filter function table to improved only.
    fireEvent.click(screen.getByRole("button", { name: "improved" }));
    expect(screen.queryByText("decode_batch")).not.toBeInTheDocument();
    expect(screen.getByText("cache_lookup")).toBeInTheDocument();

    // Verify D3 differential flamegraph rendered and zooms on click.
    const diffSvg = screen.getByTestId("diff-flamegraph-svg");
    const rects = diffSvg.querySelectorAll("rect");
    expect(rects.length).toBeGreaterThanOrEqual(2);
    fireEvent.click(rects[1]);
    expect(screen.getByText("Reset Zoom")).toBeInTheDocument();

    // Verify authenticated HTML download button.
    const createObjectUrl = vi.fn(() => "blob:diff-html");
    const revokeObjectUrl = vi.fn();
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: createObjectUrl,
      revokeObjectURL: revokeObjectUrl,
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    const reportButtons = screen.getAllByRole("button", { name: /HTML Report/i });
    fireEvent.click(reportButtons[0]);
    await waitFor(() => {
      expect(createObjectUrl).toHaveBeenCalledTimes(1);
      expect(revokeObjectUrl).toHaveBeenCalledWith("blob:diff-html");
    });
    const fetchCalls = vi.mocked(fetch).mock.calls.map(([arg]) => String(arg));
    expect(
      fetchCalls.some((u) => u.includes(`/api/v1/comparisons/${sampleComparison.id}/report`)),
    ).toBe(true);
  });

  it("switches cleanly between Live Monitoring and Differential Profiling in App", async () => {
    const token: TokenResponse = {
      access_token: "tp_test_diff_token",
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
    expect(screen.getByText("Live Monitoring")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Differential Profiling/i }));
    await waitFor(() => {
      expect(
        screen.getByText("Differential Profiling & Regression Detection"),
      ).toBeInTheDocument();
    });
  });
});
