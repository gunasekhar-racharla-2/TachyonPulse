import type {
  ApiKeyCreatedResponse,
  ApiKeyResponse,
  LegacyClaimResponse,
  LegacySummaryResponse,
  LogoutResponse,
  TokenResponse,
  UserResponse,
  UserRole,
  WsTicketResponse,
} from "../types/auth";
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
import { getInMemoryAuthToken, notifyUnauthorizedSession } from "./authTokenStore";

const DEFAULT_API_BASE = "http://127.0.0.1:8000";
const DEFAULT_REQUEST_TIMEOUT_MS = 20000;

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

export function buildWsMetricsUrl(
  pid?: number | null,
  intervalMs = 2000,
  ticket?: string | null,
): string {
  const params = new URLSearchParams();
  if (ticket && ticket.trim()) {
    params.set("ticket", ticket.trim());
  }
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

interface RequestOptions {
  skipAuth?: boolean;
  timeoutMs?: number;
}

async function parseErrorResponse(response: Response): Promise<ApiError> {
  let message = `Request failed (${response.status})`;
  let code = "http_error";
  let details: Record<string, unknown> = {};
  try {
    const body = await response.json();
    if (body?.error) {
      message = body.error.message || message;
      code = body.error.code || code;
      details = body.error.details || {};
    } else if (typeof body?.detail === "string" && body.detail.trim()) {
      message = body.detail;
    }
  } catch {
    // Ignore non-JSON error payloads safely.
  }
  if (response.status === 403 && !message.toLowerCase().includes("permission")) {
    message = `Permission denied: ${message}`;
  }
  return new ApiError(message, response.status, code, details);
}

function createAbortSignalWithTimeout(
  timeoutMs: number,
  externalSignal?: AbortSignal | null,
): { signal: AbortSignal; cleanup: () => void } {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);

  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }

  return {
    signal: controller.signal,
    cleanup: () => {
      window.clearTimeout(timer);
      externalSignal?.removeEventListener("abort", onExternalAbort);
    },
  };
}

