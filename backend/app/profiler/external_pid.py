"""External PID discovery, validation, metadata, and stack sampling adapter."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import threading
import time
import traceback
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

import psutil

from app.core.capabilities import detect_capabilities
from app.core.exceptions import (
    InvalidPidError,
    ProcessAccessDeniedError,
    ProcessNotFoundError,
    UnsupportedAttachmentError,
)
from app.models.schemas import (
    ProcessMetadata,
    ProcessSummary,
    StackFrame,
    StackSampleBatch,
    StackSampleSnapshot,
    ThreadStackSample,
)
from app.profiler.flamegraph import build_flamegraph_from_stack_samples

_PYTHON_NAME_PREFIXES = ("python", "pypy", "uvicorn", "gunicorn", "pytest", "py.exe", "pyw.exe")


def _looks_like_python_process(name: str, exe: str | None, cmdline: list[str]) -> bool:
    lowered_name = name.lower()
    if any(lowered_name.startswith(prefix) for prefix in _PYTHON_NAME_PREFIXES):
        return True
    if exe and "python" in Path(exe).name.lower():
        return True
    if cmdline:
        first_arg = Path(cmdline[0]).name.lower()
        if any(first_arg.startswith(prefix) for prefix in _PYTHON_NAME_PREFIXES):
            return True
    return False


class ExternalPidProfiler:
    """Discovers Python processes, inspects metadata, and collects supported stack samples."""

    def __init__(self) -> None:
        self._current_pid = os.getpid()
        self._cache_lock = threading.Lock()
        self._static_meta_cache: OrderedDict[
            tuple[int, float], tuple[int | None, str | None, list[str], str | None, str | None]
        ] = OrderedDict()
        self._proc_cpu_cache: OrderedDict[int, tuple[psutil.Process, float]] = OrderedDict()

    def _reuse_cached_process(self, proc: psutil.Process, create_time: float) -> psutil.Process:
        """Reuse cached psutil.Process instance per PID/create_time so CPU deltas stay meaningful."""
        with self._cache_lock:
            cached = self._proc_cpu_cache.get(proc.pid)
            if cached is not None:
                cached_proc, cached_ct = cached
                if abs(cached_ct - create_time) < 1e-3:
                    self._proc_cpu_cache.move_to_end(proc.pid)
                    return cached_proc
            self._proc_cpu_cache[proc.pid] = (proc, create_time)
            self._proc_cpu_cache.move_to_end(proc.pid)
            while len(self._proc_cpu_cache) > 256:
                self._proc_cpu_cache.popitem(last=False)
            return proc

    def validate_pid(self, pid: int) -> psutil.Process:
        """Validate PID format, existence, and basic OS inspectability."""
        if pid <= 0:
            raise InvalidPidError(
                f"PID must be a positive integer, received {pid}.",
                details={"pid": pid},
            )
        if not psutil.pid_exists(pid):
            raise ProcessNotFoundError(
                f"Process with PID {pid} was not found.",
                details={"pid": pid},
            )
        try:
            proc = psutil.Process(pid)
            # Probe status/name to verify handle & basic read permissions early.
            proc.status()
            proc.name()
            return proc
        except psutil.NoSuchProcess as exc:
            raise ProcessNotFoundError(
                f"Process with PID {pid} terminated before inspection.",
                details={"pid": pid},
            ) from exc
        except psutil.AccessDenied as exc:
            raise ProcessAccessDeniedError(
                f"Insufficient OS permissions to inspect PID {pid}.",
                details={"pid": pid},
            ) from exc

    def _determine_stack_support(self, pid: int, is_python: bool) -> tuple[bool, str | None, str]:
        caps = detect_capabilities()
        if pid == self._current_pid:
            if caps.sys_current_frames_available:
                return True, "self_current_frames", "In-process sampling via sys._current_frames()."
            return False, None, "sys._current_frames() is unavailable in this interpreter."

        if not is_python:
            return False, None, "Target PID does not appear to be a Python process."

        if caps.tachyon_sampling_available:
            return True, "tachyon_profiling_sampling", "Python 3.15 Tachyon out-of-process sampler available."
        if caps.py_spy_available:
            return True, "py_spy", f"External sampling via py-spy ({caps.py_spy_path})."

        return (
            False,
            None,
            (
                f"External stack attachment is unsupported on Python {caps.python_version} "
                f"({caps.platform_system}) without Python 3.15 profiling.sampling or py-spy installed."
            ),
        )

    def list_python_processes(
        self,
        *,
        limit: int = 100,
        include_inaccessible: bool = True,
    ) -> list[ProcessSummary]:
        """Discover running Python processes using fast two-stage psutil filtering."""
        results: list[ProcessSummary] = []

        for proc in psutil.process_iter(attrs=["pid", "name"]):
            if len(results) >= limit:
                break
            info = getattr(proc, "info", None) or {}
            pid = info.get("pid") or proc.pid
            if pid <= 0:
                continue
            name = info.get("name") or ""
            lowered_name = name.lower()

            # Fast pre-filter: skip non-Python OS processes before querying heavy attributes.
            if name and not any(lowered_name.startswith(prefix) for prefix in _PYTHON_NAME_PREFIXES):
                continue

            try:
                with proc.oneshot():
                    resolved_name = name or proc.name()
                    exe = self._safe_call(proc.exe)
                    cmdline = self._safe_call(proc.cmdline) or []
                    if not _looks_like_python_process(resolved_name, exe, cmdline):
                        continue

                    status = str(proc.status())
                    username = self._safe_call(proc.username)
                    create_time = float(proc.create_time())
                    ppid = self._safe_call(proc.ppid)
                    num_threads = int(proc.num_threads())
                    mem_info = proc.memory_info()
                    cpu_proc = self._reuse_cached_process(proc, create_time)
                    cpu_pct = round(float(cpu_proc.cpu_percent(interval=None)), 2)

                rss = int(mem_info.rss) if mem_info is not None else None
                cmd_preview = " ".join(cmdline)[:200] if cmdline else None
                results.append(
                    ProcessSummary(
                        pid=pid,
                        ppid=ppid,
                        name=resolved_name,
                        status=status,
                        is_current_process=(pid == self._current_pid),
                        accessible=True,
                        username=username,
                        cpu_percent=cpu_pct,
                        memory_rss_bytes=rss,
                        num_threads=num_threads,
                        create_time_epoch=create_time,
                        cmdline_preview=cmd_preview,
                    )
                )
            except psutil.NoSuchProcess:
                continue
            except psutil.AccessDenied as exc:
                if include_inaccessible:
                    proc_name = name or "protected-process"
                    if "python" in proc_name.lower():
                        results.append(
                            ProcessSummary(
                                pid=pid,
                                name=proc_name,
                                status="restricted",
                                is_current_process=(pid == self._current_pid),
                                accessible=False,
                                access_error=str(exc) or "Access denied",
                            )
                        )
            except psutil.Error:
                continue

        # Ensure current process always appears first for convenience.
        results.sort(key=lambda item: (not item.is_current_process, item.pid))
        return results

    def get_process_metadata(self, pid: int) -> ProcessMetadata:
        """Capture detailed metadata and attachment capability for a target PID."""
        proc = self.validate_pid(pid)
        try:
            with proc.oneshot():
                name = proc.name()
                status = str(proc.status())
                create_time = float(proc.create_time())
                num_threads = int(proc.num_threads())
                cpu_proc = self._reuse_cached_process(proc, create_time)
                cpu_percent = float(cpu_proc.cpu_percent(interval=None))
                mem_info = proc.memory_info()
                mem_percent = float(proc.memory_percent())

                cache_key = (pid, create_time)
                with self._cache_lock:
                    cached = self._static_meta_cache.get(cache_key)
                    if cached is not None:
                        self._static_meta_cache.move_to_end(cache_key)
                if cached is not None:
                    ppid, exe, cmdline, cwd, username = cached
                else:
                    ppid = proc.ppid()
                    exe = self._safe_call(proc.exe)
                    cmdline = self._safe_call(proc.cmdline) or []
                    cwd = self._safe_call(proc.cwd)
                    username = self._safe_call(proc.username)
                    with self._cache_lock:
                        self._static_meta_cache[cache_key] = (ppid, exe, cmdline, cwd, username)
                        if len(self._static_meta_cache) > 128:
                            self._static_meta_cache.popitem(last=False)
        except psutil.NoSuchProcess as exc:
            raise ProcessNotFoundError(
                f"Process with PID {pid} terminated during metadata capture.",
                details={"pid": pid},
            ) from exc
        except psutil.AccessDenied as exc:
            raise ProcessAccessDeniedError(
                f"Access denied when reading metadata for PID {pid}.",
                details={"pid": pid},
            ) from exc

        is_python = _looks_like_python_process(name, exe, cmdline)
        supported, mechanism, reason = self._determine_stack_support(pid, is_python)

        return ProcessMetadata(
            pid=pid,
            ppid=ppid,
            name=name,
            exe=exe,
            cmdline=cmdline,
            cwd=cwd,
            status=status,
            username=username,
            create_time_epoch=create_time,
            uptime_seconds=round(max(0.0, time.time() - create_time), 3),
            num_threads=num_threads,
            cpu_percent=round(cpu_percent, 2),
            memory_rss_bytes=int(mem_info.rss),
            memory_vms_bytes=int(mem_info.vms),
            memory_percent=round(mem_percent, 3),
            is_python_process=is_python,
            is_current_process=(pid == self._current_pid),
            stack_sampling_supported=supported,
            stack_sampling_mechanism=mechanism,
            stack_sampling_reason=reason,
        )

    @staticmethod
    def _safe_call(fn):
        try:
            return fn()
        except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
            return None

    async def collect_stack_samples(
        self,
        pid: int,
        *,
        sample_count: int = 3,
        interval_ms: int = 100,
        max_frames: int = 32,
    ) -> StackSampleBatch:
        """Collect bounded stack samples using a verified platform mechanism."""
        metadata = self.get_process_metadata(pid)
        if not metadata.stack_sampling_supported or metadata.stack_sampling_mechanism is None:
            raise UnsupportedAttachmentError(
                metadata.stack_sampling_reason
                or f"Stack sampling is unsupported for PID {pid}.",
                details={
                    "pid": pid,
                    "is_current_process": metadata.is_current_process,
                    "is_python_process": metadata.is_python_process,
                    "capabilities": detect_capabilities().to_dict(),
                },
            )

        mechanism = metadata.stack_sampling_mechanism
        t_start = time.perf_counter()
        samples: list[StackSampleSnapshot] = []

        for idx in range(sample_count):
            # Re-verify target process liveness before each sample.
            self.validate_pid(pid)

            if mechanism == "self_current_frames":
                snapshot = self._sample_self_frames(max_frames=max_frames)
            elif mechanism == "py_spy":
                snapshot = await self._sample_with_py_spy(pid=pid, max_frames=max_frames)
            else:
                raise UnsupportedAttachmentError(
                    f"Stack sampling mechanism '{mechanism}' is not implemented for this runtime.",
                    details={"pid": pid, "mechanism": mechanism},
                )

            samples.append(snapshot)
            if idx < sample_count - 1:
                await asyncio.sleep(interval_ms / 1000.0)

        total_duration_ms = round((time.perf_counter() - t_start) * 1000.0, 3)
        return StackSampleBatch(
            pid=pid,
            mechanism=mechanism,
            requested_samples=sample_count,
            collected_samples=len(samples),
            interval_ms=interval_ms,
            total_duration_ms=total_duration_ms,
            samples=samples,
            flamegraph=build_flamegraph_from_stack_samples(samples, pid=pid),
        )

    @staticmethod
    def _sample_self_frames(*, max_frames: int) -> StackSampleSnapshot:
        t0 = time.perf_counter()
        thread_names = {t.ident: t.name for t in threading.enumerate() if t.ident is not None}
        raw_frames = sys._current_frames()
        thread_samples: list[ThreadStackSample] = []

        for tid, frame in list(raw_frames.items()):
            extracted = traceback.extract_stack(frame, limit=max_frames)
            frames = [
                StackFrame(
                    filename=entry.filename,
                    lineno=entry.lineno,
                    function=entry.name,
                    code_line=entry.line.strip() if entry.line else None,
                )
                for entry in extracted
            ]
            thread_samples.append(
                ThreadStackSample(
                    thread_id=tid,
                    thread_name=thread_names.get(tid),
                    frames=frames,
                )
            )

        return StackSampleSnapshot(
            sampled_at=datetime.now(timezone.utc),
            sample_duration_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            threads=thread_samples,
        )

    @staticmethod
    async def _sample_with_py_spy(*, pid: int, max_frames: int) -> StackSampleSnapshot:
        py_spy = shutil.which("py-spy")
        if not py_spy:
            raise UnsupportedAttachmentError(
                "py-spy executable was not found on PATH.",
                details={"pid": pid},
            )
        t0 = time.perf_counter()
        proc = await asyncio.create_subprocess_exec(
            py_spy,
            "dump",
            "--pid",
            str(pid),
            "--json",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)
        if proc.returncode != 0:
            err_msg = stderr.decode("utf-8", errors="replace").strip()
            if "permission" in err_msg.lower() or "access is denied" in err_msg.lower():
                raise ProcessAccessDeniedError(
                    f"py-spy permission error attaching to PID {pid}: {err_msg}",
                    details={"pid": pid},
                )
            if "no such process" in err_msg.lower() or not psutil.pid_exists(pid):
                raise ProcessNotFoundError(
                    f"Target PID {pid} exited during py-spy attachment.",
                    details={"pid": pid},
                )
            raise UnsupportedAttachmentError(
                f"py-spy failed for PID {pid}: {err_msg or 'unknown error'}",
                details={"pid": pid, "returncode": proc.returncode},
            )

        parsed = json.loads(stdout.decode("utf-8"))
        thread_samples: list[ThreadStackSample] = []
        for entry in parsed:
            frames = [
                StackFrame(
                    filename=f.get("filename", "<unknown>"),
                    lineno=int(f.get("line", 0)),
                    function=f.get("name", "<unknown>"),
                    code_line=None,
                )
                for f in (entry.get("frames") or [])[:max_frames]
            ]
            thread_samples.append(
                ThreadStackSample(
                    thread_id=int(entry.get("thread_id", 0)),
                    thread_name=entry.get("thread_name"),
                    frames=frames,
                )
            )
        return StackSampleSnapshot(
            sampled_at=datetime.now(timezone.utc),
            sample_duration_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            threads=thread_samples,
        )
