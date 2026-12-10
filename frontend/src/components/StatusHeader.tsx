import {
  Activity,
  Pause,
  Play,
  RefreshCw,
  ShieldAlert,
  Wifi,
  WifiOff,
} from "lucide-react";
import type {
  CapabilitiesResponse,
  ProfilerStatusSummary,
  WsConnectionStatus,
} from "../types/telemetry";
import { formatDurationSeconds, formatTimeShort } from "../utils/formatters";

interface StatusHeaderProps {
  status: WsConnectionStatus;
  lastUpdatedAt: string | null;
  reconnectAttempt: number;
  isPaused: boolean;
  intervalMs: number;
  targetPid: number | null;
  profilerStatus: ProfilerStatusSummary | null;
  capabilities: CapabilitiesResponse | null;
  onIntervalChange: (ms: number) => void;
  onPause: () => void;
  onResume: () => void;
  onReconnect: () => void;
}

const STATUS_BADGE_MAP: Record<
  WsConnectionStatus,
  { label: string; dotClass: string; badgeClass: string }
> = {
  connected: {
    label: "Live Stream Connected",
    dotClass: "bg-emerald-400 animate-pulse",
    badgeClass: "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
  },
  connecting: {
    label: "Connecting...",
    dotClass: "bg-amber-400 animate-pulse",
    badgeClass: "border-amber-500/30 bg-amber-500/10 text-amber-300",
  },
  reconnecting: {
    label: "Reconnecting",
    dotClass: "bg-amber-400 animate-ping",
    badgeClass: "border-amber-500/30 bg-amber-500/10 text-amber-300",
  },
  disconnected: {
    label: "Stream Paused",
    dotClass: "bg-slate-400",
    badgeClass: "border-slate-700 bg-slate-800/70 text-slate-300",
  },
  error: {
    label: "Connection Error",
    dotClass: "bg-rose-400",
    badgeClass: "border-rose-500/30 bg-rose-500/10 text-rose-300",
  },
};

export function StatusHeader({
  status,
  lastUpdatedAt,
  reconnectAttempt,
  isPaused,
  intervalMs,
  targetPid,
  profilerStatus,
  capabilities,
  onIntervalChange,
  onPause,
  onResume,
  onReconnect,
}: StatusHeaderProps) {
  const badge = STATUS_BADGE_MAP[status];

  return (
    <header className="border-b border-slate-800/80 bg-slate-900/90 backdrop-blur">
      <div className="mx-auto flex max-w-[1600px] flex-col gap-3 px-4 py-3.5 sm:px-6 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-500/10 text-cyan-400">
            <Activity className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-lg font-semibold tracking-tight text-slate-100">
                TachyonPulse
              </h1>
              <span className="rounded border border-slate-700 bg-slate-800 px-1.5 py-0.5 font-mono text-[11px] text-slate-300">
                v0.3.0
              </span>
              {capabilities && (
                <span className="hidden rounded border border-cyan-500/20 bg-cyan-500/10 px-2 py-0.5 font-mono text-[11px] text-cyan-300 sm:inline-block">
                  Python {capabilities.python_version} · {capabilities.platform_system}
                </span>
              )}
            </div>
            <p className="text-xs text-slate-400">
              Production Async &amp; Thread Profiler · Target PID:{" "}
              <span className="font-mono text-slate-200">
                {targetPid ?? capabilities?.pid ?? "—"}
              </span>
              {profilerStatus && (
                <>
                  {" "}
                  · Backend Uptime:{" "}
                  <span className="font-mono text-slate-300">
                    {formatDurationSeconds(profilerStatus.uptime_seconds)}
                  </span>
                </>
              )}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <div
            data-testid="ws-status-badge"
            className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium ${badge.badgeClass}`}
          >
            {status === "connected" ? (
              <Wifi className="h-3.5 w-3.5" />
            ) : status === "error" ? (
              <ShieldAlert className="h-3.5 w-3.5" />
            ) : (
              <WifiOff className="h-3.5 w-3.5" />
            )}
            <span className={`h-2 w-2 rounded-full ${badge.dotClass}`} />
            <span>
              {badge.label}
              {status === "reconnecting" && reconnectAttempt > 0
                ? ` (#${reconnectAttempt})`
                : ""}
            </span>
          </div>

          <div className="rounded-lg border border-slate-800 bg-slate-950/70 px-2.5 py-1 text-xs text-slate-400">
            Updated:{" "}
            <span data-testid="last-updated-time" className="font-mono text-slate-200">
              {formatTimeShort(lastUpdatedAt)}
            </span>
          </div>

          <label className="flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950/70 px-2.5 py-1 text-xs text-slate-400">
            <span>Cadence</span>
            <select
              aria-label="Stream interval"
              value={intervalMs}
              onChange={(e) => onIntervalChange(Number(e.target.value))}
              className="bg-transparent font-mono text-slate-200 focus:outline-none"
            >
              <option value={1000} className="bg-slate-900">
                1.0s
              </option>
              <option value={2000} className="bg-slate-900">
                2.0s
              </option>
              <option value={5000} className="bg-slate-900">
                5.0s
              </option>
            </select>
          </label>

          {isPaused ? (
            <button
              type="button"
              onClick={onResume}
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/30 bg-emerald-500/15 px-3 py-1.5 text-xs font-medium text-emerald-300 transition hover:bg-emerald-500/25"
            >
              <Play className="h-3.5 w-3.5" />
              Resume
            </button>
          ) : (
            <button
              type="button"
              onClick={onPause}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-700"
            >
              <Pause className="h-3.5 w-3.5" />
              Pause
            </button>
          )}

          <button
            type="button"
            onClick={onReconnect}
            title="Force WebSocket reconnect"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-700"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Reconnect</span>
          </button>
        </div>
      </div>
    </header>
  );
}
