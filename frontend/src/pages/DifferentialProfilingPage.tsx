import {
  AlertTriangle,
  ArrowRight,
  Download,
  GitCompare,
  History,
  Play,
  PlusCircle,
  RefreshCw,
  Search,
  SlidersHorizontal,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import { DifferentialFlamegraph } from "../components/DifferentialFlamegraph";
import {
  ApiError,
  createComparison,
  createSession,
  downloadComparisonReport,
  getComparison,
  listComparisons,
  listSessions,
  runCProfileCapture,
  stopSession,
} from "../services/apiClient";
import type {
  ComparisonResultResponse,
  ComparisonSummaryResponse,
  SessionResponse,
} from "../types/telemetry";
import { formatBytes, formatTimeShort, shortFilePath } from "../utils/formatters";

function severityBadge(severity: string): string {
  if (severity === "critical" || severity === "regressed" || severity === "added") {
    return "border-rose-500/40 bg-rose-500/15 text-rose-300";
  }
  if (severity === "warning") {
    return "border-amber-500/40 bg-amber-500/15 text-amber-300";
  }
  if (severity === "improvement" || severity === "improved" || severity === "removed") {
    return "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
  }
  return "border-slate-700 bg-slate-800 text-slate-300";
}

function fmtSigned(val: number | null, suffix = "", digits = 2): string {
  if (val === null || Number.isNaN(val)) {
    return "—";
  }
  const sign = val > 0 ? "+" : "";
  return `${sign}${val.toFixed(digits)}${suffix}`;
}

interface DifferentialProfilingPageProps {
  preselectedSessionId?: string | null;
  onConsumePreselectedSession?: () => void;
}

export function DifferentialProfilingPage({
  preselectedSessionId = null,
  onConsumePreselectedSession,
}: DifferentialProfilingPageProps = {}) {
  const [sessions, setSessions] = useState<SessionResponse[]>([]);
  const [history, setHistory] = useState<ComparisonSummaryResponse[]>([]);
  const { canMutate, isViewer } = useAuth();
  const [loadingInit, setLoadingInit] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);

  const [baselineId, setBaselineId] = useState<string>("");
  const [comparisonId, setComparisonId] = useState<string>("");
  const [comparisonName, setComparisonName] = useState<string>("");
  const [comparing, setComparing] = useState(false);
  const [activeResult, setActiveResult] = useState<ComparisonResultResponse | null>(null);

  const [showThresholds, setShowThresholds] = useState(false);
  const [execWarnPct, setExecWarnPct] = useState<number>(15);
  const [execCritPct, setExecCritPct] = useState<number>(40);
  const [minDeltaMs, setMinDeltaMs] = useState<number>(1.0);

  const [fnFilter, setFnFilter] = useState<
    "all" | "regressed" | "improved" | "added" | "removed"
  >("all");
  const [fnSearch, setFnSearch] = useState("");

  // Quick Session + cProfile Recorder state
  const [newSessionName, setNewSessionName] = useState("");
  const [recording, setRecording] = useState(false);
  const [recorderMsg, setRecorderMsg] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoadingInit(true);
    setError(null);
    try {
      const [sessList, compList] = await Promise.all([
        listSessions(50),
        listComparisons(50),
      ]);
      setSessions(sessList);
      setHistory(compList);
      if (sessList.length >= 2) {
        setBaselineId((prev) => prev || sessList[1].id);
        setComparisonId((prev) => prev || sessList[0].id);
      } else if (sessList.length === 1) {
        setBaselineId((prev) => prev || sessList[0].id);
      }
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load sessions and comparisons.",
      );
    } finally {
      setLoadingInit(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    if (!preselectedSessionId || sessions.length === 0) {
      return;
    }
    const exists = sessions.some((s) => s.id === preselectedSessionId);
    if (!exists) {
      return;
    }
    if (!baselineId || baselineId === preselectedSessionId) {
      setBaselineId(preselectedSessionId);
      const other = sessions.find((s) => s.id !== preselectedSessionId);
      if (other) setComparisonId(other.id);
    } else {
      setComparisonId(preselectedSessionId);
    }
    onConsumePreselectedSession?.();
  }, [preselectedSessionId, sessions, baselineId, onConsumePreselectedSession]);

  const handleRecordSampleSession = async () => {
    const label = newSessionName.trim() || `profile-session-${sessions.length + 1}`;
    setRecording(true);
    setError(null);
    setRecorderMsg(null);
    try {
      const created = await createSession({
        name: label,
        sample_interval_ms: 250,
        notes: "Captured via Differential Profiling dashboard",
      });
      await runCProfileCapture({
        duration_sec: 0.5,
        top_n: 30,
        session_id: created.id,
      });
      await stopSession(created.id);
      setNewSessionName("");
      setRecorderMsg(`Recorded session "${label}" with cProfile snapshot.`);
      const [sessList, compList] = await Promise.all([
        listSessions(50),
        listComparisons(50),
      ]);
      setSessions(sessList);
      setHistory(compList);
      if (!baselineId) {
        setBaselineId(created.id);
      } else {
        setComparisonId(created.id);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to record session.");
    } finally {
      setRecording(false);
    }
  };

  const handleCompare = async () => {
    if (!baselineId || !comparisonId) {
      setError("Please select both a baseline session and a comparison session.");
      return;
    }
    if (baselineId === comparisonId) {
      setError("Baseline and comparison sessions must be different.");
      return;
    }

    setComparing(true);
    setError(null);
    try {
      const payload = {
        name: comparisonName.trim() || undefined,
        baseline_session_id: baselineId,
        comparison_session_id: comparisonId,
        ...(showThresholds
          ? {
              thresholds: {
                exec_time_pct_warning: execWarnPct,
                exec_time_pct_critical: execCritPct,
                min_time_delta_ms: minDeltaMs,
                call_count_pct_warning: 25,
                call_count_pct_critical: 75,
                cpu_pct_warning: 15,
                cpu_pct_critical: 35,
                memory_pct_warning: 15,
                memory_pct_critical: 35,
                lag_ms_warning: 15,
                lag_ms_critical: 40,
              },
            }
          : {}),
      };
      const result = await createComparison(payload);
      setActiveResult(result);
      const updatedHistory = await listComparisons(50);
      setHistory(updatedHistory);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Comparison failed.");
    } finally {
      setComparing(false);
    }
  };

  const handleSelectHistory = async (id: string) => {
    setError(null);
    try {
      const res = await getComparison(id);
      setActiveResult(res);
      setBaselineId(res.baseline_session_id);
      setComparisonId(res.comparison_session_id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load comparison.");
    }
  };

  const filteredFunctions = useMemo(() => {
    if (!activeResult) {
      return [];
    }
    const q = fnSearch.trim().toLowerCase();
    return activeResult.function_comparisons.filter((fn) => {
      if (fnFilter !== "all" && fn.status !== fnFilter) {
        return false;
      }
      if (!q) {
        return true;
      }
      return (
        fn.function_name.toLowerCase().includes(q) ||
        fn.filename.toLowerCase().includes(q)
      );
    });
  }, [activeResult, fnFilter, fnSearch]);

  return (
    <main className="mx-auto max-w-[1600px] space-y-4 px-4 py-5 sm:px-6">
      {/* Top Controls & Session Recorder */}
      <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <div className="flex items-center gap-2">
              <GitCompare className="h-5 w-5 text-cyan-400" />
              <h2 className="text-base font-semibold text-slate-100">
                Differential Profiling &amp; Regression Detection
              </h2>
            </div>
            <p className="mt-0.5 text-xs text-slate-400">
              Compare stored profiling sessions, detect function execution regressions, and export
              standalone HTML reports.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={newSessionName}
              onChange={(e) => setNewSessionName(e.target.value)}
              placeholder="New session name..."
              className="w-44 rounded-lg border border-slate-800 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500/50 focus:outline-none"
            />
            <button
              type="button"
              onClick={handleRecordSampleSession}
              disabled={recording || !canMutate}
              title={
                !canMutate
                  ? "Viewer role is read-only and cannot record profiling sessions."
                  : undefined
              }
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/30 bg-emerald-500/15 px-3 py-1.5 text-xs font-medium text-emerald-300 transition hover:bg-emerald-500/25 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <PlusCircle className="h-3.5 w-3.5" />
              {recording ? "Recording (0.5s)..." : "Record Session + cProfile"}
            </button>
            <button
              type="button"
              onClick={() => void loadData()}
              disabled={loadingInit}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loadingInit ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>
        </div>

        {recorderMsg && (
          <div className="mt-3 rounded-lg border border-emerald-500/30 bg-emerald-950/30 px-3 py-2 text-xs text-emerald-200">
            {recorderMsg}
          </div>
        )}
        {error && (
          <div
            role="alert"
            className="mt-3 rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-200"
          >
            {error}
          </div>
        )}

        {/* Session Comparison Form */}
        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-12">
          <div className="md:col-span-4">
            <label className="mb-1 block text-[11px] font-medium text-slate-400">
              Baseline Session
            </label>
            <select
              aria-label="Baseline Session"
              value={baselineId}
              onChange={(e) => setBaselineId(e.target.value)}
              className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-200 focus:border-cyan-500/50 focus:outline-none"
            >
              <option value="">Select baseline session...</option>
              {sessions.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.status}, {s.metrics_count} metrics, {s.snapshots_count} snaps)
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-4">
            <label className="mb-1 block text-[11px] font-medium text-slate-400">
              Comparison Session
            </label>
            <select
              aria-label="Comparison Session"
              value={comparisonId}
              onChange={(e) => setComparisonId(e.target.value)}
              className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-200 focus:border-cyan-500/50 focus:outline-none"
            >
              <option value="">Select comparison session...</option>
              {sessions.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.status}, {s.metrics_count} metrics, {s.snapshots_count} snaps)
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-2">
            <label className="mb-1 block text-[11px] font-medium text-slate-400">
              Comparison Label
            </label>
            <input
              type="text"
              value={comparisonName}
              onChange={(e) => setComparisonName(e.target.value)}
              placeholder="Optional label..."
              className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500/50 focus:outline-none"
            />
          </div>

          <div className="flex items-end gap-2 md:col-span-2">
            <button
              type="button"
              onClick={handleCompare}
              disabled={comparing || !baselineId || !comparisonId || !canMutate}
              title={
                !canMutate
                  ? "Viewer role is read-only and cannot create new comparisons."
                  : undefined
              }
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/20 px-3 py-2 text-xs font-semibold text-cyan-200 transition hover:bg-cyan-500/30 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Play className="h-3.5 w-3.5" />
              {comparing ? "Analyzing..." : "Compare"}
            </button>
          </div>
        </div>

        {isViewer && (
          <div className="mt-3 rounded-lg border border-slate-700/80 bg-slate-950/70 px-3 py-2 text-[11px] text-slate-300">
            Read-only viewer role: recording sessions and creating new comparisons are disabled.
            Viewing accessible comparison history and downloading reports remain enabled.
          </div>
        )}

        <div className="mt-3">
          <button
            type="button"
            onClick={() => setShowThresholds((prev) => !prev)}
            className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-200"
          >
            <SlidersHorizontal className="h-3.5 w-3.5" />
            {showThresholds ? "Hide Threshold Overrides" : "Customize Regression Thresholds"}
          </button>

          {showThresholds && (
            <div className="mt-2.5 grid grid-cols-1 gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:grid-cols-3">
              <label className="text-xs text-slate-400">
                Warning Time %
                <input
                  type="number"
                  value={execWarnPct}
                  onChange={(e) => setExecWarnPct(Number(e.target.value))}
                  className="mt-1 w-full rounded border border-slate-800 bg-slate-900 px-2.5 py-1 font-mono text-slate-200"
                />
              </label>
              <label className="text-xs text-slate-400">
                Critical Time %
                <input
                  type="number"
                  value={execCritPct}
                  onChange={(e) => setExecCritPct(Number(e.target.value))}
                  className="mt-1 w-full rounded border border-slate-800 bg-slate-900 px-2.5 py-1 font-mono text-slate-200"
                />
              </label>
              <label className="text-xs text-slate-400">
                Min Delta Noise Floor (ms)
                <input
                  type="number"
                  step="0.5"
                  value={minDeltaMs}
                  onChange={(e) => setMinDeltaMs(Number(e.target.value))}
                  className="mt-1 w-full rounded border border-slate-800 bg-slate-900 px-2.5 py-1 font-mono text-slate-200"
                />
              </label>
            </div>
          )}
        </div>
      </section>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Comparison History Sidebar */}
        <aside className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4 lg:col-span-4 xl:col-span-3">
          <div className="mb-3 flex items-center gap-2">
            <History className="h-4 w-4 text-cyan-400" />
            <h3 className="text-sm font-semibold text-slate-100">Comparison History</h3>
          </div>
          {history.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-800 p-4 text-center text-xs text-slate-500">
              No comparisons saved yet. Select two sessions above to run your first differential
              analysis.
            </div>
          ) : (
            <div className="max-h-[540px] space-y-2 overflow-y-auto pr-1">
              {history.map((item) => {
                const isSelected = activeResult?.id === item.id;
                return (
                  <div
                    key={item.id}
                    className={`rounded-lg border p-2.5 transition ${
                      isSelected
                        ? "border-cyan-500/60 bg-cyan-500/10"
                        : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => void handleSelectHistory(item.id)}
                      className="w-full text-left"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-xs font-semibold text-slate-100">
                          {item.name}
                        </span>
                        <span
                          className={`shrink-0 rounded-full border px-2 py-0.5 font-mono text-[10px] ${severityBadge(item.overall_status)}`}
                        >
                          {item.overall_status}
                        </span>
                      </div>
                      <div className="mt-1 flex items-center justify-between font-mono text-[11px] text-slate-400">
                        <span>
                          -{item.regression_count} reg / +{item.improvement_count} imp
                        </span>
                        <span>{formatTimeShort(item.created_at)}</span>
                      </div>
                    </button>
                    <div className="mt-2 flex items-center justify-between border-t border-slate-800/80 pt-1.5 text-[11px]">
                      <span className="font-mono text-slate-500">
                        {item.compatibility_status}
                      </span>
                      <button
                        type="button"
                        disabled={downloadingId === item.id}
                        onClick={() => {
                          setDownloadingId(item.id);
                          setError(null);
                          void downloadComparisonReport(item.id)
                            .catch((err) => {
                              setError(
                                err instanceof ApiError
                                  ? err.message
                                  : "Failed to download HTML comparison report.",
                              );
                            })
                            .finally(() => setDownloadingId(null));
                        }}
                        className="inline-flex items-center gap-1 text-cyan-300 hover:text-cyan-200 disabled:opacity-50"
                      >
                        <Download className="h-3 w-3" />
                        {downloadingId === item.id ? "Downloading..." : "HTML Report"}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </aside>

        {/* Active Comparison Results Workspace */}
        <div className="space-y-4 lg:col-span-8 xl:col-span-9">
          {!activeResult ? (
            <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/50 p-10 text-center text-sm text-slate-400">
              Select a baseline and comparison session and click{" "}
              <span className="font-semibold text-cyan-300">Compare</span> (or choose an entry
              from Comparison History).
            </div>
          ) : (
            <>
              {/* Summary & Export Header */}
              <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-base font-semibold text-slate-100">
                        {activeResult.name}
                      </h3>
                      <span
                        className={`rounded-full border px-2.5 py-0.5 font-mono text-xs font-semibold ${severityBadge(activeResult.overall_status)}`}
                      >
                        {activeResult.overall_status.toUpperCase()}
                      </span>
                      <span className="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                        compatibility: {activeResult.compatibility_status}
                      </span>
                    </div>
                    <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-400">
                      <span>{activeResult.baseline_summary.session_name}</span>
                      <ArrowRight className="h-3 w-3" />
                      <span>{activeResult.comparison_summary.session_name}</span>
                      <span>· {activeResult.regression_count} regressions</span>
                      <span>· {activeResult.improvement_count} improvements</span>
                    </p>
                  </div>

                  <button
                    type="button"
                    disabled={downloadingId === activeResult.id}
                    onClick={() => {
                      setDownloadingId(activeResult.id);
                      setError(null);
                      void downloadComparisonReport(activeResult.id)
                        .catch((err) => {
                          setError(
                            err instanceof ApiError
                              ? err.message
                              : "Failed to download HTML comparison report.",
                          );
                        })
                        .finally(() => setDownloadingId(null));
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-3 py-1.5 text-xs font-medium text-cyan-200 hover:bg-cyan-500/25 disabled:opacity-50"
                  >
                    <Download className="h-3.5 w-3.5" />
                    {downloadingId === activeResult.id ? "Downloading..." : "Download HTML Report"}
                  </button>
                </div>

                {activeResult.compatibility_warnings.length > 0 && (
                  <div className="mt-3 rounded-lg border border-amber-500/30 bg-amber-950/20 p-3 text-xs text-amber-200">
                    <div className="flex items-center gap-1.5 font-semibold">
                      <AlertTriangle className="h-4 w-4 text-amber-400" />
                      Compatibility Notices
                    </div>
                    <ul className="mt-1 space-y-0.5 text-amber-200/80">
                      {activeResult.compatibility_warnings.map((w, i) => (
                        <li key={i}>• {w}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {/* Side-by-Side Session Metric Summary */}
                <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
                  {[
                    { label: "Baseline Session", data: activeResult.baseline_summary },
                    { label: "Comparison Session", data: activeResult.comparison_summary },
                  ].map(({ label, data }) => (
                    <div
                      key={label}
                      className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-slate-200">{label}</span>
                        <span className="font-mono text-slate-400">PID {data.target_pid}</span>
                      </div>
                      <div className="mt-2 grid grid-cols-2 gap-2 font-mono text-[11px] text-slate-300">
                        <div>Avg CPU: {data.avg_cpu_percent?.toFixed(2) ?? "—"}%</div>
                        <div>
                          Avg RSS: {formatBytes(data.avg_memory_rss_bytes)}
                        </div>
                        <div>Max Lag: {data.max_event_loop_lag_ms?.toFixed(2) ?? "—"} ms</div>
                        <div>
                          cProfile: {data.cprofile_snapshots} snaps (
                          {data.total_cprofile_time_ms?.toFixed(2) ?? "—"} ms)
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </section>

              {/* Session Metric Deltas Table */}
              <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
                <h3 className="mb-3 text-sm font-semibold text-slate-100">
                  Side-by-Side Session Resource &amp; Async Deltas
                </h3>
                <div className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-950/60">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-800 text-slate-400">
                      <tr>
                        <th className="px-3 py-2">Metric</th>
                        <th className="px-3 py-2">Status</th>
                        <th className="px-3 py-2 text-right">Baseline</th>
                        <th className="px-3 py-2 text-right">Comparison</th>
                        <th className="px-3 py-2 text-right">Abs Delta</th>
                        <th className="px-3 py-2 text-right">% Change</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/60 font-mono">
                      {activeResult.session_metric_deltas.map((d) => (
                        <tr key={d.metric_name} className="hover:bg-slate-900/60">
                          <td className="px-3 py-2 font-sans text-slate-200">{d.metric_name}</td>
                          <td className="px-3 py-2">
                            <span
                              className={`rounded-full border px-2 py-0.5 text-[10px] ${severityBadge(d.status)}`}
                            >
                              {d.status}
                            </span>
                          </td>
                          <td className="px-3 py-2 text-right text-slate-300">
                            {d.baseline_value !== null ? `${d.baseline_value.toFixed(2)} ${d.unit}` : "—"}
                          </td>
                          <td className="px-3 py-2 text-right text-slate-300">
                            {d.comparison_value !== null ? `${d.comparison_value.toFixed(2)} ${d.unit}` : "—"}
                          </td>
                          <td className="px-3 py-2 text-right text-slate-200">
                            {fmtSigned(d.absolute_change, ` ${d.unit}`)}
                          </td>
                          <td className="px-3 py-2 text-right text-slate-300">
                            {fmtSigned(d.percent_change, "%", 1)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>

              {/* Findings Panel */}
              <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
                <h3 className="mb-3 text-sm font-semibold text-slate-100">
                  Regression &amp; Improvement Findings ({activeResult.findings.length})
                </h3>
                {activeResult.findings.length === 0 ? (
                  <p className="text-xs text-slate-500">
                    No significant regressions or improvements detected under active thresholds.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {activeResult.findings.map((finding) => (
                      <div
                        key={finding.id}
                        className="flex flex-col gap-1.5 rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs sm:flex-row sm:items-center sm:justify-between"
                      >
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <span
                              className={`rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase ${severityBadge(finding.severity)}`}
                            >
                              {finding.severity}
                            </span>
                            <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                              {finding.category}
                            </span>
                            <span className="font-semibold text-slate-100">{finding.title}</span>
                          </div>
                          <p className="mt-1 text-slate-400">{finding.description}</p>
                        </div>
                        {finding.absolute_change !== null && (
                          <div className="shrink-0 font-mono text-right text-slate-200">
                            <div>{fmtSigned(finding.absolute_change, ` ${finding.unit ?? ""}`)}</div>
                            <div className="text-[11px] text-slate-400">
                              {fmtSigned(finding.percent_change, "%", 1)}
                            </div>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {/* Differential D3 Flamegraph */}
              <DifferentialFlamegraph
                tree={activeResult.differential_flamegraph}
                source={activeResult.flamegraph_source}
              />

              {/* Function-Level Comparison Table */}
              <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
                <div className="mb-3 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                  <h3 className="text-sm font-semibold text-slate-100">
                    Function-Level Execution Comparison
                  </h3>
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="relative">
                      <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
                      <input
                        type="text"
                        value={fnSearch}
                        onChange={(e) => setFnSearch(e.target.value)}
                        placeholder="Filter functions..."
                        className="w-40 rounded-lg border border-slate-800 bg-slate-950 py-1 pl-8 pr-2.5 text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500/50 focus:outline-none"
                      />
                    </div>
                    <div className="flex gap-1 text-[11px]">
                      {(["all", "regressed", "improved", "added", "removed"] as const).map(
                        (tab) => (
                          <button
                            key={tab}
                            type="button"
                            onClick={() => setFnFilter(tab)}
                            className={`rounded-md px-2 py-1 font-medium capitalize ${
                              fnFilter === tab
                                ? "bg-cyan-500/20 text-cyan-300"
                                : "bg-slate-950 text-slate-400 hover:text-slate-200"
                            }`}
                          >
                            {tab}
                          </button>
                        ),
                      )}
                    </div>
                  </div>
                </div>

                {!activeResult.function_comparison_available ? (
                  <div className="rounded-lg border border-dashed border-slate-800 p-6 text-center text-xs text-slate-400">
                    Function-level comparison is unavailable because at least one session lacks{" "}
                    <code className="text-slate-200">cProfile</code> snapshots.
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-950/60">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-slate-800 text-slate-400">
                        <tr>
                          <th className="px-3 py-2">Function</th>
                          <th className="px-3 py-2">Status</th>
                          <th className="px-3 py-2 text-right">Calls (B → C)</th>
                          <th className="px-3 py-2 text-right">Self Time (ms)</th>
                          <th className="px-3 py-2 text-right">Cum Time (ms)</th>
                          <th className="px-3 py-2 text-right">Delta / %</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/60 font-mono">
                        {filteredFunctions.length === 0 ? (
                          <tr>
                            <td colSpan={6} className="px-3 py-6 text-center font-sans text-slate-500">
                              No functions match the active filter.
                            </td>
                          </tr>
                        ) : (
                          filteredFunctions.map((fn, idx) => (
                            <tr
                              key={`${fn.filename}-${fn.lineno}-${fn.function_name}-${idx}`}
                              className="hover:bg-slate-900/60"
                            >
                              <td className="px-3 py-2">
                                <div className="text-slate-100">{fn.function_name}</div>
                                <div className="text-[11px] text-slate-500">
                                  {shortFilePath(fn.filename)}:{fn.lineno}
                                </div>
                              </td>
                              <td className="px-3 py-2">
                                <span
                                  className={`rounded-full border px-2 py-0.5 text-[10px] ${severityBadge(fn.status)}`}
                                >
                                  {fn.status}
                                </span>
                              </td>
                              <td className="px-3 py-2 text-right text-slate-300">
                                {fn.baseline_calls ?? 0} → {fn.comparison_calls ?? 0}
                              </td>
                              <td className="px-3 py-2 text-right text-slate-300">
                                {fn.baseline_self_time_ms?.toFixed(2) ?? "0.00"} →{" "}
                                {fn.comparison_self_time_ms?.toFixed(2) ?? "0.00"}
                              </td>
                              <td className="px-3 py-2 text-right text-slate-200">
                                {fn.baseline_cumulative_time_ms?.toFixed(2) ?? "0.00"} →{" "}
                                {fn.comparison_cumulative_time_ms?.toFixed(2) ?? "0.00"}
                              </td>
                              <td
                                className={`px-3 py-2 text-right ${
                                  (fn.cumulative_time_delta_ms ?? 0) > 0
                                    ? "text-rose-300"
                                    : (fn.cumulative_time_delta_ms ?? 0) < 0
                                      ? "text-emerald-300"
                                      : "text-slate-400"
                                }`}
                              >
                                {fmtSigned(fn.cumulative_time_delta_ms, " ms")} (
                                {fmtSigned(fn.cumulative_time_pct_change, "%", 1)})
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      </div>
    </main>
  );
}
