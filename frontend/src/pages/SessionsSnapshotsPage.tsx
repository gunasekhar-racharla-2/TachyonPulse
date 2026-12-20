import {
  Camera,
  Database,
  Download,
  FileCode2,
  FolderClock,
  GitCompare,
  Play,
  RefreshCw,
  Search,
  Square,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import {
  ApiError,
  createSession,
  createSnapshot,
  downloadSessionReport,
  downloadSnapshotReport,
  getSessionDetail,
  getSnapshot,
  listSessions,
  listSnapshots,
  stopSession,
} from "../services/apiClient";
import type {
  SessionDetailResponse,
  SessionResponse,
  SnapshotResponse,
} from "../types/telemetry";
import { formatBytes, formatMs, formatTimeShort, shortFilePath } from "../utils/formatters";

interface SessionsSnapshotsPageProps {
  onCompareSession?: (sessionId: string) => void;
}

export function SessionsSnapshotsPage({ onCompareSession }: SessionsSnapshotsPageProps = {}) {
  const [sessions, setSessions] = useState<SessionResponse[]>([]);
  const [snapshots, setSnapshots] = useState<SnapshotResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Filters
  const [sessionStatusFilter, setSessionStatusFilter] = useState<"all" | "active" | "stopped">(
    "all",
  );
  const [sessionSearch, setSessionSearch] = useState("");
  const [snapshotTypeFilter, setSnapshotTypeFilter] = useState<string>("all");
  const [snapshotSearch, setSnapshotSearch] = useState("");

  // Selected detail views
  const [selectedSessionDetail, setSelectedSessionDetail] =
    useState<SessionDetailResponse | null>(null);
  const [sessionDetailLoading, setSessionDetailLoading] = useState(false);
  const [metricTypeFilter, setMetricTypeFilter] = useState<
    "all" | "resource" | "async" | "thread"
  >("all");

  const [selectedSnapshot, setSelectedSnapshot] = useState<SnapshotResponse | null>(null);
  const [snapshotDetailLoading, setSnapshotDetailLoading] = useState(false);
  const [showRawJson, setShowRawJson] = useState(false);

  // Create session & manual snapshot forms
  const { canMutate, isViewer } = useAuth();
  const [newSessionName, setNewSessionName] = useState("");
  const [newSessionPid, setNewSessionPid] = useState("");
  const [newSessionIntervalMs, setNewSessionIntervalMs] = useState(1000);
  const [snapshotLabel, setSnapshotLabel] = useState("manual-diagnostic");
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [sessList, snapList] = await Promise.all([
        listSessions(100),
        listSnapshots({ limit: 100 }),
      ]);
      setSessions(sessList);
      setSnapshots(snapList);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load sessions and snapshots.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleSelectSession = async (sessionId: string) => {
    setSessionDetailLoading(true);
    setError(null);
    try {
      const detail = await getSessionDetail(sessionId, 100, 25);
      setSelectedSessionDetail(detail);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load session details.");
    } finally {
      setSessionDetailLoading(false);
    }
  };

  const handleSelectSnapshot = async (snapshotId: string) => {
    setSnapshotDetailLoading(true);
    setError(null);
    try {
      const snap = await getSnapshot(snapshotId);
      setSelectedSnapshot(snap);
      setShowRawJson(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load snapshot details.");
    } finally {
      setSnapshotDetailLoading(false);
    }
  };

  const handleStartSession = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedName = newSessionName.trim() || `session-${Date.now()}`;
    const parsedPid = newSessionPid.trim() ? Number(newSessionPid.trim()) : null;
    if (parsedPid !== null && (!Number.isInteger(parsedPid) || parsedPid <= 0)) {
      setError("Target PID must be a positive integer.");
      return;
    }

    setError(null);
    setNotice(null);
    try {
      const created = await createSession({
        name: trimmedName,
        target_pid: parsedPid,
        sample_interval_ms: newSessionIntervalMs,
      });
      setNewSessionName("");
      setNotice(`Started profiling session "${created.name}" targeting PID ${created.target_pid}.`);
      await loadAll();
      await handleSelectSession(created.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to start profiling session.");
    }
  };

  const handleStopSession = async (sessionId: string) => {
    setError(null);
    setNotice(null);
    try {
      const stopped = await stopSession(sessionId);
      setNotice(`Stopped session "${stopped.name}".`);
      await loadAll();
      if (selectedSessionDetail?.session.id === sessionId) {
        await handleSelectSession(sessionId);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to stop profiling session.");
    }
  };

  const handleCaptureSnapshot = async () => {
    setError(null);
    setNotice(null);
    try {
      const created = await createSnapshot({
        session_id: selectedSessionDetail?.session.id ?? null,
        label: snapshotLabel.trim() || "manual-diagnostic",
        include_resources: true,
        include_async_tasks: true,
        include_thread_dumps: true,
      });
      setNotice(`Captured snapshot "${created.label}" (${created.id.slice(0, 8)}).`);
      await loadAll();
      setSelectedSnapshot(created);
      if (selectedSessionDetail?.session.id) {
        await handleSelectSession(selectedSessionDetail.session.id);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to capture manual snapshot.");
    }
  };

  const filteredSessions = useMemo(() => {
    const q = sessionSearch.trim().toLowerCase();
    return sessions.filter((s) => {
      if (sessionStatusFilter !== "all" && s.status !== sessionStatusFilter) {
        return false;
      }
      if (!q) return true;
      return (
        s.name.toLowerCase().includes(q) ||
        s.id.toLowerCase().includes(q) ||
        String(s.target_pid).includes(q)
      );
    });
  }, [sessions, sessionStatusFilter, sessionSearch]);

  const snapshotTypes = useMemo(() => {
    const set = new Set(snapshots.map((s) => s.snapshot_type));
    return ["all", ...Array.from(set).sort()];
  }, [snapshots]);

  const filteredSnapshots = useMemo(() => {
    const q = snapshotSearch.trim().toLowerCase();
    return snapshots.filter((snap) => {
      if (snapshotTypeFilter !== "all" && snap.snapshot_type !== snapshotTypeFilter) {
        return false;
      }
      if (!q) return true;
      return (
        snap.label.toLowerCase().includes(q) ||
        snap.id.toLowerCase().includes(q) ||
        snap.snapshot_type.toLowerCase().includes(q) ||
        String(snap.pid).includes(q)
      );
    });
  }, [snapshots, snapshotTypeFilter, snapshotSearch]);

  const filteredMetrics = useMemo(() => {
    const list = selectedSessionDetail?.recent_metrics ?? [];
    if (metricTypeFilter === "all") return list;
    return list.filter((m) => m.metric_type === metricTypeFilter);
  }, [selectedSessionDetail, metricTypeFilter]);

  const selectedPayload = selectedSnapshot?.payload ?? {};
  const snapResources = selectedPayload.resources as Record<string, unknown> | undefined;
  const snapProcRes = snapResources?.process as Record<string, unknown> | undefined;
  const snapAsync = selectedPayload.async as Record<string, unknown> | undefined;
  const snapThreads = selectedPayload.threads as Record<string, unknown> | undefined;
  const snapDumps = (snapThreads?.thread_dumps as Array<Record<string, unknown>> | undefined) ?? [];
  const snapCProfile =
    (selectedPayload.top_functions as Array<Record<string, unknown>> | undefined) ?? [];
  const snapUnavailable = selectedPayload.unavailable_capabilities as
    | Record<string, string>
    | undefined;

  return (
    <main className="mx-auto max-w-[1600px] space-y-5 px-4 py-6 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-lg font-semibold text-slate-100">
            <Database className="h-5 w-5 text-cyan-400" />
            Profiling Sessions & Diagnostic Snapshots
          </h1>
          <p className="text-xs text-slate-400">
            Browse historical SQLite profiling sessions, persisted metric timelines, thread/async/cProfile snapshots, and standalone exports.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadAll()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh History
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/40 bg-rose-950/30 px-4 py-3 text-xs text-rose-200"
        >
          {error}
        </div>
      )}

      {notice && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-950/30 px-4 py-3 text-xs text-emerald-200">
          {notice}
        </div>
      )}

      {/* Start Session + Capture Manual Snapshot Controls */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <form
          onSubmit={(e) => void handleStartSession(e)}
          className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 lg:col-span-7"
        >
          <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Play className="h-4 w-4 text-cyan-400" />
            Start Profiling Session
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
            <label className="block text-xs text-slate-400 sm:col-span-2">
              Session Name
              <input
                type="text"
                value={newSessionName}
                onChange={(e) => setNewSessionName(e.target.value)}
                placeholder="e.g. prod-latency-audit"
                aria-label="New session name"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
              />
            </label>
            <label className="block text-xs text-slate-400">
              Target PID (optional)
              <input
                type="text"
                value={newSessionPid}
                onChange={(e) => setNewSessionPid(e.target.value)}
                placeholder="Current server PID"
                aria-label="Target PID"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
              />
            </label>
            <label className="block text-xs text-slate-400">
              Sample Interval (ms)
              <input
                type="number"
                min={50}
                max={10000}
                value={newSessionIntervalMs}
                onChange={(e) => setNewSessionIntervalMs(Number(e.target.value))}
                aria-label="Sample interval ms"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
              />
            </label>
          </div>
          <div className="mt-3 flex items-center justify-between gap-2">
            {isViewer ? (
              <span className="text-[11px] text-slate-400">
                Read-only viewer role: creating sessions is disabled.
              </span>
            ) : (
              <span />
            )}
            <button
              type="submit"
              disabled={!canMutate}
              className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/20 px-3 py-1.5 text-xs font-medium text-cyan-200 hover:bg-cyan-500/30 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Play className="h-3.5 w-3.5" />
              Start Session
            </button>
          </div>
        </form>

        <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 lg:col-span-5">
          <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Camera className="h-4 w-4 text-cyan-400" />
            Capture Manual Snapshot
          </div>
          <label className="block text-xs text-slate-400">
            Snapshot Label{" "}
            {selectedSessionDetail
              ? `(attached to ${selectedSessionDetail.session.name})`
              : "(standalone current server)"}
            <input
              type="text"
              value={snapshotLabel}
              onChange={(e) => setSnapshotLabel(e.target.value)}
              aria-label="Manual snapshot label"
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
            />
          </label>
          <div className="mt-3 flex items-center justify-between gap-2">
            <span className="text-[11px] text-slate-500">
              Captures resources + in-process async tasks & thread dumps
            </span>
            <button
              type="button"
              onClick={() => void handleCaptureSnapshot()}
              disabled={!canMutate}
              title={
                !canMutate
                  ? "Viewer role is read-only and cannot capture new snapshots."
                  : undefined
              }
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/20 px-3 py-1.5 text-xs font-medium text-emerald-200 hover:bg-emerald-500/30 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Camera className="h-3.5 w-3.5" />
              Capture Snapshot
            </button>
          </div>
        </div>
      </div>

      {/* Historical Sessions List & Detail */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 xl:col-span-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <FolderClock className="h-4 w-4 text-cyan-400" />
              Historical Sessions ({filteredSessions.length})
            </h2>
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2 top-2 h-3 w-3 text-slate-500" />
                <input
                  type="text"
                  value={sessionSearch}
                  onChange={(e) => setSessionSearch(e.target.value)}
                  placeholder="Search sessions..."
                  aria-label="Search sessions"
                  className="w-36 rounded-lg border border-slate-700 bg-slate-950 py-1 pl-6 pr-2 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
                />
              </div>
              <select
                value={sessionStatusFilter}
                onChange={(e) =>
                  setSessionStatusFilter(e.target.value as "all" | "active" | "stopped")
                }
                aria-label="Filter sessions by status"
                className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
              >
                <option value="all">All</option>
                <option value="active">Active</option>
                <option value="stopped">Stopped</option>
              </select>
            </div>
          </div>

          {filteredSessions.length === 0 ? (
            <p className="py-8 text-center text-xs text-slate-500">
              {loading ? "Loading sessions..." : "No matching profiling sessions found."}
            </p>
          ) : (
            <div className="max-h-96 space-y-2 overflow-y-auto pr-1">
              {filteredSessions.map((sess) => {
                const selected = selectedSessionDetail?.session.id === sess.id;
                return (
                  <div
                    key={sess.id}
                    className={`rounded-lg border p-3 text-xs transition ${
                      selected
                        ? "border-cyan-500/60 bg-cyan-950/20"
                        : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => void handleSelectSession(sess.id)}
                        className="text-left"
                      >
                        <div className="font-semibold text-slate-100">{sess.name}</div>
                        <div className="mt-0.5 font-mono text-[11px] text-slate-400">
                          PID {sess.target_pid} · {sess.sample_interval_ms}ms · {sess.metrics_count}{" "}
                          metrics · {sess.snapshots_count} snapshots
                        </div>
                        <div className="mt-0.5 text-[11px] text-slate-500">
                          Started {formatTimeShort(sess.created_at)}
                          {sess.stopped_at ? ` · Stopped ${formatTimeShort(sess.stopped_at)}` : ""}
                        </div>
                      </button>
                      <div className="flex flex-col items-end gap-1.5">
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                            sess.status === "active"
                              ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                              : "border-slate-700 bg-slate-800 text-slate-300"
                          }`}
                        >
                          {sess.status}
                        </span>
                        {canMutate && sess.status === "active" && (
                          <button
                            type="button"
                            onClick={() => void handleStopSession(sess.id)}
                            className="inline-flex items-center gap-1 rounded border border-rose-500/40 bg-rose-500/15 px-2 py-0.5 text-[11px] text-rose-200 hover:bg-rose-500/25"
                          >
                            <Square className="h-2.5 w-2.5" />
                            Stop
                          </button>
                        )}
                        {onCompareSession && (
                          <button
                            type="button"
                            onClick={() => onCompareSession(sess.id)}
                            className="inline-flex items-center gap-1 rounded border border-cyan-500/35 bg-cyan-500/15 px-2 py-0.5 text-[11px] text-cyan-200 hover:bg-cyan-500/25"
                          >
                            <GitCompare className="h-2.5 w-2.5" />
                            Compare
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 xl:col-span-7">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-slate-100">Session Detail & Persisted Metrics</h2>
            {selectedSessionDetail && (
              <div className="flex items-center gap-1.5 text-xs">
                {(["all", "resource", "async", "thread"] as const).map((mt) => (
                  <button
                    key={mt}
                    type="button"
                    onClick={() => setMetricTypeFilter(mt)}
                    className={`rounded-md px-2.5 py-1 font-medium capitalize ${
                      metricTypeFilter === mt
                        ? "bg-cyan-500/20 text-cyan-300"
                        : "bg-slate-800 text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    {mt}
                  </button>
                ))}
              </div>
            )}
          </div>

          {sessionDetailLoading && (
            <p className="py-8 text-center text-xs text-slate-400">Loading session detail...</p>
          )}

          {!sessionDetailLoading && !selectedSessionDetail && (
            <p className="py-10 text-center text-xs text-slate-500">
              Select a profiling session from the list to inspect persisted metric samples and snapshots.
            </p>
          )}

          {!sessionDetailLoading && selectedSessionDetail && (
            <div className="space-y-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                <div>
                  <div className="font-semibold text-slate-100">
                    {selectedSessionDetail.session.name}
                  </div>
                  <div className="font-mono text-[11px] text-slate-400">
                    ID {selectedSessionDetail.session.id} · PID{" "}
                    {selectedSessionDetail.session.target_pid} ·{" "}
                    {selectedSessionDetail.session.sample_interval_ms} ms
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={downloadingKey !== null}
                    onClick={() => {
                      const sid = selectedSessionDetail.session.id;
                      setDownloadingKey(`session-json-${sid}`);
                      setError(null);
                      void downloadSessionReport(sid, "json")
                        .catch((err) => {
                          setError(
                            err instanceof ApiError
                              ? err.message
                              : "Failed to export session JSON.",
                          );
                        })
                        .finally(() => setDownloadingKey(null));
                    }}
                    aria-label="Export Session JSON"
                    className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-700 disabled:opacity-50"
                  >
                    <Download className="h-3 w-3" />
                    Session JSON
                  </button>
                  <button
                    type="button"
                    disabled={downloadingKey !== null}
                    onClick={() => {
                      const sid = selectedSessionDetail.session.id;
                      setDownloadingKey(`session-html-${sid}`);
                      setError(null);
                      void downloadSessionReport(sid, "html")
                        .catch((err) => {
                          setError(
                            err instanceof ApiError
                              ? err.message
                              : "Failed to export session HTML.",
                          );
                        })
                        .finally(() => setDownloadingKey(null));
                    }}
                    aria-label="Export Session HTML"
                    className="inline-flex items-center gap-1 rounded border border-cyan-500/40 bg-cyan-500/20 px-2.5 py-1 text-[11px] text-cyan-200 hover:bg-cyan-500/30 disabled:opacity-50"
                  >
                    <Download className="h-3 w-3" />
                    Session HTML
                  </button>
                  {onCompareSession && (
                    <button
                      type="button"
                      onClick={() => onCompareSession(selectedSessionDetail.session.id)}
                      className="inline-flex items-center gap-1 rounded border border-indigo-500/40 bg-indigo-500/20 px-2.5 py-1 text-[11px] text-indigo-200 hover:bg-indigo-500/30"
                    >
                      <GitCompare className="h-3 w-3" />
                      Compare Session
                    </button>
                  )}
                </div>
              </div>

              {selectedSessionDetail.session.notes && (
                <div className="rounded-lg border border-slate-800/80 bg-slate-950/50 px-3 py-2 text-[11px] text-slate-400">
                  Notes: {selectedSessionDetail.session.notes}
                </div>
              )}

              {selectedSessionDetail.summary && (
                <div
                  aria-label="Session Performance Summary"
                  className="grid grid-cols-2 gap-2 sm:grid-cols-4"
                >
                  <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
                    <div className="text-[11px] text-slate-400">Avg / Peak CPU</div>
                    <div className="mt-1 font-mono text-sm font-semibold text-cyan-300">
                      {selectedSessionDetail.summary.avg_cpu_percent !== null
                        ? `${selectedSessionDetail.summary.avg_cpu_percent.toFixed(1)}%`
                        : "—"}{" "}
                      /{" "}
                      {selectedSessionDetail.summary.max_cpu_percent !== null
                        ? `${selectedSessionDetail.summary.max_cpu_percent.toFixed(1)}%`
                        : "—"}
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
                    <div className="text-[11px] text-slate-400">Avg / Peak RSS</div>
                    <div className="mt-1 font-mono text-sm font-semibold text-violet-300">
                      {formatBytes(selectedSessionDetail.summary.avg_memory_rss_bytes)} /{" "}
                      {formatBytes(selectedSessionDetail.summary.max_memory_rss_bytes)}
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
                    <div className="text-[11px] text-slate-400">Avg / Max Loop Lag</div>
                    <div className="mt-1 font-mono text-sm font-semibold text-amber-300">
                      {formatMs(selectedSessionDetail.summary.avg_event_loop_lag_ms)} /{" "}
                      {formatMs(selectedSessionDetail.summary.max_event_loop_lag_ms)}
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
                    <div className="text-[11px] text-slate-400">Samples / cProfile</div>
                    <div className="mt-1 font-mono text-sm font-semibold text-emerald-300">
                      {selectedSessionDetail.summary.resource_samples} res ·{" "}
                      {selectedSessionDetail.summary.cprofile_snapshots} cProf
                    </div>
                  </div>
                </div>
              )}

              <div className="max-h-60 overflow-auto rounded-lg border border-slate-800">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-slate-950 text-[11px] uppercase text-slate-400">
                    <tr>
                      <th className="px-2.5 py-1.5">Time</th>
                      <th className="px-2.5 py-1.5">Type</th>
                      <th className="px-2.5 py-1.5 text-right">CPU %</th>
                      <th className="px-2.5 py-1.5 text-right">RSS</th>
                      <th className="px-2.5 py-1.5 text-right">Lag (ms)</th>
                      <th className="px-2.5 py-1.5 text-right">Tasks / Threads</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80">
                    {filteredMetrics.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="px-3 py-4 text-center text-slate-500">
                          No metrics match the selected filter.
                        </td>
                      </tr>
                    ) : (
                      filteredMetrics.slice(0, 60).map((m) => (
                        <tr key={m.id} className="hover:bg-slate-800/40">
                          <td className="px-2.5 py-1 font-mono text-[11px] text-slate-400">
                            {formatTimeShort(m.recorded_at)}
                          </td>
                          <td className="px-2.5 py-1 font-mono text-[11px] text-cyan-300">
                            {m.metric_type}
                          </td>
                          <td className="px-2.5 py-1 text-right font-mono">
                            {m.cpu_percent !== null ? `${m.cpu_percent.toFixed(1)}%` : "—"}
                          </td>
                          <td className="px-2.5 py-1 text-right font-mono">
                            {m.memory_rss_bytes !== null ? formatBytes(m.memory_rss_bytes) : "—"}
                          </td>
                          <td className="px-2.5 py-1 text-right font-mono">
                            {m.event_loop_lag_ms !== null
                              ? `${m.event_loop_lag_ms.toFixed(2)}`
                              : "—"}
                          </td>
                          <td className="px-2.5 py-1 text-right font-mono">
                            {m.active_async_tasks !== null ? `${m.active_async_tasks} tasks` : ""}
                            {m.active_async_tasks !== null && m.active_threads !== null
                              ? " · "
                              : ""}
                            {m.active_threads !== null ? `${m.active_threads} thr` : ""}
                            {m.active_async_tasks === null && m.active_threads === null ? "—" : ""}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>

              {selectedSessionDetail.snapshots.length > 0 && (
                <div>
                  <div className="mb-1.5 text-[11px] font-medium uppercase tracking-wide text-slate-400">
                    Attached Snapshots ({selectedSessionDetail.snapshots.length})
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {selectedSessionDetail.snapshots.map((snap) => (
                      <button
                        key={snap.id}
                        type="button"
                        onClick={() => void handleSelectSnapshot(snap.id)}
                        className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] text-slate-200 hover:border-cyan-500/50"
                      >
                        {snap.label} ({snap.snapshot_type})
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </section>
      </div>

      {/* Snapshot Browser & Detail Inspector */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 xl:col-span-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <Camera className="h-4 w-4 text-cyan-400" />
              Diagnostic & Profiling Snapshots ({filteredSnapshots.length})
            </h2>
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2 top-2 h-3 w-3 text-slate-500" />
                <input
                  type="text"
                  value={snapshotSearch}
                  onChange={(e) => setSnapshotSearch(e.target.value)}
                  placeholder="Search snapshots..."
                  aria-label="Search snapshots"
                  className="w-36 rounded-lg border border-slate-700 bg-slate-950 py-1 pl-6 pr-2 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
                />
              </div>
              <select
                value={snapshotTypeFilter}
                onChange={(e) => setSnapshotTypeFilter(e.target.value)}
                aria-label="Filter snapshots by type"
                className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
              >
                {snapshotTypes.map((st) => (
                  <option key={st} value={st}>
                    {st === "all" ? "All types" : st}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {filteredSnapshots.length === 0 ? (
            <p className="py-8 text-center text-xs text-slate-500">
              {loading ? "Loading snapshots..." : "No matching snapshots found."}
            </p>
          ) : (
            <div className="max-h-96 space-y-2 overflow-y-auto pr-1">
              {filteredSnapshots.map((snap) => {
                const isSelected = selectedSnapshot?.id === snap.id;
                return (
                  <button
                    key={snap.id}
                    type="button"
                    onClick={() => void handleSelectSnapshot(snap.id)}
                    className={`w-full rounded-lg border p-3 text-left text-xs transition ${
                      isSelected
                        ? "border-cyan-500/60 bg-cyan-950/20"
                        : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-slate-100">{snap.label}</span>
                      <span className="rounded-full border border-slate-700 bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-cyan-300">
                        {snap.snapshot_type}
                      </span>
                    </div>
                    <div className="mt-1 font-mono text-[11px] text-slate-400">
                      PID {snap.pid} · {formatTimeShort(snap.created_at)}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 xl:col-span-7">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-slate-100">Snapshot Diagnostic Inspector</h2>
            {selectedSnapshot && (
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowRawJson((v) => !v)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700"
                >
                  <FileCode2 className="h-3.5 w-3.5" />
                  {showRawJson ? "Structured View" : "Raw JSON"}
                </button>
                <button
                  type="button"
                  disabled={downloadingKey !== null}
                  onClick={() => {
                    const snapId = selectedSnapshot.id;
                    setDownloadingKey(`snap-json-${snapId}`);
                    setError(null);
                    void downloadSnapshotReport(snapId, "json")
                      .catch((err) => {
                        setError(
                          err instanceof ApiError
                            ? err.message
                            : "Failed to export snapshot JSON.",
                        );
                      })
                      .finally(() => setDownloadingKey(null));
                  }}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700 disabled:opacity-50"
                >
                  <Download className="h-3.5 w-3.5" />
                  Export JSON
                </button>
                <button
                  type="button"
                  disabled={downloadingKey !== null}
                  onClick={() => {
                    const snapId = selectedSnapshot.id;
                    setDownloadingKey(`snap-html-${snapId}`);
                    setError(null);
                    void downloadSnapshotReport(snapId, "html")
                      .catch((err) => {
                        setError(
                          err instanceof ApiError
                            ? err.message
                            : "Failed to export snapshot HTML.",
                        );
                      })
                      .finally(() => setDownloadingKey(null));
                  }}
                  className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/20 px-2.5 py-1 text-xs font-medium text-cyan-200 hover:bg-cyan-500/30 disabled:opacity-50"
                >
                  <Download className="h-3.5 w-3.5" />
                  Export HTML
                </button>
              </div>
            )}
          </div>

          {snapshotDetailLoading && (
            <p className="py-8 text-center text-xs text-slate-400">Loading snapshot details...</p>
          )}

          {!snapshotDetailLoading && !selectedSnapshot && (
            <p className="py-10 text-center text-xs text-slate-500">
              Select a snapshot from the browser to inspect captured diagnostics, thread stacks, or `cProfile` hotspots.
            </p>
          )}

          {!snapshotDetailLoading && selectedSnapshot && showRawJson && (
            <pre className="max-h-96 overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-3 font-mono text-[11px] text-slate-300">
              {JSON.stringify(selectedSnapshot, null, 2)}
            </pre>
          )}

          {!snapshotDetailLoading && selectedSnapshot && !showRawJson && (
            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-3 rounded-lg border border-slate-800 bg-slate-950/70 p-3 sm:grid-cols-4">
                <div>
                  <span className="text-[11px] text-slate-500">Label / Type</span>
                  <div className="font-semibold text-slate-100">
                    {selectedSnapshot.label} ({selectedSnapshot.snapshot_type})
                  </div>
                </div>
                <div>
                  <span className="text-[11px] text-slate-500">Target PID</span>
                  <div className="font-mono text-slate-200">{selectedSnapshot.pid}</div>
                </div>
                <div>
                  <span className="text-[11px] text-slate-500">Process CPU / RSS</span>
                  <div className="font-mono text-slate-200">
                    {typeof snapProcRes?.cpu_percent === "number"
                      ? `${snapProcRes.cpu_percent.toFixed(1)}%`
                      : "—"}{" "}
                    ·{" "}
                    {typeof snapProcRes?.memory_rss_bytes === "number"
                      ? formatBytes(snapProcRes.memory_rss_bytes)
                      : "—"}
                  </div>
                </div>
                <div>
                  <span className="text-[11px] text-slate-500">Event-Loop Lag</span>
                  <div className="font-mono text-slate-200">
                    {typeof snapAsync?.current_lag_ms === "number"
                      ? formatMs(snapAsync.current_lag_ms)
                      : "—"}
                  </div>
                </div>
              </div>

              {snapUnavailable && Object.keys(snapUnavailable).length > 0 && (
                <div className="rounded-lg border border-amber-500/30 bg-amber-950/20 p-3 text-[11px] text-amber-200">
                  <strong>Capability Limitations:</strong>{" "}
                  {Object.entries(snapUnavailable)
                    .map(([k, v]) => `${k}: ${v}`)
                    .join(" | ")}
                </div>
              )}

              {snapCProfile.length > 0 && (
                <div className="max-h-56 overflow-auto rounded-lg border border-slate-800">
                  <div className="bg-slate-950 px-3 py-1.5 text-[11px] font-medium uppercase text-slate-400">
                    Top `cProfile` Functions ({snapCProfile.length})
                  </div>
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-950/80 text-[11px] text-slate-400">
                      <tr>
                        <th className="px-2.5 py-1">Function</th>
                        <th className="px-2.5 py-1 text-right">Calls</th>
                        <th className="px-2.5 py-1 text-right">Cum (ms)</th>
                        <th className="px-2.5 py-1 text-right">Self (ms)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/70">
                      {snapCProfile.slice(0, 15).map((fn, idx) => (
                        <tr key={`${String(fn.function_name)}-${idx}`}>
                          <td className="px-2.5 py-1 font-mono text-[11px] text-slate-200">
                            {String(fn.function_name)} (
                            {shortFilePath(String(fn.filename ?? ""))})
                          </td>
                          <td className="px-2.5 py-1 text-right font-mono">
                            {Number(fn.total_calls ?? 0)}
                          </td>
                          <td className="px-2.5 py-1 text-right font-mono text-cyan-300">
                            {(Number(fn.cumulative_time_sec ?? 0) * 1000).toFixed(2)}
                          </td>
                          <td className="px-2.5 py-1 text-right font-mono">
                            {(Number(fn.total_time_sec ?? 0) * 1000).toFixed(2)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {snapDumps.length > 0 && (
                <div className="max-h-56 space-y-2 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                  <div className="text-[11px] font-medium uppercase text-slate-400">
                    Thread Stack Dumps ({snapDumps.length})
                  </div>
                  {snapDumps.slice(0, 6).map((td, idx) => {
                    const frames =
                      (td.frames as Array<Record<string, unknown>> | undefined) ?? [];
                    return (
                      <div key={idx} className="rounded border border-slate-800 bg-slate-900/80 p-2">
                        <div className="font-mono text-[11px] text-slate-200">
                          {String(td.name ?? "thread")} (tid {String(td.ident ?? "?")})
                        </div>
                        <div className="mt-1 space-y-0.5 font-mono text-[11px] text-slate-400">
                          {frames.slice(-3).map((fr, fi) => (
                            <div key={fi} className="truncate">
                              {shortFilePath(String(fr.filename ?? ""))}:
                              {String(fr.lineno ?? 0)} in {String(fr.function ?? "")}
                            </div>
                          ))}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </section>
      </div>
    </main>
  );
}
