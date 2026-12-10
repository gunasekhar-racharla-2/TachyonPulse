import { AlertCircle, AlertOctagon, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { AsyncAlertsPanel } from "../components/AsyncAlertsPanel";
import { CapabilitiesNotice } from "../components/CapabilitiesNotice";
import { FlamegraphPanel } from "../components/FlamegraphPanel";
import { IncidentMonitoringPanel } from "../components/IncidentMonitoringPanel";
import { MetricCards } from "../components/MetricCards";
import { ProcessSelectorPanel } from "../components/ProcessSelectorPanel";
import { ResourceCharts } from "../components/ResourceCharts";
import { StatusHeader } from "../components/StatusHeader";
import { ThreadDiagnosticsPanel } from "../components/ThreadDiagnosticsPanel";
import { useLiveTelemetry } from "../hooks/useLiveTelemetry";
import { ApiError, fetchCapabilities, fetchProcesses } from "../services/apiClient";
import type { CapabilitiesResponse, ProcessSummary } from "../types/telemetry";

type ActiveTab = "overview" | "flamegraph" | "threads" | "async" | "incidents";

export function DashboardPage() {
  const live = useLiveTelemetry(null);
  const [activeTab, setActiveTab] = useState<ActiveTab>("overview");
  const [capabilities, setCapabilities] = useState<CapabilitiesResponse | null>(null);
  const [processes, setProcesses] = useState<ProcessSummary[]>([]);
  const [processesLoading, setProcessesLoading] = useState(true);
  const [processesError, setProcessesError] = useState<string | null>(null);

  const loadDiscovery = useCallback(async () => {
    setProcessesLoading(true);
    setProcessesError(null);
    try {
      const [caps, procs] = await Promise.all([
        fetchCapabilities(),
        fetchProcesses(100),
      ]);
      setCapabilities(caps);
      setProcesses(procs);
    } catch (err) {
      setProcessesError(
        err instanceof ApiError
          ? err.message
          : "Unable to reach TachyonPulse backend API.",
      );
    } finally {
      setProcessesLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDiscovery();
  }, [loadDiscovery]);

  const currentServerPid = capabilities?.pid ?? live.telemetry?.target_pid ?? null;
  const isCurrentProcess = live.telemetry?.is_current_process ?? true;
  const unavailable = live.telemetry?.unavailable_reasons ?? {};
  const liveIncidents = live.telemetry?.active_incidents ?? [];
  const openIncidents = liveIncidents.filter(
    (inc) => inc.status === "detected" || inc.status === "investigating",
  );

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <StatusHeader
        status={live.status}
        lastUpdatedAt={live.lastUpdatedAt}
        reconnectAttempt={live.reconnectAttempt}
        isPaused={live.isPaused}
        intervalMs={live.intervalMs}
        targetPid={live.telemetry?.target_pid ?? live.selectedPid}
        profilerStatus={live.telemetry?.profiler_status ?? null}
        capabilities={capabilities}
        onIntervalChange={live.setIntervalMs}
        onPause={live.pause}
        onResume={live.resume}
        onReconnect={live.reconnectNow}
      />

      <main className="mx-auto max-w-[1600px] space-y-4 px-4 py-5 sm:px-6">
        {live.errorMessage && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-950/30 px-4 py-3 text-xs text-rose-200"
          >
            <div className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
              <span>{live.errorMessage}</span>
            </div>
            <button
              type="button"
              onClick={live.reconnectNow}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/20 px-3 py-1 font-medium text-rose-100 hover:bg-rose-500/30"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Reconnect Now
            </button>
          </div>
        )}

        {openIncidents.length > 0 && (
          <div
            role="status"
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/40 bg-amber-950/30 px-4 py-2.5 text-xs text-amber-200"
          >
            <div className="flex items-center gap-2">
              <AlertOctagon className="h-4 w-4 shrink-0 text-amber-400" />
              <span>
                <strong>{openIncidents.length}</strong> active hung-process/health incident
                {openIncidents.length > 1 ? "s" : ""}: {openIncidents[0].target_name} (
                {openIncidents[0].failure_kind})
              </span>
            </div>
            <button
              type="button"
              onClick={() => setActiveTab("incidents")}
              className="rounded-lg border border-amber-500/40 bg-amber-500/20 px-3 py-1 font-medium text-amber-100 hover:bg-amber-500/30"
            >
              Inspect Incidents
            </button>
          </div>
        )}

        <MetricCards telemetry={live.telemetry} />

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="min-w-0 space-y-4 lg:col-span-4 xl:col-span-3">
            <ProcessSelectorPanel
              processes={processes}
              loading={processesLoading}
              error={processesError}
              selectedPid={live.selectedPid}
              currentServerPid={currentServerPid}
              onSelectPid={(pid) => live.selectPid(pid)}
              onRefresh={() => void loadDiscovery()}
            />
            <CapabilitiesNotice capabilities={capabilities} />
          </div>

          <div className="min-w-0 space-y-4 lg:col-span-8 xl:col-span-9">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800/90 bg-slate-900/75 px-3 py-2">
              <div className="flex flex-wrap gap-1.5 text-xs">
                {(
                  [
                    ["overview", "Overview & Charts"],
                    ["flamegraph", "D3 Flamegraph"],
                    ["threads", "Threads & Stacks"],
                    ["async", "Async & Blockers"],
                    [
                      "incidents",
                      openIncidents.length > 0
                        ? `Incidents (${openIncidents.length})`
                        : "Incidents",
                    ],
                  ] as const
                ).map(([tabKey, label]) => (
                  <button
                    key={tabKey}
                    type="button"
                    onClick={() => setActiveTab(tabKey)}
                    className={`rounded-lg px-3 py-1.5 font-medium transition ${
                      activeTab === tabKey
                        ? "bg-cyan-500/20 text-cyan-300"
                        : "text-slate-400 hover:bg-slate-800 hover:text-slate-200"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>

              {live.telemetry?.process_metadata && (
                <div className="truncate font-mono text-[11px] text-slate-400">
                  {live.telemetry.process_metadata.name} ·{" "}
                  {live.telemetry.process_metadata.stack_sampling_mechanism ??
                    "resource-only"}
                </div>
              )}
            </div>

            {activeTab === "overview" && (
              <div className="space-y-4">
                <ResourceCharts
                  history={live.history}
                  lagThresholdMs={live.telemetry?.async_metrics?.lag_threshold_ms ?? null}
                  isCurrentProcess={isCurrentProcess}
                />
                <FlamegraphPanel
                  liveFlamegraph={live.telemetry?.flamegraph ?? null}
                  isCurrentProcess={isCurrentProcess}
                  unavailableReason={unavailable.flamegraph}
                />
                <AsyncAlertsPanel
                  asyncMetrics={live.telemetry?.async_metrics ?? null}
                  isCurrentProcess={isCurrentProcess}
                  unavailableReason={unavailable.async_metrics}
                />
                <ThreadDiagnosticsPanel
                  threadMetrics={live.telemetry?.thread_metrics ?? null}
                  isCurrentProcess={isCurrentProcess}
                  unavailableReason={unavailable.thread_metrics}
                />
              </div>
            )}

            {activeTab === "flamegraph" && (
              <FlamegraphPanel
                liveFlamegraph={live.telemetry?.flamegraph ?? null}
                isCurrentProcess={isCurrentProcess}
                unavailableReason={unavailable.flamegraph}
              />
            )}

            {activeTab === "threads" && (
              <ThreadDiagnosticsPanel
                threadMetrics={live.telemetry?.thread_metrics ?? null}
                isCurrentProcess={isCurrentProcess}
                unavailableReason={unavailable.thread_metrics}
              />
            )}

            {activeTab === "async" && (
              <AsyncAlertsPanel
                asyncMetrics={live.telemetry?.async_metrics ?? null}
                isCurrentProcess={isCurrentProcess}
                unavailableReason={unavailable.async_metrics}
              />
            )}

            {activeTab === "incidents" && (
              <IncidentMonitoringPanel
                liveIncidents={liveIncidents}
                defaultPid={currentServerPid}
              />
            )}
          </div>
        </div>
      </main>
    </div>
  );
}
