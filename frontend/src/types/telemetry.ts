export type WsConnectionStatus =
  | "connecting"
  | "connected"
  | "reconnecting"
  | "disconnected"
  | "error";

export interface HealthResponse {
  status: "ok" | "degraded";
  service: string;
  version: string;
  environment: string;
  uptime_seconds: number;
  database_connected: boolean;
  database_wal_enabled: boolean;
  async_profiler_running: boolean;
  timestamp: string;
}

export interface CapabilitiesResponse {
  python_version: string;
  python_implementation: string;
  platform_system: string;
  platform_release: string;
  architecture: string;
  pid: number;
  sqlite_version: string;
  psutil_available: boolean;
  sys_monitoring_available: boolean;
  sys_current_frames_available: boolean;
  sys_remote_exec_available: boolean;
  tachyon_sampling_available: boolean;
  tachyon_sampling_implemented?: boolean | null;
  py_spy_available: boolean;
  py_spy_path: string | null;
  py_spy_version?: string | null;
  is_elevated?: boolean | null;
  in_process_stack_mechanisms?: string[] | null;
  external_stack_mechanisms: string[];
  limitations: string[];
}

export interface ProcessSummary {
  pid: number;
  ppid?: number | null;
  name: string;
  status: string;
  is_current_process: boolean;
  accessible: boolean;
  username: string | null;
  cpu_percent: number | null;
  memory_rss_bytes: number | null;
  num_threads: number | null;
  create_time_epoch: number | null;
  cmdline_preview: string | null;
  access_error: string | null;
}

export interface ProcessMetadata {
  pid: number;
  ppid: number | null;
  name: string;
  exe: string | null;
  cmdline: string[];
  cwd: string | null;
  status: string;
  username: string | null;
  create_time_epoch: number;
  uptime_seconds: number;
  num_threads: number;
  cpu_percent: number;
  memory_rss_bytes: number;
  memory_vms_bytes: number;
  memory_percent: number;
  is_python_process: boolean;
  is_current_process: boolean;
  stack_sampling_supported: boolean;
  stack_sampling_mechanism: string | null;
  stack_sampling_reason: string | null;
}

export interface StackFrame {
  filename: string;
  lineno: number;
  function: string;
  code_line: string | null;
}

export interface AsyncTaskInfo {
  task_id: string;
  name: string;
  coro_name: string;
  state: "pending" | "done" | "cancelled";
  first_seen_at: string;
  last_seen_at: string;
  observed_duration_ms: number;
  done: boolean;
  cancelled: boolean;
  exception_type: string | null;
  exception_message: string | null;
  current_frame: StackFrame | null;
}

export interface AsyncBlockerEvent {
  detected_at: string;
  lag_ms: number;
  threshold_ms: number;
  active_task_count: number;
  suspected_tasks: string[];
}

export interface AsyncMetricsSnapshot {
  captured_at: string;
  loop_running: boolean;
  probe_interval_ms: number;
  current_lag_ms: number;
  max_lag_ms: number;
  avg_lag_ms: number;
  lag_threshold_ms: number;
  active_task_count: number;
  total_tasks_tracked: number;
  completed_tasks_count: number;
  failed_tasks_count: number;
  blocker_events_count: number;
  profiler_overhead_ms: number;
  tasks: AsyncTaskInfo[];
  recent_blockers: AsyncBlockerEvent[];
}

export interface ThreadInfo {
  ident: number | null;
  native_id: number | null;
  name: string;
  daemon: boolean;
  is_alive: boolean;
  first_seen_at: string;
  last_seen_at: string;
  observed_lifetime_seconds: number;
}

export interface ThreadDumpEntry {
  ident: number;
  native_id: number | null;
  name: string;
  daemon: boolean;
  is_alive: boolean;
  frames: StackFrame[];
}

export interface ThreadMetricsSnapshot {
  captured_at: string;
  active_thread_count: number;
  total_threads_seen: number;
  terminated_threads_seen: number;
  collection_overhead_ms: number;
  threads: ThreadInfo[];
  thread_dumps: ThreadDumpEntry[];
}

export interface SystemResourceSnapshot {
  cpu_percent: number;
  cpu_count_logical: number;
  cpu_count_physical: number | null;
  memory_total_bytes: number;
  memory_available_bytes: number;
  memory_used_bytes: number;
  memory_percent: number;
}

export interface ProcessResourceSnapshot {
  pid: number;
  cpu_percent: number;
  memory_rss_bytes: number;
  memory_vms_bytes: number;
  memory_percent: number;
  num_threads: number;
  uptime_seconds: number;
  open_handles_or_fds: number | null;
  cpu_warmup?: boolean;
}

