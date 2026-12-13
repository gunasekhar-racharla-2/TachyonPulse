import { Lock, RefreshCw, Search, Server } from "lucide-react";
import { useMemo, useState } from "react";
import type { ProcessSummary } from "../types/telemetry";
import { formatBytes } from "../utils/formatters";

interface ProcessSelectorPanelProps {
  processes: ProcessSummary[];
  loading: boolean;
  error: string | null;
  selectedPid: number | null;
  currentServerPid: number | null;
  onSelectPid: (pid: number) => void;
  onRefresh: () => void;
}

export function ProcessSelectorPanel({
  processes,
  loading,
  error,
  selectedPid,
  currentServerPid,
  onSelectPid,
  onRefresh,
}: ProcessSelectorPanelProps) {
  const [search, setSearch] = useState("");
  const [filterMode, setFilterMode] = useState<"all" | "accessible" | "self">("all");

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return processes.filter((proc) => {
      if (filterMode === "accessible" && !proc.accessible) {
        return false;
      }
      if (filterMode === "self" && !proc.is_current_process) {
        return false;
      }
      if (!q) {
        return true;
      }
      return (
        String(proc.pid).includes(q) ||
        proc.name.toLowerCase().includes(q) ||
        (proc.cmdline_preview ?? "").toLowerCase().includes(q)
      );
    });
  }, [processes, search, filterMode]);

  const effectiveSelected = selectedPid ?? currentServerPid;

  const { childrenByPpid, processByPid } = useMemo(() => {
    const byPid = new Map<number, ProcessSummary>();
    const children = new Map<number, ProcessSummary[]>();
    for (const proc of processes) {
      byPid.set(proc.pid, proc);
    }
    for (const proc of processes) {
      if (proc.ppid != null && byPid.has(proc.ppid) && proc.ppid !== proc.pid) {
        const list = children.get(proc.ppid) ?? [];
        list.push(proc);
        children.set(proc.ppid, list);
      }
    }
    return { childrenByPpid: children, processByPid: byPid };
  }, [processes]);

  const hasLauncherPairs = useMemo(
    () =>
      processes.some((proc) => {
        const children = childrenByPpid.get(proc.pid);
        return Boolean(
          children?.length &&
            ((proc.memory_rss_bytes ?? 0) < 12 * 1024 * 1024 ||
              children.some((c) => c.cmdline_preview && c.cmdline_preview === proc.cmdline_preview)),
        );
      }),
    [processes, childrenByPpid],
  );

  return (
    <aside className="flex flex-col rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Server className="h-4 w-4 text-cyan-400" />
          <h2 className="text-sm font-semibold text-slate-100">Python Processes</h2>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          aria-label="Refresh process list"
          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2 py-1 text-xs text-slate-200 hover:bg-slate-700 disabled:opacity-50"
        >
          <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      <div className="relative mb-2.5">
        <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search PID, name, cmdline..."
          className="w-full rounded-lg border border-slate-800 bg-slate-950 py-1.5 pl-8 pr-3 text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500/50 focus:outline-none"
        />
      </div>

      <div className="mb-3 flex gap-1 text-[11px]">
        {(["all", "accessible", "self"] as const).map((mode) => (
          <button
            key={mode}
            type="button"
            onClick={() => setFilterMode(mode)}
            className={`rounded-md px-2.5 py-1 font-medium capitalize transition ${
              filterMode === mode
                ? "bg-cyan-500/20 text-cyan-300"
                : "bg-slate-950/60 text-slate-400 hover:text-slate-200"
            }`}
          >
            {mode === "self" ? "Local Runtime" : mode}
          </button>
        ))}
      </div>

      {hasLauncherPairs && (
        <p className="mb-2.5 rounded-lg border border-amber-500/25 bg-amber-950/20 px-2.5 py-1.5 text-[11px] text-amber-200/90">
          Windows <code className="font-mono">.venv</code> launchers spawn a lightweight stub parent
          and a child worker. Select the child worker PID for active runtime telemetry.
        </p>
      )}

      {error && (
        <div className="mb-3 rounded-lg border border-rose-500/30 bg-rose-950/30 p-2.5 text-xs text-rose-300">
          {error}
        </div>
      )}

      {loading && processes.length === 0 ? (
        <div className="space-y-2">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="h-16 animate-pulse rounded-lg bg-slate-800/50" />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-800 p-4 text-center text-xs text-slate-500">
          No Python processes match the current filter.
        </div>
      ) : (
        <div className="max-h-[420px] space-y-2 overflow-y-auto pr-1">
          {filtered.map((proc) => {
            const isSelected = proc.pid === effectiveSelected;
            const childProcs = childrenByPpid.get(proc.pid) ?? [];
            const isLauncherStub =
              !proc.is_current_process &&
              childProcs.length > 0 &&
              ((proc.memory_rss_bytes ?? 0) < 12 * 1024 * 1024 ||
                childProcs.some((c) => c.cmdline_preview && c.cmdline_preview === proc.cmdline_preview));
            const parentProc = proc.ppid != null ? processByPid.get(proc.ppid) : undefined;
            const isPythonChildWorker = Boolean(parentProc);
            return (
              <button
                key={proc.pid}
                type="button"
                disabled={!proc.accessible}
                onClick={() => onSelectPid(proc.pid)}
                className={`w-full rounded-lg border p-2.5 text-left transition ${
                  isSelected
                    ? "border-cyan-500/60 bg-cyan-500/10"
                    : proc.accessible
                      ? "border-slate-800 bg-slate-950/60 hover:border-slate-700 hover:bg-slate-900"
                      : "cursor-not-allowed border-slate-800/60 bg-slate-950/30 opacity-60"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 truncate">
                    <span className="font-mono text-xs font-semibold text-cyan-300">
                      PID {proc.pid}
                    </span>
                    <span className="truncate text-xs font-medium text-slate-200">
                      {proc.name}
                    </span>
                  </div>
                  {proc.is_current_process ? (
                    <span className="shrink-0 rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                      IN-PROCESS
                    </span>
                  ) : !proc.accessible ? (
                    <span className="inline-flex shrink-0 items-center gap-1 rounded bg-rose-500/15 px-1.5 py-0.5 font-mono text-[10px] text-rose-300">
                      <Lock className="h-2.5 w-2.5" />
                      DENIED
                    </span>
                  ) : isLauncherStub ? (
                    <span className="shrink-0 rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">
                      LAUNCHER
                    </span>
                  ) : isPythonChildWorker ? (
                    <span className="shrink-0 rounded bg-sky-500/15 px-1.5 py-0.5 font-mono text-[10px] text-sky-300">
                      WORKER
                    </span>
                  ) : (
                    <span className="shrink-0 rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                      EXTERNAL
                    </span>
                  )}
                </div>

                {proc.accessible ? (
                  <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5 font-mono text-[11px] text-slate-400">
                    <span>CPU {proc.cpu_percent?.toFixed(1) ?? "0.0"}%</span>
                    <span>RSS {formatBytes(proc.memory_rss_bytes)}</span>
                    <span>Threads {proc.num_threads ?? "—"}</span>
                    {proc.ppid != null && (
                      <span className="text-slate-500">
                        {isPythonChildWorker ? `Child of PID ${proc.ppid}` : `PPID ${proc.ppid}`}
                      </span>
                    )}
                    {isLauncherStub && (
                      <span className="text-amber-300/90">
                        Spawns PID {childProcs.map((c) => c.pid).join(", ")}
                      </span>
                    )}
                  </div>
                ) : (
                  <p className="mt-1 truncate text-[11px] text-rose-300/80">
                    {proc.access_error ?? "Insufficient OS permissions"}
                  </p>
                )}

                {proc.cmdline_preview && (
                  <p className="mt-1 truncate font-mono text-[10px] text-slate-500">
                    {proc.cmdline_preview}
                  </p>
                )}
              </button>
            );
          })}
        </div>
      )}
    </aside>
  );
}
