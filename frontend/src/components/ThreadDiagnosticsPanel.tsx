import { Check, ChevronDown, ChevronRight, Copy, Cpu, Search, ShieldAlert } from "lucide-react";
import { useMemo, useState } from "react";
import type { ThreadDumpEntry, ThreadMetricsSnapshot } from "../types/telemetry";
import { formatDurationSeconds, formatMs, shortFilePath } from "../utils/formatters";

interface ThreadDiagnosticsPanelProps {
  threadMetrics: ThreadMetricsSnapshot | null;
  isCurrentProcess: boolean;
  unavailableReason?: string;
}

type ThreadActivityState = "active" | "idle" | "no_frames";

function classifyThreadActivity(dump: ThreadDumpEntry | undefined): ThreadActivityState {
  if (!dump || dump.frames.length === 0) {
    return "no_frames";
  }
  const leaf = dump.frames[dump.frames.length - 1];
  const fileLower = leaf.filename.toLowerCase().replace(/\\/g, "/");
  const fnLower = leaf.function.toLowerCase();
  const isStdlibWaitFile =
    fileLower.includes("/selectors.py") ||
    fileLower.includes("/threading.py") ||
    fileLower.includes("/queue.py") ||
    fileLower.includes("/concurrent/futures/") ||
    fileLower.includes("/asyncio/") ||
    fileLower.includes("/socketserver.py");
  const isWaitFn =
    fnLower === "wait" ||
    fnLower === "_wait_for_tstate_lock" ||
    fnLower === "select" ||
    fnLower === "_poll" ||
    fnLower === "poll" ||
    fnLower === "_worker";
  return isStdlibWaitFile && isWaitFn ? "idle" : "active";
}

function formatStackForCopy(name: string, ident: number | null, dump: ThreadDumpEntry): string {
  const header = `${name} (ident=${ident ?? "unknown"}, daemon=${dump.daemon})`;
  const lines = dump.frames.map(
    (frame, idx) =>
      `  #${idx} ${frame.function}() at ${frame.filename}:${frame.lineno}${
        frame.code_line ? `\n      ${frame.code_line}` : ""
      }`,
  );
  return [header, ...lines].join("\n");
}

