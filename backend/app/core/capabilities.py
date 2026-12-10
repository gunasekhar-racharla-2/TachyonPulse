"""Runtime capability discovery for Python, OS, and profiling APIs."""

from __future__ import annotations

import importlib.util
import os
import platform
import shutil
import sqlite3
import sys
from dataclasses import dataclass
from functools import lru_cache
from typing import Any


@dataclass(frozen=True)
class CapabilityReport:
    """Snapshot of profiling and runtime capabilities on the host machine."""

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
    py_spy_path: str | None
    external_stack_mechanisms: tuple[str, ...]
    limitations: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "python_version": self.python_version,
            "python_implementation": self.python_implementation,
            "platform_system": self.platform_system,
            "platform_release": self.platform_release,
            "architecture": self.architecture,
            "pid": self.pid,
            "sqlite_version": self.sqlite_version,
            "psutil_available": self.psutil_available,
            "sys_monitoring_available": self.sys_monitoring_available,
            "sys_current_frames_available": self.sys_current_frames_available,
            "sys_remote_exec_available": self.sys_remote_exec_available,
            "tachyon_sampling_available": self.tachyon_sampling_available,
            "py_spy_available": self.py_spy_available,
            "py_spy_path": self.py_spy_path,
            "external_stack_mechanisms": list(self.external_stack_mechanisms),
            "limitations": list(self.limitations),
        }


def _module_exists(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ModuleNotFoundError, ValueError):
        return False


@lru_cache(maxsize=1)
def detect_capabilities() -> CapabilityReport:
    """Probe available Python, OS, and profiling mechanisms without assuming support."""
    psutil_available = _module_exists("psutil")
    sys_monitoring_available = hasattr(sys, "monitoring")
    sys_current_frames_available = hasattr(sys, "_current_frames")
    sys_remote_exec_available = hasattr(sys, "remote_exec")
    tachyon_sampling_available = _module_exists("profiling.sampling")
    py_spy_path = shutil.which("py-spy")
    py_spy_available = py_spy_path is not None

    mechanisms: list[str] = []
    if sys_current_frames_available:
        mechanisms.append("self_current_frames")
    if tachyon_sampling_available:
        mechanisms.append("tachyon_profiling_sampling")
    if py_spy_available:
        mechanisms.append("py_spy")

    limitations: list[str] = []
    if not tachyon_sampling_available:
        limitations.append(
            f"Python 3.15 Tachyon API (profiling.sampling) is unavailable on Python {platform.python_version()}."
        )
    if not py_spy_available and not tachyon_sampling_available:
        limitations.append(
            "No non-invasive out-of-process external PID stack sampler (profiling.sampling or py-spy) is available; external PIDs support metadata/resource inspection only."
        )
    if sys_remote_exec_available:
        limitations.append(
            "sys.remote_exec (PEP 768) is present for same-version code injection, but is not used as an out-of-process zero-overhead sampler."
        )

    return CapabilityReport(
        python_version=platform.python_version(),
        python_implementation=platform.python_implementation(),
        platform_system=platform.system(),
        platform_release=platform.release(),
        architecture=platform.machine(),
        pid=os.getpid(),
        sqlite_version=sqlite3.sqlite_version,
        psutil_available=psutil_available,
        sys_monitoring_available=sys_monitoring_available,
        sys_current_frames_available=sys_current_frames_available,
        sys_remote_exec_available=sys_remote_exec_available,
        tachyon_sampling_available=tachyon_sampling_available,
        py_spy_available=py_spy_available,
        py_spy_path=py_spy_path,
        external_stack_mechanisms=tuple(mechanisms),
        limitations=tuple(limitations),
    )