export interface ResourceMetricsSnapshot {
  captured_at: string;
  collection_overhead_ms: number;
  system: SystemResourceSnapshot;
  process: ProcessResourceSnapshot;
}

export interface FlameNode {
  name: string;
  value: number;
  filename: string | null;
  lineno: number | null;
  code_line: string | null;
  self_value: number;
  children: FlameNode[];
}

export interface ProfilerStatusSummary {
  async_profiler_running: boolean;
  database_connected: boolean;
  database_wal_enabled: boolean;
  uptime_seconds: number;
  active_ws_clients: number;
  stream_interval_ms: number;
}

export interface WsTelemetryMessage {
  type: "telemetry";
  timestamp: string;
  target_pid: number;
  is_current_process: boolean;
  profiler_status: ProfilerStatusSummary;
  process_metadata: ProcessMetadata;
  resources: ResourceMetricsSnapshot;
  async_metrics: AsyncMetricsSnapshot | null;
  thread_metrics: ThreadMetricsSnapshot | null;
  flamegraph: FlameNode | null;
  unavailable_reasons: Record<string, string>;
  active_incidents?: IncidentResponse[];
}

export interface WsErrorMessage {
  type: "error" | "shutdown";
  timestamp: string;
  code: string;
  message: string;
  details: Record<string, unknown>;
}

export interface CProfileRecord {
  function_name: string;
  filename: string;
  lineno: number;
  primitive_calls: number;
  total_calls: number;
  total_time_sec: number;
  cumulative_time_sec: number;
}

export interface CProfileRunResponse {
  started_at: string;
  finished_at: string;
  duration_sec: number;
  total_calls: number;
  top_functions: CProfileRecord[];
  snapshot_id: string | null;
  flamegraph: FlameNode | null;
}

export interface WorkloadSimulationResponse {
  started_at: string;
  finished_at: string;
  wall_duration_ms: number;
  non_blocking_tasks_run: number;
  blocking_tasks_run: number;
  exception_task_triggered: boolean;
  observed_max_lag_ms: number;
  blocker_events_detected: number;
}

export interface TelemetryPoint {
  timeLabel: string;
  timestamp: string;
  systemCpu: number;
  processCpu: number;
  processMemoryMb: number;
  systemMemoryPct: number;
  eventLoopLagMs: number | null;
  activeThreads: number;
  activeAsyncTasks: number | null;
}

export interface SessionResponse {
  id: string;
  name: string;
  target_pid: number;
  status: "active" | "stopped";
  sample_interval_ms: number;
  created_at: string;
  stopped_at: string | null;
  notes: string | null;
  metrics_count: number;
  snapshots_count: number;
}

export interface MetricRecord {
  id: number;
  session_id: string;
  recorded_at: string;
  metric_type: "resource" | "async" | "thread";
  cpu_percent: number | null;
  memory_rss_bytes: number | null;
  event_loop_lag_ms: number | null;
  active_async_tasks: number | null;
  active_threads: number | null;
  payload: Record<string, unknown>;
}

export interface SessionDetailResponse {
  session: SessionResponse;
  summary?: SessionMetricSummary | null;
  recent_metrics: MetricRecord[];
  snapshots: SnapshotResponse[];
}

export interface RegressionThresholds {
  exec_time_pct_warning: number;
  exec_time_pct_critical: number;
  min_time_delta_ms: number;
  call_count_pct_warning: number;
  call_count_pct_critical: number;
  cpu_pct_warning: number;
  cpu_pct_critical: number;
  memory_pct_warning: number;
  memory_pct_critical: number;
  lag_ms_warning: number;
  lag_ms_critical: number;
}

export interface MetricDelta {
  metric_name: string;
  unit: string;
  baseline_value: number | null;
  comparison_value: number | null;
  absolute_change: number | null;
  percent_change: number | null;
  status: "regressed" | "improved" | "unchanged" | "unavailable";
  severity: "critical" | "warning" | "info" | "improvement";
}

export interface SessionMetricSummary {
  session_id: string;
  session_name: string;
  status: "active" | "stopped";
  target_pid: number;
  resource_samples: number;
  async_samples: number;
  thread_samples: number;
  cprofile_snapshots: number;
  manual_snapshots: number;
  avg_cpu_percent: number | null;
  max_cpu_percent: number | null;
  avg_memory_rss_bytes: number | null;
  max_memory_rss_bytes: number | null;
  avg_event_loop_lag_ms: number | null;
  max_event_loop_lag_ms: number | null;
  avg_active_threads: number | null;
  total_cprofile_time_ms: number | null;
  total_cprofile_calls: number | null;
}

