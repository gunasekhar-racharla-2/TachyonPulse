"""Runtime capability discovery for Python, OS, and profiling APIs."""

from __future__ import annotations

import ctypes
import importlib.util
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

# Flip to True only once a verified Python 3.15 profiling.sampling adapter is implemented.
TACHYON_SAMPLING_ADAPTER_IMPLEMENTED = False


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
    tachyon_sampling_implemented: bool
    py_spy_available: bool
    py_spy_path: str | None
    py_spy_version: str | None
    is_elevated: bool
    in_process_stack_mechanisms: tuple[str, ...]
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
            "tachyon_sampling_implemented": self.tachyon_sampling_implemented,
            "py_spy_available": self.py_spy_available,
            "py_spy_path": self.py_spy_path,
            "py_spy_version": self.py_spy_version,
            "is_elevated": self.is_elevated,
            "in_process_stack_mechanisms": list(self.in_process_stack_mechanisms),
            "external_stack_mechanisms": list(self.external_stack_mechanisms),
            "limitations": list(self.limitations),
        }


def _module_exists(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ModuleNotFoundError, ValueError):
        return False


def _detect_is_elevated() -> bool:
    """Return True if the current process has OS administrator/root privileges."""
    try:
        if sys.platform == "win32":
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        if hasattr(os, "geteuid"):
            return os.geteuid() == 0
    except (AttributeError, OSError):
        return False
    return False


def _probe_py_spy_version(py_spy_path: str) -> str | None:
    """Safely query `py-spy --version` with a short timeout."""
    try:
        proc = subprocess.run(
            [py_spy_path, "--version"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode == 0:
            line = (proc.stdout or proc.stderr or "").strip().splitlines()
            return line[0].strip()[:80] if line else None
    except (OSError, subprocess.SubprocessError):
        return None
    return None


@lru_cache(maxsize=1)
def detect_capabilities() -> CapabilityReport:
    """Probe available Python, OS, and profiling mechanisms without assuming support."""
    psutil_available = _module_exists("psutil")
    sys_monitoring_available = hasattr(sys, "monitoring")
    sys_current_frames_available = hasattr(sys, "_current_frames")
    sys_remote_exec_available = hasattr(sys, "remote_exec")
    tachyon_sampling_available = _module_exists("profiling.sampling")
    tachyon_sampling_implemented = TACHYON_SAMPLING_ADAPTER_IMPLEMENTED
    py_spy_path = shutil.which("py-spy")
    py_spy_available = py_spy_path is not None
    py_spy_version = _probe_py_spy_version(py_spy_path) if py_spy_path else None
    is_elevated = _detect_is_elevated()
    platform_system = platform.system()
    python_version = platform.python_version()

    in_process_mechanisms: list[str] = []
    if sys_current_frames_available:
        in_process_mechanisms.append("self_current_frames")

    # Preserve existing `external_stack_mechanisms` entries for backward compatibility.
    mechanisms: list[str] = list(in_process_mechanisms)
    if tachyon_sampling_available and tachyon_sampling_implemented:
        mechanisms.append("tachyon_profiling_sampling")
    if py_spy_available:
        mechanisms.append("py_spy")

    limitations: list[str] = []
    if not tachyon_sampling_available:
        limitations.append(
            f"Python 3.15 Tachyon API (profiling.sampling) is unavailable on Python {python_version}."
        )
    elif not tachyon_sampling_implemented:
        limitations.append(
            "Python 3.15 profiling.sampling was detected, but the TachyonPulse runtime adapter is not yet implemented; falling back to py-spy if available."
        )
    if not py_spy_available and not (tachyon_sampling_available and tachyon_sampling_implemented):
        if platform_system == "Windows":
            limitations.append(
                "No external PID stack sampler is active; external PIDs support metadata/resource inspection only. "
                "To enable external sampling on 64-bit Windows (Python 3.14+), install py-spy (>=0.4.2) on PATH and run as Administrator when attaching to other processes."
            )
        else:
            limitations.append(
                "No non-invasive out-of-process external PID stack sampler (profiling.sampling or py-spy) is available; external PIDs support metadata/resource inspection only."
            )
    elif py_spy_available and platform_system == "Windows" and not is_elevated:
        limitations.append(
            "py-spy is installed, but the backend is not running elevated; Windows may deny external PID stack attachment without Administrator privileges."
        )
    if sys_remote_exec_available:
        limitations.append(
            "sys.remote_exec (PEP 768) is present for same-version code injection, but is not used as an out-of-process zero-overhead sampler."
        )

    return CapabilityReport(
        python_version=python_version,
        python_implementation=platform.python_implementation(),
        platform_system=platform_system,
        platform_release=platform.release(),
        architecture=platform.machine(),
        pid=os.getpid(),
        sqlite_version=sqlite3.sqlite_version,
        psutil_available=psutil_available,
        sys_monitoring_available=sys_monitoring_available,
        sys_current_frames_available=sys_current_frames_available,
        sys_remote_exec_available=sys_remote_exec_available,
        tachyon_sampling_available=tachyon_sampling_available,
        tachyon_sampling_implemented=tachyon_sampling_implemented,
        py_spy_available=py_spy_available,
        py_spy_path=py_spy_path,
        py_spy_version=py_spy_version,
        is_elevated=is_elevated,
        in_process_stack_mechanisms=tuple(in_process_mechanisms),
        external_stack_mechanisms=tuple(mechanisms),
        limitations=tuple(limitations),
    )
