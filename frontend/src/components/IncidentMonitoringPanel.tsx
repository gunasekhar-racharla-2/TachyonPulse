import {
  Activity,
  AlertOctagon,
  CheckCircle2,
  Download,
  Play,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import {
  ApiError,
  checkWatchTargetNow,
  createWatchTarget,
  deleteWatchTarget,
  downloadSnapshotReport,
  getIncidentDetail,
  listIncidents,
  listWatchTargets,
  updateIncidentStatus,
} from "../services/apiClient";
import type {
  IncidentDetailResponse,
  IncidentResponse,
  IncidentStatus,
  ProcessSummary,
  WatchTargetResponse,
} from "../types/telemetry";
import { formatBytes, formatMs, formatTimeShort, shortFilePath } from "../utils/formatters";

interface IncidentMonitoringPanelProps {
  liveIncidents?: IncidentResponse[];
  defaultPid?: number | null;
  processes?: ProcessSummary[];
}

function statusPillClass(status: string): string {
  if (status === "detected" || status === "unresponsive" || status === "crashed") {
    return "border-rose-500/40 bg-rose-500/15 text-rose-300";
  }
  if (status === "investigating" || status === "degraded" || status === "network_error") {
    return "border-amber-500/40 bg-amber-500/15 text-amber-300";
  }
  if (status === "recovered" || status === "healthy") {
    return "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
  }
  return "border-slate-700 bg-slate-800 text-slate-300";
}

function severityBadgeClass(severity: string): string {
  if (severity === "critical") {
    return "border-rose-500/40 bg-rose-500/20 text-rose-200";
  }
  if (severity === "warning") {
    return "border-amber-500/40 bg-amber-500/20 text-amber-200";
  }
  return "border-slate-700 bg-slate-800 text-slate-300";
}

export function IncidentMonitoringPanel({
  liveIncidents = [],
  defaultPid = null,
  processes = [],
}: IncidentMonitoringPanelProps) {
  const { canMutate, isViewer } = useAuth();
  const [targets, setTargets] = useState<WatchTargetResponse[]>([]);
  const [incidents, setIncidents] = useState<IncidentResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [downloadingFormat, setDownloadingFormat] = useState<"json" | "html" | null>(null);

  const [statusFilter, setStatusFilter] = useState<"all" | IncidentStatus>("all");
  const [search, setSearch] = useState("");
  const [selectedDetail, setSelectedDetail] = useState<IncidentDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  // Add watch target form state
  const [targetName, setTargetName] = useState("");
  const [targetPid, setTargetPid] = useState(defaultPid ? String(defaultPid) : "");
  const [targetUrl, setTargetUrl] = useState("");
  const [timeoutMs, setTimeoutMs] = useState(1000);
  const [cooldownSec, setCooldownSec] = useState(30);
  const [checkingTargetId, setCheckingTargetId] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [tList, iList] = await Promise.all([
        listWatchTargets(),
        listIncidents({ limit: 100 }),
      ]);
      setTargets(tList);
      setIncidents(iList);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load watch targets and incidents.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  // Merge live WebSocket incident updates into incident history without overwriting full list.
  const mergedIncidents = useMemo(() => {
    const byId = new Map<string, IncidentResponse>();
    for (const item of incidents) {
      byId.set(item.id, item);
    }
    for (const item of liveIncidents) {
      byId.set(item.id, item);
    }
    return Array.from(byId.values()).sort(
      (a, b) => new Date(b.detected_at).getTime() - new Date(a.detected_at).getTime(),
    );
  }, [incidents, liveIncidents]);

  const filteredIncidents = useMemo(() => {
    const q = search.trim().toLowerCase();
    return mergedIncidents.filter((inc) => {
      if (statusFilter !== "all" && inc.status !== statusFilter) {
        return false;
      }
      if (!q) {
        return true;
      }
      return (
        inc.target_name.toLowerCase().includes(q) ||
        inc.detection_reason.toLowerCase().includes(q) ||
        inc.failure_kind.toLowerCase().includes(q) ||
        String(inc.pid ?? "").includes(q)
      );
    });
  }, [mergedIncidents, statusFilter, search]);

  const handleAddTarget = async () => {
    const name = targetName.trim() || `watch-target-${targets.length + 1}`;
    const parsedPid = targetPid.trim() ? Number(targetPid.trim()) : null;
    const trimmedUrl = targetUrl.trim() || null;

    if (parsedPid !== null && (!Number.isInteger(parsedPid) || parsedPid <= 0)) {
      setError("PID must be a positive integer.");
      return;
    }
    if (parsedPid === null && !trimmedUrl) {
      setError("Provide either a target PID or a health check URL.");
      return;
    }

    setError(null);
    setActionMessage(null);
    try {
      const created = await createWatchTarget({
        name,
        pid: parsedPid,
        health_url: trimmedUrl,
        timeout_ms: timeoutMs,
        cooldown_sec: cooldownSec,
        check_event_loop: true,
        enabled: true,
      });
      setTargets((prev) => [...prev, created]);
      setTargetName("");
      setTargetUrl("");
      setActionMessage(`Registered watch target "${created.name}".`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to register watch target.");
    }
  };

  const handleRunCheck = async (targetId: string) => {
    setCheckingTargetId(targetId);
    setError(null);
    setActionMessage(null);
    try {
      const res = await checkWatchTargetNow(targetId);
      setActionMessage(
        `${res.healthy ? "Healthy" : `Alert (${res.failure_kind})`}: ${res.reason}`,
      );
      await loadAll();
      if (res.incident_id) {
        await handleSelectIncident(res.incident_id);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Health check failed.");
    } finally {
      setCheckingTargetId(null);
    }
  };

  const handleDeleteTarget = async (targetId: string) => {
    setError(null);
    try {
      await deleteWatchTarget(targetId);
      setTargets((prev) => prev.filter((t) => t.id !== targetId));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to remove watch target.");
    }
  };

  const handleSelectIncident = async (incidentId: string) => {
    setDetailLoading(true);
    setError(null);
    try {
      const detail = await getIncidentDetail(incidentId);
      setSelectedDetail(detail);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load incident snapshot.");
    } finally {
      setDetailLoading(false);
    }
  };

  const handleStatusChange = async (incidentId: string, nextStatus: IncidentStatus) => {
    setError(null);
    try {
      await updateIncidentStatus(incidentId, {
        status: nextStatus,
        note: `Updated to ${nextStatus} from dashboard.`,
      });
      await loadAll();
      if (selectedDetail?.incident.id === incidentId) {
        await handleSelectIncident(incidentId);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update incident status.");
    }
  };

  const snapshotPayload = selectedDetail?.snapshot?.payload ?? {};
  const unavailableCaps = (snapshotPayload.unavailable_capabilities ?? {}) as Record<string, string>;
  const resourcesBlock = snapshotPayload.resources as
    | {
        process?: {
          cpu_percent?: number;
          memory_rss_bytes?: number;
          num_threads?: number;
        };
        system?: { cpu_percent?: number; memory_percent?: number };
      }
    | undefined;
  const asyncBlock = snapshotPayload.async as
    | {
        current_lag_ms?: number;
        active_task_count?: number;
        tasks?: Array<{
          task_id: string;
          name: string;
          coro_name: string;
          state: string;
          observed_duration_ms: number;
          exception_type?: string | null;
        }>;
      }
    | undefined;
  const threadsBlock = snapshotPayload.threads as
    | {
        active_thread_count?: number;
        thread_dumps?: Array<{
          ident: number;
          name: string;
          daemon: boolean;
          frames: Array<{
            filename: string;
            lineno: number;
            function: string;
            code_line?: string | null;
          }>;
        }>;
      }
    | undefined;

  return (
    <div className="space-y-4">
      {/* Watch Targets & Health Check Configuration */}
      <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2">
              <AlertOctagon className="h-4 w-4 text-rose-400" />
              <h2 className="text-sm font-semibold text-slate-100">
                Hung Process Watchdog &amp; Health Targets
              </h2>
            </div>
            <p className="mt-0.5 text-xs text-slate-400">
              Monitor local or external endpoints with timeout thresholds and cooldown-guarded
              diagnostic snapshots.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void loadAll()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>

        {processes.some((p) => p.accessible) && (
          <div className="mb-2.5 flex flex-wrap items-center gap-2 text-xs">
            <label htmlFor="watchdog-process-quickpick" className="text-slate-400">
              Quick-Pick Python Process:
            </label>
            <select
              id="watchdog-process-quickpick"
              aria-label="Quick-Pick Python Process"
              defaultValue=""
              onChange={(e) => {
                const picked = processes.find((p) => String(p.pid) === e.target.value);
                if (!picked) return;
                setTargetPid(String(picked.pid));
                if (!targetName.trim()) {
                  setTargetName(
                    picked.is_current_process
                      ? `local-server-${picked.pid}`
                      : `${picked.name.replace(/\.exe$/i, "")}-${picked.pid}`,
                  );
                }
              }}
              className="max-w-md rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1 text-xs text-slate-200 focus:border-cyan-500/50 focus:outline-none"
            >
              <option value="">Select discovered PID to pre-fill...</option>
              {processes
                .filter((p) => p.accessible)
                .map((p) => (
                  <option key={p.pid} value={p.pid}>
                    PID {p.pid} — {p.name}
                    {p.is_current_process ? " (IN-PROCESS)" : ""}
                    {p.cmdline_preview ? ` · ${p.cmdline_preview.slice(0, 48)}` : ""}
                  </option>
                ))}
            </select>
          </div>
        )}

        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-6">
          <input
            type="text"
            value={targetName}
            onChange={(e) => setTargetName(e.target.value)}
            placeholder="Target name..."
            className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500/50 focus:outline-none"
          />
          <input
            type="text"
            value={targetPid}
            onChange={(e) => setTargetPid(e.target.value)}
            placeholder="PID (optional)"
            className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-1.5 font-mono text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500/50 focus:outline-none"
          />
          <input
            type="text"
            value={targetUrl}
            onChange={(e) => setTargetUrl(e.target.value)}
            placeholder="http://127.0.0.1:8000/health"
            className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-1.5 font-mono text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500/50 focus:outline-none lg:col-span-2"
          />
          <div className="flex items-center gap-1.5">
            <input
              type="number"
              min={25}
              max={30000}
              value={timeoutMs}
              onChange={(e) => setTimeoutMs(Number(e.target.value))}
              aria-label="Timeout ms"
              title="Timeout threshold (ms)"
              className="w-1/2 rounded-lg border border-slate-800 bg-slate-950 px-2 py-1.5 font-mono text-xs text-slate-200"
            />
            <input
              type="number"
              min={1}
              max={3600}
              value={cooldownSec}
              onChange={(e) => setCooldownSec(Number(e.target.value))}
              aria-label="Cooldown sec"
              title="Snapshot cooldown (sec)"
              className="w-1/2 rounded-lg border border-slate-800 bg-slate-950 px-2 py-1.5 font-mono text-xs text-slate-200"
            />
          </div>
          <button
            type="button"
            onClick={handleAddTarget}
            disabled={!canMutate}
            title={
              !canMutate ? "Viewer role is read-only and cannot register watch targets." : undefined
            }
            className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/20 px-3 py-1.5 text-xs font-medium text-cyan-200 hover:bg-cyan-500/30 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Plus className="h-3.5 w-3.5" />
            Add Watch Target
          </button>
        </div>

        {isViewer && (
          <div className="mt-3 rounded-lg border border-slate-700/80 bg-slate-950/70 px-3 py-2 text-[11px] text-slate-300">
            Read-only viewer role: registering, running, deleting targets, and changing incident
            states are disabled. Exporting accessible snapshots remains available.
          </div>
        )}

        {actionMessage && (
          <div className="mt-3 rounded-lg border border-cyan-500/30 bg-cyan-950/30 px-3 py-2 text-xs text-cyan-200">
            {actionMessage}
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

        {targets.length > 0 && (
          <div className="mt-3 grid grid-cols-1 gap-2 md:grid-cols-2">
            {targets.map((t) => (
              <div
                key={t.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-2 text-xs"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-slate-100">{t.name}</span>
                    <span
                      className={`rounded-full border px-2 py-0.5 font-mono text-[10px] ${statusPillClass(t.last_status)}`}
                    >
                      {t.last_status}
                    </span>
                    {t.pid !== null && (
                      <span className="font-mono text-[11px] text-slate-400">PID {t.pid}</span>
                    )}
                  </div>
                  <p className="mt-0.5 truncate font-mono text-[11px] text-slate-500">
                    {t.health_url ?? "in-process loop watchdog"} · timeout {t.timeout_ms}ms ·
                    cooldown {t.cooldown_sec}s
                  </p>
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => void handleRunCheck(t.id)}
                    disabled={!canMutate || checkingTargetId === t.id}
                    className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-200 hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <Play className="h-3 w-3" />
                    {checkingTargetId === t.id ? "Checking..." : "Check Now"}
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDeleteTarget(t.id)}
                    disabled={!canMutate}
                    aria-label={`Remove ${t.name}`}
                    className="rounded border border-slate-800 p-1 text-slate-400 hover:border-rose-500/40 hover:text-rose-300 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Incident List & Snapshot Detail Grid */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4 xl:col-span-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-100">
              Incidents ({filteredIncidents.length})
            </h3>
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search target, PID, reason..."
                className="w-44 rounded-lg border border-slate-800 bg-slate-950 py-1 pl-8 pr-2.5 text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500/50 focus:outline-none"
              />
            </div>
          </div>

          <div className="mb-3 flex flex-wrap gap-1 text-[11px]">
            {(["all", "detected", "investigating", "recovered"] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setStatusFilter(tab)}
                className={`rounded-md px-2.5 py-1 font-medium capitalize ${
                  statusFilter === tab
                    ? "bg-cyan-500/20 text-cyan-300"
                    : "bg-slate-950 text-slate-400 hover:text-slate-200"
                }`}
              >
                {tab}
              </button>
            ))}
          </div>

          {filteredIncidents.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-800 p-6 text-center text-xs text-slate-500">
              No incidents match the active filter.
            </div>
          ) : (
            <div className="max-h-[480px] space-y-2 overflow-y-auto pr-1">
              {filteredIncidents.map((inc) => {
                const isSelected = selectedDetail?.incident.id === inc.id;
                return (
                  <button
                    key={inc.id}
                    type="button"
                    onClick={() => void handleSelectIncident(inc.id)}
                    className={`w-full rounded-lg border p-3 text-left transition ${
                      isSelected
                        ? "border-cyan-500/60 bg-cyan-500/10"
                        : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <span
                          className={`rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase ${severityBadgeClass(inc.severity)}`}
                        >
                          {inc.severity}
                        </span>
                        <span
                          className={`rounded-full border px-2 py-0.5 font-mono text-[10px] ${statusPillClass(inc.status)}`}
                        >
                          {inc.status}
                        </span>
                        <span className="text-xs font-semibold text-slate-100">
                          {inc.target_name}
                        </span>
                      </div>
                      <span className="font-mono text-[11px] text-slate-400">
                        {formatTimeShort(inc.detected_at)}
                      </span>
                    </div>

                    <p className="mt-1.5 line-clamp-2 text-xs text-slate-300">
                      {inc.detection_reason}
                    </p>

                    <div className="mt-1.5 flex flex-wrap gap-x-3 font-mono text-[11px] text-slate-500">
                      <span>PID: {inc.pid ?? "—"}</span>
                      <span>Kind: {inc.failure_kind}</span>
                      <span>Hits: {inc.occurrence_count}</span>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        {/* Snapshot Detail Viewer */}
        <section className="rounded-xl border border-slate-800/90 bg-slate-900/75 p-4 xl:col-span-7">
          {detailLoading ? (
            <div className="h-64 animate-pulse rounded-lg bg-slate-800/40" />
          ) : !selectedDetail ? (
            <div className="flex h-64 items-center justify-center rounded-lg border border-dashed border-slate-800 text-xs text-slate-500">
              Select an incident on the left to inspect its automated diagnostic snapshot, thread
              dumps, and export reports.
            </div>
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800 pb-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-semibold text-slate-100">
                      {selectedDetail.incident.target_name}
                    </h3>
                    <span
                      className={`rounded-full border px-2 py-0.5 font-mono text-[10px] ${statusPillClass(selectedDetail.incident.status)}`}
                    >
                      {selectedDetail.incident.status}
                    </span>
                    <span className="font-mono text-xs text-slate-400">
                      PID {selectedDetail.incident.pid ?? "—"}
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-slate-300">
                    {selectedDetail.incident.detection_reason}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  {canMutate && selectedDetail.incident.status !== "recovered" && (
                    <button
                      type="button"
                      onClick={() =>
                        void handleStatusChange(selectedDetail.incident.id, "recovered")
                      }
                      className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/30 bg-emerald-500/15 px-2.5 py-1 text-xs text-emerald-300 hover:bg-emerald-500/25"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Mark Recovered
                    </button>
                  )}
                  {selectedDetail.snapshot && (
                    <>
                      <button
                        type="button"
                        disabled={downloadingFormat !== null}
                        onClick={() => {
                          const snapId = selectedDetail.snapshot?.id;
                          if (!snapId) return;
                          setDownloadingFormat("json");
                          setError(null);
                          void downloadSnapshotReport(snapId, "json")
                            .catch((err) => {
                              setError(
                                err instanceof ApiError
                                  ? err.message
                                  : "Failed to download JSON snapshot.",
                              );
                            })
                            .finally(() => setDownloadingFormat(null));
                        }}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-700 disabled:opacity-50"
                      >
                        <Download className="h-3.5 w-3.5" />
                        {downloadingFormat === "json" ? "Exporting..." : "JSON"}
                      </button>
                      <button
                        type="button"
                        disabled={downloadingFormat !== null}
                        onClick={() => {
                          const snapId = selectedDetail.snapshot?.id;
                          if (!snapId) return;
                          setDownloadingFormat("html");
                          setError(null);
                          void downloadSnapshotReport(snapId, "html")
                            .catch((err) => {
                              setError(
                                err instanceof ApiError
                                  ? err.message
                                  : "Failed to download HTML snapshot report.",
                              );
                            })
                            .finally(() => setDownloadingFormat(null));
                        }}
                        className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-2.5 py-1 text-xs text-cyan-200 hover:bg-cyan-500/25 disabled:opacity-50"
                      >
                        <Download className="h-3.5 w-3.5" />
                        {downloadingFormat === "html" ? "Exporting..." : "HTML Report"}
                      </button>
                    </>
                  )}
                </div>
              </div>

              {Object.keys(unavailableCaps).length > 0 && (
                <div className="rounded-lg border border-amber-500/30 bg-amber-950/20 p-3 text-xs text-amber-200">
                  <div className="flex items-center gap-1.5 font-semibold">
                    <ShieldAlert className="h-4 w-4 text-amber-400" />
                    Capability Limitations for Target Process
                  </div>
                  <ul className="mt-1 space-y-0.5 text-amber-200/80">
                    {Object.entries(unavailableCaps).map(([key, msg]) => (
                      <li key={key}>
                        <span className="font-mono font-semibold">{key}:</span> {msg}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {!selectedDetail.snapshot ? (
                <div className="rounded-lg border border-dashed border-slate-800 p-4 text-xs text-slate-400">
                  No new snapshot was attached to this incident (suppressed by cooldown guard).
                </div>
              ) : (
                <>
                  {resourcesBlock?.process && (
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                      <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 text-xs">
                        <div className="text-slate-400">Process CPU</div>
                        <div className="mt-1 font-mono font-semibold text-slate-100">
                          {resourcesBlock.process.cpu_percent?.toFixed(1) ?? "—"}%
                        </div>
                      </div>
                      <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 text-xs">
                        <div className="text-slate-400">Process RSS</div>
                        <div className="mt-1 font-mono font-semibold text-slate-100">
                          {formatBytes(resourcesBlock.process.memory_rss_bytes)}
                        </div>
                      </div>
                      <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 text-xs">
                        <div className="text-slate-400">OS Threads</div>
                        <div className="mt-1 font-mono font-semibold text-slate-100">
                          {resourcesBlock.process.num_threads ?? "—"}
                        </div>
                      </div>
                      <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 text-xs">
                        <div className="text-slate-400">Loop Lag</div>
                        <div className="mt-1 font-mono font-semibold text-slate-100">
                          {formatMs(asyncBlock?.current_lag_ms)}
                        </div>
                      </div>
                    </div>
                  )}

                  {threadsBlock?.thread_dumps && threadsBlock.thread_dumps.length > 0 && (
                    <div>
                      <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-slate-200">
                        <Activity className="h-3.5 w-3.5 text-emerald-400" />
                        Captured Thread Dumps ({threadsBlock.thread_dumps.length})
                      </h4>
                      <div className="max-h-60 space-y-2 overflow-y-auto pr-1">
                        {threadsBlock.thread_dumps.map((dump) => (
                          <div
                            key={dump.ident}
                            className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 text-xs"
                          >
                            <div className="font-mono font-semibold text-slate-200">
                              {dump.name}{" "}
                              <span className="text-slate-400">(ident:{dump.ident})</span>
                            </div>
                            <ol className="mt-1.5 space-y-1 font-mono text-[11px] text-slate-300">
                              {dump.frames.map((f, idx) => (
                                <li key={`${f.filename}-${f.lineno}-${idx}`}>
                                  <span className="text-cyan-300">{f.function}()</span> ·{" "}
                                  <span className="text-slate-400">
                                    {shortFilePath(f.filename)}:{f.lineno}
                                  </span>
                                </li>
                              ))}
                            </ol>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {asyncBlock?.tasks && asyncBlock.tasks.length > 0 && (
                    <div>
                      <h4 className="mb-2 text-xs font-semibold text-slate-200">
                        Captured Coroutine States ({asyncBlock.tasks.length})
                      </h4>
                      <div className="max-h-44 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950/60">
                        <table className="w-full text-left font-mono text-[11px]">
                          <thead className="border-b border-slate-800 text-slate-400">
                            <tr>
                              <th className="px-2.5 py-1.5">Task</th>
                              <th className="px-2.5 py-1.5">Coroutine</th>
                              <th className="px-2.5 py-1.5">State</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-800/60">
                            {asyncBlock.tasks.slice(0, 20).map((t) => (
                              <tr key={t.task_id}>
                                <td className="px-2.5 py-1 text-slate-200">{t.name}</td>
                                <td className="px-2.5 py-1 text-slate-400">{t.coro_name}</td>
                                <td className="px-2.5 py-1 text-slate-300">{t.state}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
