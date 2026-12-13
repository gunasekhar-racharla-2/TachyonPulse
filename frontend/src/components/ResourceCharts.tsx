import {
  Area,
  AreaChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { TelemetryPoint } from "../types/telemetry";

interface ResourceChartsProps {
  history: TelemetryPoint[];
  lagThresholdMs: number | null;
  isCurrentProcess: boolean;
  switchingToPid?: number | null;
}

export function ResourceCharts({
  history,
  lagThresholdMs,
  isCurrentProcess,
  switchingToPid = null,
}: ResourceChartsProps) {
  if (history.length === 0) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-8 text-center text-sm text-slate-400">
        {switchingToPid !== null
          ? `Switching live telemetry stream to PID ${switchingToPid}...`
          : "Waiting for live telemetry samples to plot CPU, memory, and event-loop charts..."}
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {switchingToPid !== null && (
        <div className="rounded-lg border border-cyan-500/30 bg-cyan-950/25 px-3 py-2 text-xs text-cyan-200">
          Switching chart stream to <span className="font-mono font-semibold">PID {switchingToPid}</span>{" "}
          — previous chart stays visible until the next telemetry sample arrives.
        </div>
      )}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      {/* CPU Utilization Chart */}
      <div className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">CPU Utilization (%)</h2>
            <p className="text-xs text-slate-400">
              Target process CPU vs. overall host CPU
            </p>
          </div>
          <span className="font-mono text-xs text-slate-400">
            {history.length} samples
          </span>
        </div>
        <div className="h-64 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={history} margin={{ top: 8, right: 12, left: -16, bottom: 0 }}>
              <defs>
                <linearGradient id="procCpuGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#22d3ee" stopOpacity={0.35} />
                  <stop offset="95%" stopColor="#22d3ee" stopOpacity={0.02} />
                </linearGradient>
                <linearGradient id="sysCpuGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#6366f1" stopOpacity={0.25} />
                  <stop offset="95%" stopColor="#6366f1" stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey="timeLabel" stroke="#64748b" tick={{ fontSize: 11 }} />
              <YAxis stroke="#64748b" tick={{ fontSize: 11 }} domain={[0, "auto"]} />
              <Tooltip
                contentStyle={{
                  backgroundColor: "#0f172a",
                  borderColor: "#334155",
                  borderRadius: "0.5rem",
                  fontSize: "12px",
                }}
              />
              <Legend wrapperStyle={{ fontSize: "12px" }} />
              <Area
                type="monotone"
                dataKey="processCpu"
                name="Process CPU %"
                stroke="#22d3ee"
                strokeWidth={2}
                fill="url(#procCpuGrad)"
                isAnimationActive={false}
              />
              <Area
                type="monotone"
                dataKey="systemCpu"
                name="System CPU %"
                stroke="#818cf8"
                strokeWidth={1.75}
                fill="url(#sysCpuGrad)"
                isAnimationActive={false}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Memory Usage Chart */}
      <div className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">Memory Footprint</h2>
            <p className="text-xs text-slate-400">
              Process RSS (MB) and host memory pressure (%)
            </p>
          </div>
        </div>
        <div className="h-64 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={history} margin={{ top: 8, right: 12, left: -10, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey="timeLabel" stroke="#64748b" tick={{ fontSize: 11 }} />
              <YAxis
                yAxisId="left"
                stroke="#a78bfa"
                tick={{ fontSize: 11 }}
                domain={["auto", "auto"]}
              />
              <YAxis
                yAxisId="right"
                orientation="right"
                stroke="#94a3b8"
                tick={{ fontSize: 11 }}
                domain={[0, 100]}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: "#0f172a",
                  borderColor: "#334155",
                  borderRadius: "0.5rem",
                  fontSize: "12px",
                }}
              />
              <Legend wrapperStyle={{ fontSize: "12px" }} />
              <Line
                yAxisId="left"
                type="monotone"
                dataKey="processMemoryMb"
                name="Process RSS (MB)"
                stroke="#a78bfa"
                strokeWidth={2}
                dot={false}
                isAnimationActive={false}
              />
              <Line
                yAxisId="right"
                type="monotone"
                dataKey="systemMemoryPct"
                name="System RAM %"
                stroke="#38bdf8"
                strokeWidth={1.75}
                dot={false}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Event-Loop Lag & Concurrency Chart */}
      <div className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4 xl:col-span-2">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">
              Event-Loop Lag (ms) &amp; Active Concurrency
            </h2>
            <p className="text-xs text-slate-400">
              {isCurrentProcess
                ? "Scheduling drift measured by AsyncProfiler alongside active OS threads and async tasks"
                : "External PID selected — plotting OS thread count only (event-loop lag is in-process only)"}
            </p>
          </div>
          {lagThresholdMs !== null && isCurrentProcess && (
            <span className="rounded border border-rose-500/30 bg-rose-500/10 px-2 py-0.5 font-mono text-xs text-rose-300">
              Blocker Threshold: {lagThresholdMs.toFixed(1)} ms
            </span>
          )}
        </div>
        <div className="h-60 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={history} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey="timeLabel" stroke="#64748b" tick={{ fontSize: 11 }} />
              <YAxis yAxisId="lag" stroke="#fbbf24" tick={{ fontSize: 11 }} domain={[0, "auto"]} />
              <YAxis
                yAxisId="counts"
                orientation="right"
                stroke="#34d399"
                tick={{ fontSize: 11 }}
                allowDecimals={false}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: "#0f172a",
                  borderColor: "#334155",
                  borderRadius: "0.5rem",
                  fontSize: "12px",
                }}
              />
              <Legend wrapperStyle={{ fontSize: "12px" }} />
              {lagThresholdMs !== null && isCurrentProcess && (
                <ReferenceLine
                  yAxisId="lag"
                  y={lagThresholdMs}
                  stroke="#f43f5e"
                  strokeDasharray="4 4"
                />
              )}
              {isCurrentProcess && (
                <Line
                  yAxisId="lag"
                  type="monotone"
                  dataKey="eventLoopLagMs"
                  name="Event-Loop Lag (ms)"
                  stroke="#fbbf24"
                  strokeWidth={2}
                  dot={false}
                  isAnimationActive={false}
                />
              )}
              <Line
                yAxisId="counts"
                type="monotone"
                dataKey="activeThreads"
                name="Active Threads"
                stroke="#34d399"
                strokeWidth={1.75}
                dot={false}
                isAnimationActive={false}
              />
              {isCurrentProcess && (
                <Line
                  yAxisId="counts"
                  type="monotone"
                  dataKey="activeAsyncTasks"
                  name="Pending Async Tasks"
                  stroke="#38bdf8"
                  strokeWidth={1.75}
                  dot={false}
                  isAnimationActive={false}
                />
              )}
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>
      </div>
    </div>
  );
}