async function performAuthorizedFetch(
  path: string,
  init?: RequestInit,
  options: RequestOptions = {},
): Promise<Response> {
  const { skipAuth = false, timeoutMs = DEFAULT_REQUEST_TIMEOUT_MS } = options;
  const token = skipAuth ? null : getInMemoryAuthToken();

  const headers = new Headers(init?.headers);
  if (!headers.has("Content-Type") && init?.body !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const { signal, cleanup } = createAbortSignalWithTimeout(timeoutMs, init?.signal);
  try {
    const response = await fetch(`${getApiBaseUrl()}${path}`, {
      ...init,
      headers,
      signal,
    });

    if (!response.ok) {
      const apiErr = await parseErrorResponse(response);
      if (response.status === 401 && !skipAuth && token) {
        notifyUnauthorizedSession(
          apiErr.message || "Your authentication session has expired or was revoked.",
        );
      }
      throw apiErr;
    }

    return response;
  } finally {
    cleanup();
  }
}

async function requestJson<T>(
  path: string,
  init?: RequestInit,
  options: RequestOptions = {},
): Promise<T> {
  const response = await performAuthorizedFetch(path, init, options);
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

function extractFilenameFromDisposition(
  headerValue: string | null,
  fallbackName: string,
): string {
  if (!headerValue) {
    return fallbackName;
  }
  const match = headerValue.match(/filename="?([^";]+)"?/i);
  if (!match || !match[1]) {
    return fallbackName;
  }
  const sanitized = match[1].replace(/[\\/:*?"<>|\r\n]/g, "_").trim();
  return sanitized || fallbackName;
}

export async function downloadAuthenticatedReport(
  path: string,
  fallbackFilename: string,
): Promise<void> {
  const response = await performAuthorizedFetch(
    path,
    { method: "GET" },
    { timeoutMs: 30000 },
  );
  const blob = await response.blob();
  const filename = extractFilenameFromDisposition(
    response.headers.get("Content-Disposition"),
    fallbackFilename,
  );
  const objectUrl = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    URL.revokeObjectURL(objectUrl);
  }
}

// ---------------------------------------------------------------------------
// Authentication, Tickets, API Keys, Users & Legacy Administration
// ---------------------------------------------------------------------------

export function bootstrapAdmin(payload: {
  username: string;
  password: string;
}): Promise<UserResponse> {
  return requestJson<UserResponse>(
    "/api/v1/auth/bootstrap",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    { skipAuth: true },
  );
}

export function loginUser(payload: {
  username: string;
  password: string;
}): Promise<TokenResponse> {
  return requestJson<TokenResponse>(
    "/api/v1/auth/login",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    { skipAuth: true },
  );
}

export function logoutUser(): Promise<LogoutResponse> {
  return requestJson<LogoutResponse>("/api/v1/auth/logout", { method: "POST" });
}

export function fetchCurrentUser(): Promise<UserResponse> {
  return requestJson<UserResponse>("/api/v1/auth/me");
}

export function issueWsTicket(): Promise<WsTicketResponse> {
  return requestJson<WsTicketResponse>("/api/v1/auth/ws-ticket", { method: "POST" });
}

export function createApiKey(payload: {
  name: string;
  role?: UserRole;
  expires_in_days?: number | null;
}): Promise<ApiKeyCreatedResponse> {
  return requestJson<ApiKeyCreatedResponse>("/api/v1/auth/api-keys", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listApiKeys(includeAll = false): Promise<ApiKeyResponse[]> {
  const query = includeAll ? "?include_all=true&limit=100" : "?limit=100";
  return requestJson<ApiKeyResponse[]>(`/api/v1/auth/api-keys${query}`);
}

export function revokeApiKey(keyId: string, adminOverride = false): Promise<ApiKeyResponse> {
  const query = adminOverride ? "?admin_override=true" : "";
  return requestJson<ApiKeyResponse>(
    `/api/v1/auth/api-keys/${encodeURIComponent(keyId)}${query}`,
    { method: "DELETE" },
  );
}

export function listUsers(limit = 100): Promise<UserResponse[]> {
  return requestJson<UserResponse[]>(`/api/v1/auth/users?limit=${encodeURIComponent(limit)}`);
}

export function createUser(payload: {
  username: string;
  password: string;
  role: UserRole;
}): Promise<UserResponse> {
  return requestJson<UserResponse>("/api/v1/auth/users", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateUserStatus(
  userId: string,
  payload: { is_active?: boolean; role?: UserRole },
): Promise<UserResponse> {
  return requestJson<UserResponse>(`/api/v1/auth/users/${encodeURIComponent(userId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function fetchLegacySummary(): Promise<LegacySummaryResponse> {
  return requestJson<LegacySummaryResponse>("/api/v1/auth/legacy/summary");
}

export function claimLegacyRecords(targetUserId: string): Promise<LegacyClaimResponse> {
  return requestJson<LegacyClaimResponse>("/api/v1/auth/legacy/claim", {
    method: "POST",
    body: JSON.stringify({ target_user_id: targetUserId }),
  });
}

// ---------------------------------------------------------------------------
// Health, Capabilities & Profiling Endpoints
// ---------------------------------------------------------------------------

export function fetchHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/v1/health", undefined, { skipAuth: true });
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
  return requestJson<CProfileRunResponse>(
    "/api/v1/profiler/cprofile",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    { timeoutMs: Math.max(20000, Math.round(payload.duration_sec * 1000) + 15000) },
  );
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

export function downloadComparisonReport(comparisonId: string): Promise<void> {
  return downloadAuthenticatedReport(
    `/api/v1/comparisons/${encodeURIComponent(comparisonId)}/report`,
    `tachyonpulse-comparison-${comparisonId.slice(0, 12)}.html`,
  );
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
  return requestJson<void>(`/api/v1/incidents/targets/${encodeURIComponent(targetId)}`, {
    method: "DELETE",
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

export function downloadSnapshotReport(
  snapshotId: string,
  format: "json" | "html",
): Promise<void> {
  return downloadAuthenticatedReport(
    `/api/v1/snapshots/${encodeURIComponent(snapshotId)}/export?format=${format}`,
    `tachyonpulse-snapshot-${snapshotId.slice(0, 12)}.${format}`,
  );
}

export function downloadSessionReport(
  sessionId: string,
  format: "json" | "html",
): Promise<void> {
  return downloadAuthenticatedReport(
    `/api/v1/sessions/${encodeURIComponent(sessionId)}/export?format=${format}`,
    `tachyonpulse-session-${sessionId}.${format}`,
  );
}
