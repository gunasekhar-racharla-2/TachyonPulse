import { AlertTriangle, Play, ShieldAlert, Zap } from "lucide-react";
import { useState } from "react";
import { useAuth } from "../auth/AuthContext";
import {
  ApiError,
  simulateAsyncWorkload,
  updateAsyncProfilerConfig,
} from "../services/apiClient";
import type { AsyncMetricsSnapshot } from "../types/telemetry";
import { formatMs, formatTimeShort } from "../utils/formatters";

interface AsyncAlertsPanelProps {
  asyncMetrics: AsyncMetricsSnapshot | null;
  isCurrentProcess: boolean;
  unavailableReason?: string;
}

export function AsyncAlertsPanel({
  asyncMetrics,
  isCurrentProcess,
  unavailableReason,
}: AsyncAlertsPanelProps) {
  const { canMutate, canSimulateWorkload, isViewer } = useAuth();
  const [taskFilter, setTaskFilter] = useState<"all" | "pending" | "done" | "failed">("all");
  const [thresholdInput, setThresholdInput] = useState<string>("");
  const [simRunning, setSimRunning] = useState(false);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  if (!isCurrentProcess) {
    return (
      <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
        <div className="flex items-start gap-3 rounded-lg border border-amber-500/30 bg-amber-950/20 p-4 text-xs text-amber-200">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <div>
            <p className="font-semibold">Async Event-Loop Monitoring Unavailable</p>
            <p className="mt-1 text-amber-200/80">
              {unavailableReason ||
                "Event-loop task and lag inspection is only available for the local FastAPI process."}
            </p>
          </div>
        </div>
      </section>
    );
  }

  if (!asyncMetrics) {
    return (
      <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-6 text-center text-xs text-slate-400">
        Waiting for live asyncio task and blocker telemetry...
      </section>
    );
  }

  const handleUpdateThreshold = async () => {
    const parsed = Number(thresholdInput);
    if (!Number.isFinite(parsed) || parsed < 1) {
      setActionError("Lag threshold must be at least 1 ms.");
      return;
    }
    setActionError(null);
    setActionMessage(null);
    try {
      await updateAsyncProfilerConfig({ lag_threshold_ms: parsed });
      setActionMessage(`Updated blocker threshold to ${parsed} ms.`);
      setThresholdInput("");
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Failed to update threshold.");
    }
  };

  const handleSimulateBlocker = async () => {
    setSimRunning(true);
    setActionError(null);
    setActionMessage(null);
    try {
      const res = await simulateAsyncWorkload({
        non_blocking_tasks: 2,
        non_blocking_duration_ms: 80,
        blocking_tasks: 1,
        blocking_duration_ms: 280,
        raise_sample_exception: true,
      });
      setActionMessage(
        `Simulated ${res.blocking_tasks_run} blocking + ${res.non_blocking_tasks_run} async tasks · max lag ${res.observed_max_lag_ms.toFixed(1)} ms (${res.blocker_events_detected} new blocker alerts).`,
      );
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Workload simulation failed.");
    } finally {
      setSimRunning(false);
    }
  };

  const filteredTasks = asyncMetrics.tasks.filter((task) => {
    if (taskFilter === "pending") return task.state === "pending";
    if (taskFilter === "done") return task.done && !task.exception_type;
    if (taskFilter === "failed") return Boolean(task.exception_type);
    return true;
  });

  return (
    <div className="space-y-4">
      {/* Blocker Alerts & Controls */}
      <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
        <div className="mb-3 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <div className="flex items-center gap-2">
              <AlertTriangle
                className={`h-4 w-4 ${
                  asyncMetrics.recent_blockers.length > 0 ? "text-rose-400" : "text-amber-400"
                }`}
              />
              <h2 className="text-sm font-semibold text-slate-100">
                Event-Loop Blocking Alerts
              </h2>
              <span className="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                {asyncMetrics.blocker_events_count} total
              </span>
            </div>
            <p className="mt-0.5 text-xs text-slate-400">
              Threshold:{" "}
              <span className="font-mono text-slate-200">
                {asyncMetrics.lag_threshold_ms.toFixed(1)} ms
              </span>{" "}
              · Avg lag: <span className="font-mono text-slate-200">{formatMs(asyncMetrics.avg_lag_ms)}</span> ·
              Max lag: <span className="font-mono text-slate-200">{formatMs(asyncMetrics.max_lag_ms)}</span>
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-950 px-2 py-1 text-xs">
              <input
                type="number"
                min={1}
                max={10000}
                value={thresholdInput}
                onChange={(e) => setThresholdInput(e.target.value)}
                placeholder={`${asyncMetrics.lag_threshold_ms} ms`}
                aria-label="Lag threshold ms"
                className="w-20 bg-transparent font-mono text-slate-200 placeholder:text-slate-500 focus:outline-none"
              />
              <button
                type="button"
                onClick={handleUpdateThreshold}
                disabled={!canMutate}
                title={
                  !canMutate
                    ? "Viewer role is read-only and cannot modify profiler thresholds."
                    : "Update event-loop blocker threshold"
                }
                className="rounded bg-slate-800 px-2 py-0.5 text-slate-200 hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
              >
                Set Threshold
              </button>
            </div>

            <div className="flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-950/20 px-2.5 py-1">
              <span
                className="rounded bg-amber-500/20 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-200"
                title="Injects a controlled synthetic blocker & sample error into the local FastAPI event loop for verification."
              >
                SANDBOX TEST TOOL
              </span>
              <button
                type="button"
                onClick={handleSimulateBlocker}
                disabled={simRunning || !canSimulateWorkload}
                title={
                  !canSimulateWorkload
                    ? "Administrator role (with backend workload simulator enabled) required."
                    : "Inject controlled synthetic async blocker"
                }
                className="inline-flex items-center gap-1.5 rounded-md border border-amber-500/35 bg-amber-500/20 px-2.5 py-1 text-xs font-medium text-amber-200 transition hover:bg-amber-500/30 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Play className="h-3.5 w-3.5" />
                {simRunning ? "Simulating..." : "Simulate Loop Blocker"}
              </button>
            </div>
          </div>
        </div>

        {isViewer && (
          <div className="mb-3 rounded-lg border border-slate-700/80 bg-slate-950/70 px-3 py-2 text-[11px] text-slate-300">
            Read-only viewer role: lag threshold changes and synthetic blocker simulation are disabled.
          </div>
        )}

        {actionMessage && (
          <div className="mb-3 rounded-lg border border-cyan-500/30 bg-cyan-950/30 px-3 py-2 text-xs text-cyan-200">
            {actionMessage}
          </div>
        )}
        {actionError && (
          <div className="mb-3 rounded-lg border border-rose-500/30 bg-rose-950/30 px-3 py-2 text-xs text-rose-300">
            {actionError}
          </div>
        )}

        {asyncMetrics.recent_blockers.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-800 p-4 text-center text-xs text-slate-500">
            No event-loop blocking events recorded above {asyncMetrics.lag_threshold_ms.toFixed(1)}{" "}
            ms.
          </div>
        ) : (
          <div className="max-h-52 space-y-2 overflow-y-auto pr-1">
            {[...asyncMetrics.recent_blockers].reverse().map((ev, idx) => (
              <div
                key={`${ev.detected_at}-${idx}`}
                className="flex flex-col gap-1 rounded-lg border border-rose-500/30 bg-rose-950/20 px-3 py-2 text-xs sm:flex-row sm:items-center sm:justify-between"
              >
                <div>
                  <span className="font-mono font-semibold text-rose-300">
                    +{ev.lag_ms.toFixed(1)} ms lag
                  </span>
                  <span className="ml-2 text-slate-400">
                    (threshold {ev.threshold_ms.toFixed(1)} ms · {ev.active_task_count} pending tasks)
                  </span>
                  {ev.suspected_tasks.length > 0 && (
                    <p className="mt-0.5 font-mono text-[11px] text-rose-200/80">
                      Suspected: {ev.suspected_tasks.slice(0, 5).join(", ")}
                    </p>
                  )}
                </div>
                <span className="shrink-0 font-mono text-[11px] text-slate-400">
                  {formatTimeShort(ev.detected_at)}
                </span>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Asyncio Tasks Table */}
      <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Zap className="h-4 w-4 text-sky-400" />
            <h3 className="text-sm font-semibold text-slate-100">Asyncio Tasks</h3>
            <span className="font-mono text-xs text-slate-400">
              {asyncMetrics.active_task_count} pending / {asyncMetrics.total_tasks_tracked} tracked /{" "}
              {asyncMetrics.failed_tasks_count} failed
            </span>
          </div>

          <div className="flex gap-1 text-[11px]">
            {(["all", "pending", "done", "failed"] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setTaskFilter(tab)}
                className={`rounded-md px-2.5 py-1 font-medium capitalize transition ${
                  taskFilter === tab
                    ? "bg-cyan-500/20 text-cyan-300"
                    : "bg-slate-950/60 text-slate-400 hover:text-slate-200"
                }`}
              >
                {tab}
              </button>
            ))}
          </div>
        </div>

        <div className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-950/60">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 text-slate-400">
              <tr>
                <th className="px-3 py-2">Task Name</th>
                <th className="px-3 py-2">Coroutine</th>
                <th className="px-3 py-2">State</th>
                <th className="px-3 py-2 text-right">Duration</th>
                <th className="px-3 py-2">Exception / Frame</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60 font-mono">
              {filteredTasks.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-3 py-6 text-center font-sans text-slate-500">
                    No asyncio tasks match the selected state.
                  </td>
                </tr>
              ) : (
                filteredTasks.slice(0, 40).map((task) => (
                  <tr key={task.task_id} className="hover:bg-slate-900/60">
                    <td className="px-3 py-1.5 text-slate-200">{task.name}</td>
                    <td className="px-3 py-1.5 text-slate-400">{task.coro_name}</td>
                    <td className="px-3 py-1.5">
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] ${
                          task.exception_type
                            ? "bg-rose-500/20 text-rose-300"
                            : task.state === "pending"
                              ? "bg-cyan-500/20 text-cyan-300"
                              : "bg-slate-800 text-slate-300"
                        }`}
                      >
                        {task.exception_type ? "failed" : task.state}
                      </span>
                    </td>
                    <td className="px-3 py-1.5 text-right text-slate-300">
                      {task.observed_duration_ms.toFixed(1)} ms
                    </td>
                    <td className="max-w-xs truncate px-3 py-1.5 text-slate-400">
                      {task.exception_type ? (
                        <span className="text-rose-300">
                          {task.exception_type}: {task.exception_message}
                        </span>
                      ) : task.current_frame ? (
                        `${task.current_frame.function}:${task.current_frame.lineno}`
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
