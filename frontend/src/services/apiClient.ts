import type {
  AsyncMetricsSnapshot,
  CapabilitiesResponse,
  ComparisonResultResponse,
  ComparisonSummaryResponse,
  CProfileRunResponse,
  HealthCheckResult,
  HealthResponse,
  IncidentDetailResponse,
  IncidentResponse,
  IncidentStatus,
  MetricRecord,
  ProcessMetadata,
  ProcessSummary,
  RegressionThresholds,
  SessionDetailResponse,
  SessionResponse,
  SnapshotResponse,
  WatchTargetResponse,
  WorkloadSimulationResponse,
} from "../types/telemetry";

const DEFAULT_API_BASE = "http://127.0.0.1:8000";

function trimTrailingSlash(url: string): string {
  return url.replace(/\/+$/, "");
}

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL as string | undefined;
  return trimTrailingSlash(configured && configured.trim() ? configured.trim() : DEFAULT_API_BASE);
}

export function getWsBaseUrl(): string {
  const configured = import.meta.env.VITE_WS_BASE_URL as string | undefined;
  if (configured && configured.trim()) {
    return trimTrailingSlash(configured.trim());
  }
  const apiUrl = getApiBaseUrl();
  if (apiUrl.startsWith("https://")) {
    return `wss://${apiUrl.slice("https://".length)}`;
  }
  if (apiUrl.startsWith("http://")) {
    return `ws://${apiUrl.slice("http://".length)}`;
  }
  return "ws://127.0.0.1:8000";
}

export function getDefaultWsIntervalMs(): number {
  const raw = Number(import.meta.env.VITE_WS_INTERVAL_MS);
  if (Number.isFinite(raw) && raw >= 500 && raw <= 10000) {
    return Math.round(raw);
  }
  return 2000;
}

