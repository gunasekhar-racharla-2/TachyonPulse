"""Application service container holding initialized backend components."""

from __future__ import annotations

import time
from dataclasses import dataclass

from app.auth.service import AuthService
from app.core.config import Settings
from app.core.rate_limit import RateLimiter
from app.core.session_manager import SessionManager
from app.core.ws_manager import LiveStreamManager
from app.profiler.async_profiler import AsyncProfiler
from app.profiler.cprofile_runner import CProfileRunner
from app.profiler.differential import DifferentialProfiler
from app.profiler.external_pid import ExternalPidProfiler
from app.profiler.resource_monitor import ResourceMonitor
from app.profiler.simulator import AsyncWorkloadSimulator
from app.profiler.thread_profiler import ThreadProfiler
from app.profiler.watchdog import HungProcessMonitor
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
    differential_profiler: DifferentialProfiler
    session_manager: SessionManager
    ws_manager: LiveStreamManager
    watchdog: HungProcessMonitor
    auth_service: AuthService
    rate_limiter: RateLimiter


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
        probe_interval_ms=min(settings.async_probe_interval_ms, settings.default_sample_interval_ms),
        lag_threshold_ms=settings.event_loop_lag_threshold_ms,
        max_samples=settings.max_in_memory_samples,
    )
    workload_simulator = AsyncWorkloadSimulator(async_profiler)
    thread_profiler = ThreadProfiler(max_tracked_threads=settings.max_in_memory_samples)
    cprofile_runner = CProfileRunner(max_duration_sec=settings.cprofile_max_duration_sec)
    differential_profiler = DifferentialProfiler(repository=repository, settings=settings)
    session_manager = SessionManager(
        repository=repository,
        resource_monitor=resource_monitor,
        async_profiler=async_profiler,
        thread_profiler=thread_profiler,
        external_pid_profiler=external_pid_profiler,
        settings=settings,
    )
    started_monotonic = time.monotonic()
    watchdog = HungProcessMonitor(
        settings=settings,
        repository=repository,
        resource_monitor=resource_monitor,
        async_profiler=async_profiler,
        thread_profiler=thread_profiler,
        external_pid_profiler=external_pid_profiler,
    )
    rate_limiter = RateLimiter(database)
    auth_service = AuthService(settings=settings, repository=repository)
    ws_manager = LiveStreamManager(
        settings=settings,
        started_monotonic=started_monotonic,
        database=database,
        repository=repository,
        resource_monitor=resource_monitor,
        external_pid_profiler=external_pid_profiler,
        async_profiler=async_profiler,
        thread_profiler=thread_profiler,
        auth_service=auth_service,
        rate_limiter=rate_limiter,
    )
    return AppContainer(
        settings=settings,
        started_monotonic=started_monotonic,
        database=database,
        repository=repository,
        resource_monitor=resource_monitor,
        external_pid_profiler=external_pid_profiler,
        async_profiler=async_profiler,
        workload_simulator=workload_simulator,
        thread_profiler=thread_profiler,
        cprofile_runner=cprofile_runner,
        differential_profiler=differential_profiler,
        session_manager=session_manager,
        ws_manager=ws_manager,
        watchdog=watchdog,
        auth_service=auth_service,
        rate_limiter=rate_limiter,
    )