export interface FunctionComparisonItem {
  function_name: string;
  filename: string;
  lineno: number;
  baseline_calls: number | null;
  comparison_calls: number | null;
  calls_delta: number | null;
  calls_pct_change: number | null;
  baseline_self_time_ms: number | null;
  comparison_self_time_ms: number | null;
  self_time_delta_ms: number | null;
  self_time_pct_change: number | null;
  baseline_cumulative_time_ms: number | null;
  comparison_cumulative_time_ms: number | null;
  cumulative_time_delta_ms: number | null;
  cumulative_time_pct_change: number | null;
  status: "regressed" | "improved" | "unchanged" | "added" | "removed";
  severity: "critical" | "warning" | "info" | "improvement";
}

export interface RegressionFinding {
  id: string;
  category:
    | "execution_time"
    | "cpu_hotspot"
    | "call_count"
    | "memory"
    | "event_loop_lag"
    | "dataset_compatibility";
  severity: "critical" | "warning" | "info" | "improvement";
  title: string;
  description: string;
  subject: string;
  baseline_value: number | null;
  comparison_value: number | null;
  absolute_change: number | null;
  percent_change: number | null;
  unit: string | null;
  supporting_measurements: Record<string, unknown>;
}

export interface DiffFlameNode {
  name: string;
  value: number;
  baseline_value: number;
  comparison_value: number;
  delta_value: number;
  pct_change: number | null;
  self_baseline_value: number;
  self_comparison_value: number;
  self_delta_value: number;
  diff_status: "regressed" | "improved" | "unchanged" | "added" | "removed";
  filename: string | null;
  lineno: number | null;
  code_line: string | null;
  children: DiffFlameNode[];
}

export interface ComparisonSummaryResponse {
  id: string;
  name: string;
  baseline_session_id: string;
  comparison_session_id: string;
  created_at: string;
  compatibility_status: "compatible" | "partial" | "incompatible";
  overall_status: "regressed" | "improved" | "unchanged" | "insufficient_data";
  regression_count: number;
  improvement_count: number;
}

export interface ComparisonResultResponse extends ComparisonSummaryResponse {
  thresholds_used: RegressionThresholds;
  function_comparison_available: boolean;
  flamegraph_source: "cprofile" | "thread_dumps" | "unavailable";
  compatibility_warnings: string[];
  baseline_summary: SessionMetricSummary;
  comparison_summary: SessionMetricSummary;
  session_metric_deltas: MetricDelta[];
  function_comparisons: FunctionComparisonItem[];
  findings: RegressionFinding[];
  differential_flamegraph: DiffFlameNode | null;
}

export type IncidentStatus = "detected" | "investigating" | "recovered";

export interface WatchTargetResponse {
  id: string;
  name: string;
  pid: number | null;
  health_url: string | null;
  check_interval_ms: number;
  timeout_ms: number;
  cooldown_sec: number;
  failure_threshold: number;
  check_event_loop: boolean;
  enabled: boolean;
  consecutive_failures: number;
  last_checked_at: string | null;
  last_status: "healthy" | "degraded" | "crashed" | "unresponsive" | "network_error" | "pending";
  last_latency_ms: number | null;
  last_error: string | null;
  active_incident_id: string | null;
}

export interface HealthCheckResult {
  target_id: string;
  checked_at: string;
  healthy: boolean;
  process_alive: boolean | null;
  latency_ms: number;
  failure_kind: string | null;
  reason: string;
  incident_id: string | null;
  snapshot_captured: boolean;
  snapshot_id: string | null;
}

export interface IncidentResponse {
  id: string;
  target_id: string;
  target_name: string;
  pid: number | null;
  health_url: string | null;
  status: IncidentStatus;
  severity: "critical" | "warning" | "info";
  failure_kind: string;
  detection_reason: string;
  detected_at: string;
  last_seen_at: string;
  recovered_at: string | null;
  occurrence_count: number;
  snapshot_id: string | null;
  capabilities: Record<string, unknown>;
  details: Record<string, unknown>;
}

export interface SnapshotResponse {
  id: string;
  session_id: string | null;
  label: string;
  snapshot_type: string;
  created_at: string;
  pid: number;
  metadata: Record<string, unknown>;
  payload: Record<string, unknown>;
}

export interface IncidentDetailResponse {
  incident: IncidentResponse;
  snapshot: SnapshotResponse | null;
}
