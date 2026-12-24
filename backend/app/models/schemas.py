"""Pydantic v2 data schemas for TachyonPulse API and domain boundaries."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


def _strip_required_text(value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise ValueError("Value cannot be blank or whitespace-only.")
        return stripped
    return value


def _strip_optional_text(value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: ErrorDetail


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: str
    version: str
    environment: str
    uptime_seconds: float
    database_connected: bool
    database_wal_enabled: bool
    async_profiler_running: bool
    timestamp: datetime


class CapabilitiesResponse(BaseModel):
    python_version: str
    python_implementation: str
    platform_system: str
    platform_release: str
    architecture: str
    pid: int
    sqlite_version: str
    psutil_available: bool
    sys_monitoring_available: bool
    sys_current_frames_available: bool
    sys_remote_exec_available: bool
    tachyon_sampling_available: bool
    tachyon_sampling_implemented: bool = False
    py_spy_available: bool
    py_spy_path: str | None = None
    py_spy_version: str | None = None
    is_elevated: bool = False
    in_process_stack_mechanisms: list[str] = Field(default_factory=list)
    external_stack_mechanisms: list[str]
    limitations: list[str]


# ---------------------------------------------------------------------------
# Process Discovery & External PID Profiling
# ---------------------------------------------------------------------------


class ProcessSummary(BaseModel):
    pid: int
    ppid: int | None = None
    name: str
    status: str
    is_current_process: bool
    accessible: bool
    username: str | None = None
    cpu_percent: float | None = None
    memory_rss_bytes: int | None = None
    num_threads: int | None = None
    create_time_epoch: float | None = None
    cmdline_preview: str | None = None
    access_error: str | None = None


class ProcessMetadata(BaseModel):
    pid: int
    ppid: int | None = None
    name: str
    exe: str | None = None
    cmdline: list[str] = Field(default_factory=list)
    cwd: str | None = None
    status: str
    username: str | None = None
    create_time_epoch: float
    uptime_seconds: float
    num_threads: int
    cpu_percent: float
    memory_rss_bytes: int
    memory_vms_bytes: int
    memory_percent: float
    is_python_process: bool
    is_current_process: bool
    stack_sampling_supported: bool
    stack_sampling_mechanism: str | None = None
    stack_sampling_reason: str | None = None


class StackFrame(BaseModel):
    filename: str
    lineno: int
    function: str
    code_line: str | None = None


class ThreadStackSample(BaseModel):
    thread_id: int
    thread_name: str | None = None
    frames: list[StackFrame]


class StackSampleSnapshot(BaseModel):
    sampled_at: datetime
    sample_duration_ms: float
    threads: list[ThreadStackSample]


class StackSampleRequest(BaseModel):
    sample_count: int = Field(default=3, ge=1, le=50)
    interval_ms: int = Field(default=100, ge=10, le=5000)
    max_frames: int = Field(default=32, ge=1, le=128)


class StackSampleBatch(BaseModel):
    pid: int
    mechanism: str
    requested_samples: int
    collected_samples: int
    interval_ms: int
    total_duration_ms: float
    samples: list[StackSampleSnapshot]
    flamegraph: FlameNode | None = None


# ---------------------------------------------------------------------------
# Asyncio Profiler & Workload Simulator
# ---------------------------------------------------------------------------


class AsyncTaskInfo(BaseModel):
    task_id: str
    name: str
    coro_name: str
    state: Literal["pending", "done", "cancelled"]
    first_seen_at: datetime
    last_seen_at: datetime
    observed_duration_ms: float
    done: bool
    cancelled: bool
    exception_type: str | None = None
    exception_message: str | None = None
    current_frame: StackFrame | None = None


class AsyncBlockerEvent(BaseModel):
    detected_at: datetime
    lag_ms: float
    threshold_ms: float
    active_task_count: int
    suspected_tasks: list[str] = Field(default_factory=list)


class AsyncMetricsSnapshot(BaseModel):
    captured_at: datetime
    loop_running: bool
    probe_interval_ms: float
    current_lag_ms: float
    max_lag_ms: float
    avg_lag_ms: float
    lag_threshold_ms: float
    active_task_count: int
    total_tasks_tracked: int
    completed_tasks_count: int
    failed_tasks_count: int
    blocker_events_count: int
    profiler_overhead_ms: float
    tasks: list[AsyncTaskInfo]
    recent_blockers: list[AsyncBlockerEvent]


class WorkloadSimulationRequest(BaseModel):
    non_blocking_tasks: int = Field(default=3, ge=0, le=30)
    non_blocking_duration_ms: int = Field(default=200, ge=10, le=3000)
    blocking_tasks: int = Field(default=1, ge=0, le=5)
    blocking_duration_ms: int = Field(default=120, ge=10, le=1000)
    raise_sample_exception: bool = False


class WorkloadSimulationResponse(BaseModel):
    started_at: datetime
    finished_at: datetime
    wall_duration_ms: float
    non_blocking_tasks_run: int
    blocking_tasks_run: int
    exception_task_triggered: bool
    observed_max_lag_ms: float
    blocker_events_detected: int
    simulated: bool = True
    simulation_notice: str = (
        "Synthetic sandbox workload triggered intentionally; not external application telemetry."
    )


# ---------------------------------------------------------------------------
# Thread Profiler
# ---------------------------------------------------------------------------


class ThreadInfo(BaseModel):
    ident: int | None
    native_id: int | None = None
    name: str
    daemon: bool
    is_alive: bool
    first_seen_at: datetime
    last_seen_at: datetime
    observed_lifetime_seconds: float


class ThreadDumpEntry(BaseModel):
    ident: int
    native_id: int | None = None
    name: str
    daemon: bool
    is_alive: bool
    frames: list[StackFrame] = Field(default_factory=list)


class ThreadMetricsSnapshot(BaseModel):
    captured_at: datetime
    active_thread_count: int
    total_threads_seen: int
    terminated_threads_seen: int
    collection_overhead_ms: float
    threads: list[ThreadInfo]
    thread_dumps: list[ThreadDumpEntry] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# System & Process Resource Monitor
# ---------------------------------------------------------------------------


class SystemResourceSnapshot(BaseModel):
    cpu_percent: float
    cpu_count_logical: int
    cpu_count_physical: int | None = None
    memory_total_bytes: int
    memory_available_bytes: int
    memory_used_bytes: int
    memory_percent: float


class ProcessResourceSnapshot(BaseModel):
    pid: int
    cpu_percent: float
    memory_rss_bytes: int
    memory_vms_bytes: int
    memory_percent: float
    num_threads: int
    uptime_seconds: float
    open_handles_or_fds: int | None = None
    cpu_warmup: bool = False


class ResourceMetricsSnapshot(BaseModel):
    captured_at: datetime
    collection_overhead_ms: float
    system: SystemResourceSnapshot
    process: ProcessResourceSnapshot


# ---------------------------------------------------------------------------
# Profiling Sessions, Metrics & Snapshots (SQLite)
# ---------------------------------------------------------------------------


class SessionCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    target_pid: int | None = Field(default=None, ge=1)
    sample_interval_ms: int = Field(default=500, ge=50, le=10000)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, value: Any) -> Any:
        return _strip_required_text(value)

    @field_validator("notes", mode="before")
    @classmethod
    def _validate_notes(cls, value: Any) -> Any:
        return _strip_optional_text(value)


class SessionResponse(BaseModel):
    id: str
    owner_id: str = "legacy_unowned"
    name: str
    target_pid: int
    status: Literal["active", "stopped"]
    sample_interval_ms: int
    created_at: datetime
    stopped_at: datetime | None = None
    notes: str | None = None
    metrics_count: int = 0
    snapshots_count: int = 0


class MetricRecord(BaseModel):
    id: int
    session_id: str
    recorded_at: datetime
    metric_type: Literal["resource", "async", "thread"]
    cpu_percent: float | None = None
    memory_rss_bytes: int | None = None
    event_loop_lag_ms: float | None = None
    active_async_tasks: int | None = None
    active_threads: int | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class SnapshotCreateRequest(BaseModel):
    session_id: str | None = Field(default=None, min_length=1, max_length=64)
    label: str = Field(default="manual-snapshot", min_length=1, max_length=120)
    include_thread_dumps: bool = True
    include_async_tasks: bool = True
    include_resources: bool = True

    @field_validator("label", mode="before")
    @classmethod
    def _validate_label(cls, value: Any) -> Any:
        return _strip_required_text(value)


class SnapshotResponse(BaseModel):
    id: str
    owner_id: str = "legacy_unowned"
    session_id: str | None = None
    label: str
    snapshot_type: str
    created_at: datetime
    pid: int
    metadata: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)


class SessionDetailResponse(BaseModel):
    session: SessionResponse
    summary: SessionMetricSummary | None = None
    recent_metrics: list[MetricRecord]
    snapshots: list[SnapshotResponse]


class CProfileRecord(BaseModel):
    function_name: str
    filename: str
    lineno: int
    primitive_calls: int
    total_calls: int
    total_time_sec: float
    cumulative_time_sec: float


class CProfileRunRequest(BaseModel):
    duration_sec: float = Field(default=1.0, ge=0.05, le=10.0)
    top_n: int = Field(default=20, ge=1, le=100)
    session_id: str | None = None


class CProfileRunResponse(BaseModel):
    started_at: datetime
    finished_at: datetime
    duration_sec: float
    total_calls: int
    top_functions: list[CProfileRecord]
    snapshot_id: str | None = None
    flamegraph: FlameNode | None = None
    overhead_warning: str = (
        "CPU tracing (cProfile) imposes significant instrumentation overhead while active; "
        "use short bounded captures in production."
    )


# ---------------------------------------------------------------------------
# Flamegraph & WebSocket Live Streaming
# ---------------------------------------------------------------------------


class FlameNode(BaseModel):
    name: str
    value: float
    filename: str | None = None
    lineno: int | None = None
    code_line: str | None = None
    self_value: float = 0.0
    children: list[FlameNode] = Field(default_factory=list)


FlameNode.model_rebuild()


class ProfilerStatusSummary(BaseModel):
    async_profiler_running: bool
    database_connected: bool
    database_wal_enabled: bool
    uptime_seconds: float
    active_ws_clients: int
    stream_interval_ms: int


class WsControlMessage(BaseModel):
    action: Literal["set_pid", "set_interval", "ping"]
    pid: int | None = Field(default=None, ge=1)
    interval_ms: int | None = Field(default=None, ge=500, le=10000)


class WsTelemetryMessage(BaseModel):
    type: Literal["telemetry"] = "telemetry"
    timestamp: datetime
    target_pid: int
    is_current_process: bool
    profiler_status: ProfilerStatusSummary
    process_metadata: ProcessMetadata
    resources: ResourceMetricsSnapshot
    async_metrics: AsyncMetricsSnapshot | None = None
    thread_metrics: ThreadMetricsSnapshot | None = None
    flamegraph: FlameNode | None = None
    unavailable_reasons: dict[str, str] = Field(default_factory=dict)
    active_incidents: list[IncidentResponse] = Field(default_factory=list)


class WsErrorMessage(BaseModel):
    type: Literal["error", "shutdown"] = "error"
    timestamp: datetime
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Differential Profiling & Regression Detection
# ---------------------------------------------------------------------------


class RegressionThresholds(BaseModel):
    exec_time_pct_warning: float = Field(default=15.0, ge=1.0, le=1000.0)
    exec_time_pct_critical: float = Field(default=40.0, ge=1.0, le=1000.0)
    min_time_delta_ms: float = Field(default=1.0, ge=0.0, le=10000.0)
    call_count_pct_warning: float = Field(default=25.0, ge=1.0, le=1000.0)
    call_count_pct_critical: float = Field(default=75.0, ge=1.0, le=1000.0)
    cpu_pct_warning: float = Field(default=15.0, ge=1.0, le=1000.0)
    cpu_pct_critical: float = Field(default=35.0, ge=1.0, le=1000.0)
    memory_pct_warning: float = Field(default=15.0, ge=1.0, le=1000.0)
    memory_pct_critical: float = Field(default=35.0, ge=1.0, le=1000.0)
    lag_ms_warning: float = Field(default=15.0, ge=0.5, le=10000.0)
    lag_ms_critical: float = Field(default=40.0, ge=1.0, le=10000.0)


class MetricDelta(BaseModel):
    metric_name: str
    unit: str
    baseline_value: float | None = None
    comparison_value: float | None = None
    absolute_change: float | None = None
    percent_change: float | None = None
    status: Literal["regressed", "improved", "unchanged", "unavailable"]
    severity: Literal["critical", "warning", "info", "improvement"]


class SessionMetricSummary(BaseModel):
    session_id: str
    session_name: str
    status: Literal["active", "stopped"]
    target_pid: int
    resource_samples: int
    async_samples: int
    thread_samples: int
    cprofile_snapshots: int
    manual_snapshots: int
    avg_cpu_percent: float | None = None
    max_cpu_percent: float | None = None
    avg_memory_rss_bytes: float | None = None
    max_memory_rss_bytes: int | None = None
    avg_event_loop_lag_ms: float | None = None
    max_event_loop_lag_ms: float | None = None
    avg_active_threads: float | None = None
    total_cprofile_time_ms: float | None = None
    total_cprofile_calls: int | None = None


class FunctionComparisonItem(BaseModel):
    function_name: str
    filename: str
    lineno: int
    baseline_calls: int | None = None
    comparison_calls: int | None = None
    calls_delta: int | None = None
    calls_pct_change: float | None = None
    baseline_self_time_ms: float | None = None
    comparison_self_time_ms: float | None = None
    self_time_delta_ms: float | None = None
    self_time_pct_change: float | None = None
    baseline_cumulative_time_ms: float | None = None
    comparison_cumulative_time_ms: float | None = None
    cumulative_time_delta_ms: float | None = None
    cumulative_time_pct_change: float | None = None
    status: Literal["regressed", "improved", "unchanged", "added", "removed"]
    severity: Literal["critical", "warning", "info", "improvement"]


class RegressionFinding(BaseModel):
    id: str
    category: Literal[
        "execution_time",
        "cpu_hotspot",
        "call_count",
        "memory",
        "event_loop_lag",
        "dataset_compatibility",
    ]
    severity: Literal["critical", "warning", "info", "improvement"]
    title: str
    description: str
    subject: str
    baseline_value: float | None = None
    comparison_value: float | None = None
    absolute_change: float | None = None
    percent_change: float | None = None
    unit: str | None = None
    supporting_measurements: dict[str, Any] = Field(default_factory=dict)


class DiffFlameNode(BaseModel):
    name: str
    value: float
    baseline_value: float
    comparison_value: float
    delta_value: float
    pct_change: float | None = None
    self_baseline_value: float = 0.0
    self_comparison_value: float = 0.0
    self_delta_value: float = 0.0
    diff_status: Literal["regressed", "improved", "unchanged", "added", "removed"]
    filename: str | None = None
    lineno: int | None = None
    code_line: str | None = None
    children: list[DiffFlameNode] = Field(default_factory=list)


DiffFlameNode.model_rebuild()


class ComparisonCreateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    baseline_session_id: str = Field(..., min_length=1, max_length=64)
    comparison_session_id: str = Field(..., min_length=1, max_length=64)
    thresholds: RegressionThresholds | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _validate_optional_name(cls, value: Any) -> Any:
        if value is None:
            return None
        return _strip_required_text(value)


class ComparisonSummaryResponse(BaseModel):
    id: str
    owner_id: str = "legacy_unowned"
    name: str
    baseline_session_id: str
    comparison_session_id: str
    created_at: datetime
    compatibility_status: Literal["compatible", "partial", "incompatible"]
    overall_status: Literal["regressed", "improved", "unchanged", "insufficient_data"]
    regression_count: int
    improvement_count: int


class ComparisonResultResponse(ComparisonSummaryResponse):
    thresholds_used: RegressionThresholds
    function_comparison_available: bool
    flamegraph_source: Literal["cprofile", "thread_dumps", "unavailable"]
    compatibility_warnings: list[str] = Field(default_factory=list)
    baseline_summary: SessionMetricSummary
    comparison_summary: SessionMetricSummary
    session_metric_deltas: list[MetricDelta] = Field(default_factory=list)
    function_comparisons: list[FunctionComparisonItem] = Field(default_factory=list)
    findings: list[RegressionFinding] = Field(default_factory=list)
    differential_flamegraph: DiffFlameNode | None = None


# ---------------------------------------------------------------------------
# Hung Process Detection, Watch Targets & Automated Diagnostic Incidents
# ---------------------------------------------------------------------------


IncidentStatus = Literal["detected", "investigating", "recovered"]
IncidentFailureKind = Literal[
    "unresponsive_timeout",
    "event_loop_hang",
    "process_crashed",
    "network_failure",
    "unhealthy_status",
]


class WatchTargetCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    pid: int | None = Field(default=None, ge=1)
    health_url: str | None = Field(default=None, max_length=500)
    check_interval_ms: int = Field(default=2000, ge=100, le=60000)
    timeout_ms: int = Field(default=1000, ge=25, le=30000)
    cooldown_sec: float = Field(default=30.0, ge=0.5, le=3600.0)
    failure_threshold: int = Field(default=1, ge=1, le=20)
    check_event_loop: bool = True
    enabled: bool = True

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, value: Any) -> Any:
        return _strip_required_text(value)

    @field_validator("health_url", mode="before")
    @classmethod
    def _validate_health_url(cls, value: Any) -> Any:
        return _strip_optional_text(value)


class WatchTargetResponse(BaseModel):
    id: str
    name: str
    pid: int | None = None
    health_url: str | None = None
    check_interval_ms: int
    timeout_ms: int
    cooldown_sec: float
    failure_threshold: int
    check_event_loop: bool
    enabled: bool
    consecutive_failures: int = 0
    last_checked_at: datetime | None = None
    last_status: Literal["healthy", "degraded", "crashed", "unresponsive", "network_error", "pending"] = "pending"
    last_latency_ms: float | None = None
    last_error: str | None = None
    active_incident_id: str | None = None
    owner_id: str = "legacy_unowned"


class HealthCheckResult(BaseModel):
    target_id: str
    checked_at: datetime
    healthy: bool
    process_alive: bool | None = None
    latency_ms: float
    failure_kind: IncidentFailureKind | None = None
    reason: str
    incident_id: str | None = None
    snapshot_captured: bool = False
    snapshot_id: str | None = None


class IncidentResponse(BaseModel):
    id: str
    owner_id: str = "legacy_unowned"
    target_id: str
    target_name: str
    pid: int | None = None
    health_url: str | None = None
    status: IncidentStatus
    severity: Literal["critical", "warning", "info"]
    failure_kind: IncidentFailureKind
    detection_reason: str
    detected_at: datetime
    last_seen_at: datetime
    recovered_at: datetime | None = None
    occurrence_count: int = 1
    snapshot_id: str | None = None
    capabilities: dict[str, Any] = Field(default_factory=dict)
    details: dict[str, Any] = Field(default_factory=dict)


class IncidentDetailResponse(BaseModel):
    incident: IncidentResponse
    snapshot: SnapshotResponse | None = None


class IncidentStatusUpdateRequest(BaseModel):
    status: IncidentStatus
    note: str | None = Field(default=None, max_length=500)


UserRole = Literal["viewer", "operator", "admin"]
_USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]{3,64}$")


def _validate_username_value(value: Any) -> str:
    cleaned = _strip_required_text(value)
    if not isinstance(cleaned, str) or not _USERNAME_PATTERN.match(cleaned):
        raise ValueError(
            "Username must be 3-64 characters using only letters, digits, '.', '_', or '-'."
        )
    return cleaned.lower()


def _validate_password_value(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Password cannot be blank.")
    if len(value) < 8 or len(value) > 128:
        raise ValueError("Password must be between 8 and 128 characters.")
    return value


class UserResponse(BaseModel):
    id: str
    username: str
    role: UserRole
    is_active: bool
    created_at: datetime
    updated_at: datetime


class UserCreateRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=8, max_length=128)
    role: UserRole = "operator"

    @field_validator("username", mode="before")
    @classmethod
    def _clean_username(cls, value: Any) -> str:
        return _validate_username_value(value)

    @field_validator("password", mode="before")
    @classmethod
    def _clean_password(cls, value: Any) -> str:
        return _validate_password_value(value)


class BootstrapAdminRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("username", mode="before")
    @classmethod
    def _clean_username(cls, value: Any) -> str:
        return _validate_username_value(value)

    @field_validator("password", mode="before")
    @classmethod
    def _clean_password(cls, value: Any) -> str:
        return _validate_password_value(value)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("username", mode="before")
    @classmethod
    def _clean_username(cls, value: Any) -> str:
        cleaned = _strip_required_text(value)
        return cleaned.lower() if isinstance(cleaned, str) else cleaned


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    expires_at: datetime
    user: UserResponse


class LogoutResponse(BaseModel):
    revoked: bool
    jti: str


class WsTicketResponse(BaseModel):
    ticket: str
    expires_in: int
    expires_at: datetime


class UserStatusUpdateRequest(BaseModel):
    is_active: bool | None = None
    role: UserRole | None = None


class ApiKeyCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    role: UserRole | None = None
    expires_in_days: int | None = Field(default=90, ge=1, le=3650)

    @field_validator("name", mode="before")
    @classmethod
    def _clean_key_name(cls, value: Any) -> Any:
        return _strip_required_text(value)


class ApiKeyResponse(BaseModel):
    id: str
    user_id: str
    name: str
    key_prefix: str
    role: UserRole
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    last_used_at: datetime | None = None
    created_at: datetime


class ApiKeyCreatedResponse(BaseModel):
    api_key: ApiKeyResponse
    secret_key: str


class LegacySummaryResponse(BaseModel):
    sessions: int = 0
    snapshots: int = 0
    comparisons: int = 0
    incidents: int = 0
    watch_targets: int = 0

    @property
    def total(self) -> int:
        return self.sessions + self.snapshots + self.comparisons + self.incidents + self.watch_targets


class LegacyClaimRequest(BaseModel):
    target_user_id: str = Field(..., min_length=1, max_length=64)

    @field_validator("target_user_id", mode="before")
    @classmethod
    def _clean_uid(cls, value: Any) -> Any:
        return _strip_required_text(value)


class LegacyClaimResponse(BaseModel):
    target_user_id: str
    claimed_counts: LegacySummaryResponse


_SAFE_RESOURCE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def sanitize_resource_id(resource_id: str) -> str:
    """Validate identifier format to block path-traversal and unsafe header filenames."""
    if not _SAFE_RESOURCE_ID_RE.match(resource_id):
        from app.core.exceptions import ResourceNotFoundError

        raise ResourceNotFoundError(
            "Requested resource identifier is invalid or not found.",
            details={},
        )
    return resource_id


WsTelemetryMessage.model_rebuild()
