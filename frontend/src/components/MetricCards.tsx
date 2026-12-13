import { Cpu, Database, Gauge, HardDrive, Layers, Timer } from "lucide-react";
import type { WsTelemetryMessage } from "../types/telemetry";
import { formatBytes, formatDurationSeconds, formatMs } from "../utils/formatters";

interface MetricCardsProps {
  telemetry: WsTelemetryMessage | null;
}

export function MetricCards({ telemetry }: MetricCardsProps) {
  if (!telemetry) {
    return (
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-5">
        {Array.from({ length: 5 }).map((_, idx) => (
          <div
            key={idx}
            className="h-28 animate-pulse rounded-xl border border-slate-800 bg-slate-900/60 p-4"
          />
        ))}
      </div>
    );
  }

  const { resources, async_metrics, thread_metrics, profiler_status, is_current_process } =
    telemetry;
  const lagExceedsThreshold =
    async_metrics !== null &&
    async_metrics.current_lag_ms >= async_metrics.lag_threshold_ms;

  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-5">
      <div className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
        <div className="flex items-center justify-between text-xs text-slate-400">
          <span>Process / Host CPU</span>
          <Cpu className="h-4 w-4 text-cyan-400" />
        </div>
        <div className="mt-2 flex items-baseline gap-2">
          {resources.process.cpu_warmup ? (
            <span className="rounded bg-amber-500/15 px-2 py-0.5 font-mono text-sm font-medium text-amber-300">
              Warming up
            </span>
          ) : (
            <span className="font-mono text-2xl font-semibold text-slate-100">
              {resources.process.cpu_percent.toFixed(1)}%
            </span>
          )}
          <span className="font-mono text-xs text-slate-400">
            Host {resources.system.cpu_percent.toFixed(1)}%
          </span>
        </div>
        <p className="mt-1.5 text-xs text-slate-500">
          {resources.process.cpu_warmup
            ? "Baseline CPU interval warming up — next tick shows measured CPU %."
            : `${resources.system.cpu_count_logical} logical cores${
                resources.system.cpu_count_physical
                  ? ` (${resources.system.cpu_count_physical} physical)`
                  : ""
              }`}
        </p>
      </div>

      <div className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
        <div className="flex items-center justify-between text-xs text-slate-400">
          <span>Process RSS Memory</span>
          <HardDrive className="h-4 w-4 text-violet-400" />
        </div>
        <div className="mt-2 flex items-baseline gap-2">
          <span className="font-mono text-2xl font-semibold text-slate-100">
            {formatBytes(resources.process.memory_rss_bytes)}
          </span>
          <span className="font-mono text-xs text-slate-400">
            ({resources.process.memory_percent.toFixed(2)}%)
          </span>
        </div>
        <p className="mt-1.5 text-xs text-slate-500">
          Host RAM: {resources.system.memory_percent.toFixed(1)}% of{" "}
          {formatBytes(resources.system.memory_total_bytes)}
        </p>
      </div>

      <div className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
        <div className="flex items-center justify-between text-xs text-slate-400">
          <span>Active Threads</span>
          <Layers className="h-4 w-4 text-emerald-400" />
        </div>
        <div className="mt-2 flex items-baseline gap-2">
          <span className="font-mono text-2xl font-semibold text-slate-100">
            {resources.process.num_threads}
          </span>
          {thread_metrics && (
            <span className="font-mono text-xs text-slate-400">
              ({thread_metrics.active_thread_count} Python)
            </span>
          )}
        </div>
        <p className="mt-1.5 text-xs text-slate-500">
          Handles/FDs: {resources.process.open_handles_or_fds ?? "N/A"} · Uptime{" "}
          {formatDurationSeconds(resources.process.uptime_seconds)}
        </p>
      </div>

      <div
        className={`rounded-xl border p-4 ${
          lagExceedsThreshold
            ? "border-rose-500/50 bg-rose-950/20"
            : "border-slate-800/90 bg-slate-900/75"
        }`}
      >
        <div className="flex items-center justify-between text-xs text-slate-400">
          <span>Event-Loop Lag</span>
          <Timer
            className={`h-4 w-4 ${lagExceedsThreshold ? "text-rose-400" : "text-amber-400"}`}
          />
        </div>
        {is_current_process && async_metrics ? (
          <>
            <div className="mt-2 flex items-baseline gap-2">
              <span
                className={`font-mono text-2xl font-semibold ${
                  lagExceedsThreshold ? "text-rose-300" : "text-slate-100"
                }`}
              >
                {formatMs(async_metrics.current_lag_ms)}
              </span>
              <span className="font-mono text-xs text-slate-400">
                max {formatMs(async_metrics.max_lag_ms)}
              </span>
            </div>
            <p className="mt-1.5 text-xs text-slate-500">
              {async_metrics.active_task_count} pending tasks · {async_metrics.blocker_events_count}{" "}
              blockers
            </p>
          </>
        ) : (
          <>
            <div className="mt-2 font-mono text-sm font-medium text-slate-300">
              In-Process Only
            </div>
            <p className="mt-1.5 text-xs text-slate-500">
              Select the local FastAPI PID for asyncio loop metrics.
            </p>
          </>
        )}
      </div>

      <div className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
        <div className="flex items-center justify-between text-xs text-slate-400">
          <span>Profiler &amp; Storage</span>
          <Database className="h-4 w-4 text-sky-400" />
        </div>
        <div className="mt-2 flex items-center gap-2">
          <span
            className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-mono text-xs font-medium ${
              profiler_status.database_connected
                ? "bg-emerald-500/15 text-emerald-300"
                : "bg-rose-500/15 text-rose-300"
            }`}
          >
            SQLite {profiler_status.database_wal_enabled ? "WAL" : "OK"}
          </span>
          <span className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-0.5 font-mono text-xs text-slate-300">
            <Gauge className="h-3 w-3 text-cyan-400" />
            {profiler_status.active_ws_clients} WS
          </span>
        </div>
        <p className="mt-2 text-xs text-slate-500">
          Collect overhead: {formatMs(resources.collection_overhead_ms)}
        </p>
      </div>
    </div>
  );
}