export function buildWsMetricsUrl(pid?: number | null, intervalMs = 2000): string {
  const params = new URLSearchParams();
  if (pid !== undefined && pid !== null) {
    params.set("pid", String(pid));
  }
  params.set("interval_ms", String(intervalMs));
  return `${getWsBaseUrl()}/api/v1/ws/metrics?${params.toString()}`;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(
    message: string,
    status: number,
    code = "api_error",
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${getApiBaseUrl()}${path}`;
  const response = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    let code = "http_error";
    let details: Record<string, unknown> = {};
    try {
      const body = await response.json();
      if (body?.error) {
        message = body.error.message || message;
        code = body.error.code || code;
        details = body.error.details || {};
      }
    } catch {
      // Ignore non-JSON error bodies.
    }
    throw new ApiError(message, response.status, code, details);
  }

  return (await response.json()) as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/v1/health");
}

export function fetchCapabilities(): Promise<CapabilitiesResponse> {
  return requestJson<CapabilitiesResponse>("/api/v1/capabilities");
}

export function fetchProcesses(limit = 100): Promise<ProcessSummary[]> {
  return requestJson<ProcessSummary[]>(
    `/api/v1/processes?limit=${encodeURIComponent(limit)}&include_inaccessible=true`,
  );
}

export function fetchProcessMetadata(pid: number): Promise<ProcessMetadata> {
  return requestJson<ProcessMetadata>(`/api/v1/processes/${encodeURIComponent(pid)}`);
}

export function updateAsyncProfilerConfig(config: {
  lag_threshold_ms?: number;
  probe_interval_ms?: number;
}): Promise<AsyncMetricsSnapshot> {
  return requestJson<AsyncMetricsSnapshot>("/api/v1/profiler/async/config", {
    method: "POST",
    body: JSON.stringify(config),
  });
}

export function simulateAsyncWorkload(payload: {
  non_blocking_tasks: number;
  non_blocking_duration_ms: number;
  blocking_tasks: number;
  blocking_duration_ms: number;
  raise_sample_exception: boolean;
}): Promise<WorkloadSimulationResponse> {
  return requestJson<WorkloadSimulationResponse>("/api/v1/profiler/async/simulate", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function runCProfileCapture(payload: {
  duration_sec: number;
  top_n: number;
  session_id?: string | null;
}): Promise<CProfileRunResponse> {
  return requestJson<CProfileRunResponse>("/api/v1/profiler/cprofile", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listSessions(limit = 50): Promise<SessionResponse[]> {
  return requestJson<SessionResponse[]>(`/api/v1/sessions?limit=${encodeURIComponent(limit)}`);
}

export function createSession(payload: {
  name: string;
  target_pid?: number | null;
  sample_interval_ms?: number;
  notes?: string | null;
}): Promise<SessionResponse> {
  return requestJson<SessionResponse>("/api/v1/sessions", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function stopSession(sessionId: string): Promise<SessionResponse> {
  return requestJson<SessionResponse>(`/api/v1/sessions/${encodeURIComponent(sessionId)}/stop`, {
    method: "POST",
  });
}

export function getSessionDetail(
  sessionId: string,
  metricsLimit = 100,
  snapshotsLimit = 25,
): Promise<SessionDetailResponse> {
  return requestJson<SessionDetailResponse>(
    `/api/v1/sessions/${encodeURIComponent(sessionId)}?metrics_limit=${encodeURIComponent(metricsLimit)}&snapshots_limit=${encodeURIComponent(snapshotsLimit)}`,
  );
}

export function listSessionMetrics(
  sessionId: string,
  metricType?: "resource" | "async" | "thread",
  limit = 200,
): Promise<MetricRecord[]> {
  const query = new URLSearchParams({ limit: String(limit) });
  if (metricType) query.set("metric_type", metricType);
  return requestJson<MetricRecord[]>(
    `/api/v1/sessions/${encodeURIComponent(sessionId)}/metrics?${query.toString()}`,
  );
}

export function createSnapshot(payload: {
  session_id?: string | null;
  label?: string;
  include_thread_dumps?: boolean;
  include_async_tasks?: boolean;
  include_resources?: boolean;
}): Promise<SnapshotResponse> {
  return requestJson<SnapshotResponse>("/api/v1/snapshots", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listSnapshots(params?: {
  session_id?: string;
  snapshot_type?: string;
  limit?: number;
}): Promise<SnapshotResponse[]> {
  const query = new URLSearchParams({ limit: String(params?.limit ?? 50) });
  if (params?.session_id) query.set("session_id", params.session_id);
  if (params?.snapshot_type) query.set("snapshot_type", params.snapshot_type);
  return requestJson<SnapshotResponse[]>(`/api/v1/snapshots?${query.toString()}`);
}

export function getSnapshot(snapshotId: string): Promise<SnapshotResponse> {
  return requestJson<SnapshotResponse>(`/api/v1/snapshots/${encodeURIComponent(snapshotId)}`);
}

export function listComparisons(limit = 50): Promise<ComparisonSummaryResponse[]> {
  return requestJson<ComparisonSummaryResponse[]>(
    `/api/v1/comparisons?limit=${encodeURIComponent(limit)}`,
  );
}

export function createComparison(payload: {
  name?: string;
  baseline_session_id: string;
  comparison_session_id: string;
  thresholds?: RegressionThresholds;
}): Promise<ComparisonResultResponse> {
  return requestJson<ComparisonResultResponse>("/api/v1/comparisons", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getComparison(comparisonId: string): Promise<ComparisonResultResponse> {
  return requestJson<ComparisonResultResponse>(
    `/api/v1/comparisons/${encodeURIComponent(comparisonId)}`,
  );
}

export function getComparisonReportUrl(comparisonId: string): string {
  return `${getApiBaseUrl()}/api/v1/comparisons/${encodeURIComponent(comparisonId)}/report`;
}

export function listWatchTargets(): Promise<WatchTargetResponse[]> {
  return requestJson<WatchTargetResponse[]>("/api/v1/incidents/targets");
}

export function createWatchTarget(payload: {
  name: string;
  pid?: number | null;
  health_url?: string | null;
  check_interval_ms?: number;
  timeout_ms?: number;
  cooldown_sec?: number;
  failure_threshold?: number;
  check_event_loop?: boolean;
  enabled?: boolean;
}): Promise<WatchTargetResponse> {
  return requestJson<WatchTargetResponse>("/api/v1/incidents/targets", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteWatchTarget(targetId: string): Promise<void> {
  return fetch(`${getApiBaseUrl()}/api/v1/incidents/targets/${encodeURIComponent(targetId)}`, {
    method: "DELETE",
  }).then((res) => {
    if (!res.ok) {
      throw new ApiError(`Failed to delete target (${res.status})`, res.status);
    }
  });
}

export function checkWatchTargetNow(targetId: string): Promise<HealthCheckResult> {
  return requestJson<HealthCheckResult>(
    `/api/v1/incidents/targets/${encodeURIComponent(targetId)}/check`,
    { method: "POST" },
  );
}

export function listIncidents(params?: {
  status?: IncidentStatus;
  search?: string;
  limit?: number;
}): Promise<IncidentResponse[]> {
  const query = new URLSearchParams();
  if (params?.status) query.set("status", params.status);
  if (params?.search) query.set("search", params.search);
  query.set("limit", String(params?.limit ?? 50));
  return requestJson<IncidentResponse[]>(`/api/v1/incidents?${query.toString()}`);
}

export function getIncidentDetail(incidentId: string): Promise<IncidentDetailResponse> {
  return requestJson<IncidentDetailResponse>(
    `/api/v1/incidents/${encodeURIComponent(incidentId)}`,
  );
}

export function updateIncidentStatus(
  incidentId: string,
  payload: { status: IncidentStatus; note?: string },
): Promise<IncidentResponse> {
  return requestJson<IncidentResponse>(
    `/api/v1/incidents/${encodeURIComponent(incidentId)}/status`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function getSnapshotExportUrl(
  snapshotId: string,
  format: "json" | "html",
): string {
  return `${getApiBaseUrl()}/api/v1/snapshots/${encodeURIComponent(snapshotId)}/export?format=${format}`;
}

export function getSessionExportUrl(
  sessionId: string,
  format: "json" | "html",
): string {
  return `${getApiBaseUrl()}/api/v1/sessions/${encodeURIComponent(sessionId)}/export?format=${format}`;
}