export function ThreadDiagnosticsPanel({
  threadMetrics,
  isCurrentProcess,
  unavailableReason,
}: ThreadDiagnosticsPanelProps) {
  const [search, setSearch] = useState("");
  const [expandedIdents, setExpandedIdents] = useState<Record<number, boolean>>({});
  const [copiedIdent, setCopiedIdent] = useState<number | null>(null);

  const dumpByIdent = useMemo(() => {
    const map = new Map<number, ThreadMetricsSnapshot["thread_dumps"][number]>();
    if (threadMetrics) {
      for (const dump of threadMetrics.thread_dumps) {
        map.set(dump.ident, dump);
      }
    }
    return map;
  }, [threadMetrics]);

  const filteredThreads = useMemo(() => {
    if (!threadMetrics) {
      return [];
    }
    const q = search.trim().toLowerCase();
    const list = !q
      ? [...threadMetrics.threads]
      : threadMetrics.threads.filter(
          (t) =>
            t.name.toLowerCase().includes(q) ||
            String(t.ident ?? "").includes(q) ||
            String(t.native_id ?? "").includes(q),
        );

    const priority: Record<ThreadActivityState, number> = {
      active: 0,
      idle: 1,
      no_frames: 2,
    };
    list.sort((a, b) => {
      const aState = classifyThreadActivity(
        a.ident !== null ? dumpByIdent.get(a.ident) : undefined,
      );
      const bState = classifyThreadActivity(
        b.ident !== null ? dumpByIdent.get(b.ident) : undefined,
      );
      return priority[aState] - priority[bState];
    });
    return list;
  }, [threadMetrics, search, dumpByIdent]);

  const handleCopyStack = async (name: string, ident: number, dump: ThreadDumpEntry) => {
    const text = formatStackForCopy(name, ident, dump);
    try {
      await navigator.clipboard?.writeText(text);
      setCopiedIdent(ident);
      window.setTimeout(() => {
        setCopiedIdent((prev) => (prev === ident ? null : prev));
      }, 2000);
    } catch {
      // Ignore clipboard write errors in restricted environments.
    }
  };

  const toggleThread = (ident: number | null) => {
    if (ident === null) {
      return;
    }
    setExpandedIdents((prev) => ({ ...prev, [ident]: !prev[ident] }));
  };

  if (!isCurrentProcess) {
    return (
      <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
        <div className="flex items-start gap-3 rounded-lg border border-amber-500/30 bg-amber-950/20 p-4 text-xs text-amber-200">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <div>
            <p className="font-semibold">Thread Stack Dumps Unavailable for External PID</p>
            <p className="mt-1 text-amber-200/80">
              {unavailableReason ||
                "Python thread stack inspection via sys._current_frames() is only available in-process."}
            </p>
          </div>
        </div>
      </section>
    );
  }

  if (!threadMetrics) {
    return (
      <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-6 text-center text-xs text-slate-400">
        Waiting for live thread diagnostics...
      </section>
    );
  }

  return (
    <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <Cpu className="h-4 w-4 text-emerald-400" />
            <h2 className="text-sm font-semibold text-slate-100">
              Thread Diagnostics &amp; Stack Traces
            </h2>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            Active: <span className="font-mono text-slate-200">{threadMetrics.active_thread_count}</span> ·
            Seen: <span className="font-mono text-slate-200">{threadMetrics.total_threads_seen}</span> ·
            Terminated:{" "}
            <span className="font-mono text-slate-200">{threadMetrics.terminated_threads_seen}</span> ·
            Overhead:{" "}
            <span className="font-mono text-slate-200">
              {formatMs(threadMetrics.collection_overhead_ms)}
            </span>
          </p>
        </div>

        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter threads..."
            className="w-48 rounded-lg border border-slate-800 bg-slate-950 py-1 pl-8 pr-2.5 text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500/50 focus:outline-none"
          />
        </div>
      </div>

      {filteredThreads.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-800 p-6 text-center text-xs text-slate-500">
          No active threads match your search filter.
        </div>
      ) : (
        <div className="space-y-2">
          {filteredThreads.map((thread) => {
            const ident = thread.ident ?? -1;
            const dump = thread.ident !== null ? dumpByIdent.get(thread.ident) : undefined;
            const activity = classifyThreadActivity(dump);
            const isOpen = Boolean(expandedIdents[ident]);

            return (
              <div
                key={`${ident}-${thread.name}`}
                className="overflow-hidden rounded-lg border border-slate-800 bg-slate-950/60"
              >
                <button
                  type="button"
                  onClick={() => toggleThread(thread.ident)}
                  className="flex w-full flex-wrap items-center justify-between gap-2 px-3 py-2.5 text-left transition hover:bg-slate-900/70"
                >
                  <div className="flex items-center gap-2">
                    {isOpen ? (
                      <ChevronDown className="h-4 w-4 text-slate-400" />
                    ) : (
                      <ChevronRight className="h-4 w-4 text-slate-400" />
                    )}
                    <span className="font-mono text-xs font-semibold text-slate-100">
                      {thread.name}
                    </span>
                    <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                      ident:{thread.ident ?? "—"}
                    </span>
                    {thread.native_id !== null && (
                      <span className="hidden rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-400 sm:inline">
                        native:{thread.native_id}
                      </span>
                    )}
                    {thread.daemon && (
                      <span className="rounded border border-indigo-500/30 bg-indigo-500/10 px-1.5 py-0.5 font-mono text-[10px] text-indigo-300">
                        daemon
                      </span>
                    )}
                    {activity === "active" && (
                      <span className="rounded border border-emerald-500/30 bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                        active stack
                      </span>
                    )}
                    {activity === "idle" && (
                      <span className="rounded border border-slate-700 bg-slate-800/80 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                        idle wait
                      </span>
                    )}
                  </div>

                  <div className="flex items-center gap-3 font-mono text-[11px] text-slate-400">
                    <span>{dump ? `${dump.frames.length} frames` : "no frames"}</span>
                    <span>alive {formatDurationSeconds(thread.observed_lifetime_seconds)}</span>
                  </div>
                </button>

                {isOpen && (
                  <div className="border-t border-slate-800/80 bg-slate-950 px-3 py-2.5">
                    {!dump || dump.frames.length === 0 ? (
                      <p className="text-xs text-slate-500">
                        No Python stack frames captured for this thread.
                      </p>
                    ) : (
                      <div className="space-y-2">
                        <div className="flex justify-end">
                          <button
                            type="button"
                            onClick={() => void handleCopyStack(thread.name, ident, dump)}
                            className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-300 hover:border-cyan-500/50 hover:text-cyan-200"
                          >
                            {copiedIdent === ident ? (
                              <>
                                <Check className="h-3 w-3 text-emerald-400" />
                                Copied Stack
                              </>
                            ) : (
                              <>
                                <Copy className="h-3 w-3" />
                                Copy Stack
                              </>
                            )}
                          </button>
                        </div>
                        <ol className="space-y-1.5 font-mono text-xs">
                        {dump.frames.map((frame, idx) => (
                          <li
                            key={`${frame.filename}-${frame.lineno}-${idx}`}
                            className="rounded border border-slate-800/70 bg-slate-900/50 px-2.5 py-1.5"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="text-cyan-300">{frame.function}()</span>
                              <span className="text-slate-400">
                                {shortFilePath(frame.filename)}:{frame.lineno}
                              </span>
                            </div>
                            {frame.code_line && (
                              <div className="mt-1 truncate text-[11px] text-slate-300">
                                {frame.code_line}
                              </div>
                            )}
                          </li>
                        ))}
                        </ol>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
