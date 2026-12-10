"""Pydantic v2 data schemas for TachyonPulse API and domain boundaries."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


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
    py_spy_available: bool
    py_spy_path: str | None = None
    external_stack_mechanisms: list[str]
    limitations: list[str]


# ---------------------------------------------------------------------------
# Process Discovery & External PID Profiling
# ---------------------------------------------------------------------------


class ProcessSummary(BaseModel):
    pid: int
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
    non_blocking_tasks: int = Field(default=3, ge=0, le=50)
    non_blocking_duration_ms: int = Field(default=200, ge=10, le=5000)
    blocking_tasks: int = Field(default=1, ge=0, le=10)
    blocking_duration_ms: int = Field(default=120, ge=10, le=2000)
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


class SessionResponse(BaseModel):
    id: str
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


class SnapshotResponse(BaseModel):
    id: str
    session_id: str | None = None
    label: str
    snapshot_type: str
    created_at: datetime
    pid: int
    metadata: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)


class SessionDetailResponse(BaseModel):
    session: SessionResponse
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
