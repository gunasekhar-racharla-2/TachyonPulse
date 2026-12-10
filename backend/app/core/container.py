"""Application service container holding initialized backend components."""

from __future__ import annotations

import time
from dataclasses import dataclass

from app.core.config import Settings
from app.core.session_manager import SessionManager
from app.profiler.async_profiler import AsyncProfiler
from app.profiler.cprofile_runner import CProfileRunner
from app.profiler.external_pid import ExternalPidProfiler
from app.profiler.resource_monitor import ResourceMonitor
from app.profiler.simulator import AsyncWorkloadSimulator
from app.profiler.thread_profiler import ThreadProfiler
from app.storage.database import SQLiteDatabase
from app.storage.repository import ProfilerRepository


@dataclass
class AppContainer:
    """Holds singleton service instances bound to the FastAPI application lifespan."""

    settings: Settings
    started_monotonic: float
    database: SQLiteDatabase
    repository: ProfilerRepository
    resource_monitor: ResourceMonitor
    external_pid_profiler: ExternalPidProfiler
    async_profiler: AsyncProfiler
    workload_simulator: AsyncWorkloadSimulator
    thread_profiler: ThreadProfiler
    cprofile_runner: CProfileRunner
    session_manager: SessionManager


def build_container(settings: Settings) -> AppContainer:
    """Construct all backend services from configuration."""
    database = SQLiteDatabase(
        settings.resolved_db_path,
        busy_timeout_ms=settings.db_busy_timeout_ms,
    )
    repository = ProfilerRepository(database)
    resource_monitor = ResourceMonitor()
    external_pid_profiler = ExternalPidProfiler()
    async_profiler = AsyncProfiler(
        probe_interval_ms=min(200, settings.default_sample_interval_ms),
        lag_threshold_ms=settings.event_loop_lag_threshold_ms,
        max_samples=settings.max_in_memory_samples,
    )
    workload_simulator = AsyncWorkloadSimulator(async_profiler)
    thread_profiler = ThreadProfiler(max_tracked_threads=settings.max_in_memory_samples)
    cprofile_runner = CProfileRunner(max_duration_sec=settings.cprofile_max_duration_sec)
    session_manager = SessionManager(
        repository=repository,
        resource_monitor=resource_monitor,
        async_profiler=async_profiler,
        thread_profiler=thread_profiler,
        external_pid_profiler=external_pid_profiler,
    )
    return AppContainer(
        settings=settings,
        started_monotonic=time.monotonic(),
        database=database,
        repository=repository,
        resource_monitor=resource_monitor,
        external_pid_profiler=external_pid_profiler,
        async_profiler=async_profiler,
        workload_simulator=workload_simulator,
        thread_profiler=thread_profiler,
        cprofile_runner=cprofile_runner,
        session_manager=session_manager,
    )
