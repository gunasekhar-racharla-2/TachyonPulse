"""External PID discovery, validation, metadata, and stack sampling adapter."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
import traceback
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

import psutil

from app.core.audit import emit_security_audit
from app.core.capabilities import detect_capabilities
from app.core.exceptions import (
    AuthorizationError,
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
    UserResponse,
)
from app.profiler.flamegraph import build_flamegraph_from_stack_samples

_PYTHON_NAME_PREFIXES = ("python", "pypy", "uvicorn", "gunicorn", "pytest", "py.exe", "pyw.exe")
_SENSITIVE_ARG_NAMES = (
    "password",
    "passwd",
    "secret",
    "token",
    "api-key",
    "api_key",
    "apikey",
    "auth",
    "credential",
    "private-key",
    "private_key",
)
_SENSITIVE_KV_RE = re.compile(
    r"(?i)\b([A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|TOKEN|API_KEY|APIKEY|AUTH|CREDENTIAL)[A-Z0-9_]*)=([^\s]+)"
)
_SENSITIVE_FLAG_EQ_RE = re.compile(
    r"(?i)^(--?(?:password|passwd|secret|token|api-key|api_key|apikey|auth|credential|private-key|private_key))=(.+)$"
)
_URL_CREDS_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:/\s@]+:)([^@\s]+)(@)")
_WIN_USER_PATH_RE = re.compile(r"(?i)[A-Za-z]:\\+Users\\+[^\\\s/\"']+")
_POSIX_USER_PATH_RE = re.compile(r"/(?:home|Users)/[^/\s\"']+")


def redact_sensitive_paths(value: str) -> str:
    """Replace local OS user home directory paths with `<user-home>`."""
    out = _WIN_USER_PATH_RE.sub(r"<user-home>", value)
    out = _POSIX_USER_PATH_RE.sub(r"<user-home>", out)
    return out


def redact_cli_arg(arg: str, *, redact_paths: bool = True) -> str:
    """Scrub secret values, URL passwords, and optionally user paths from a CLI token."""
    out = arg
    m_flag = _SENSITIVE_FLAG_EQ_RE.match(out)
    if m_flag:
        out = f"{m_flag.group(1)}=<redacted>"
    out = _SENSITIVE_KV_RE.sub(r"\1=<redacted>", out)
    out = _URL_CREDS_RE.sub(r"\1<redacted>\3", out)
    if redact_paths:
        out = redact_sensitive_paths(out)
    return out


def redact_cmdline(cmdline: list[str], *, redact_paths: bool = True) -> list[str]:
    """Redact sensitive CLI flag arguments (both `--flag=val` and `--flag val`) and paths."""
    redacted: list[str] = []
    redact_next = False
    for token in cmdline:
        if redact_next:
            redacted.append("<redacted>")
            redact_next = False
            continue
        lowered = token.lower().lstrip("-")
        if "=" not in token and any(
            lowered == key or lowered.endswith(f"-{key}") or lowered.endswith(f"_{key}")
            for key in _SENSITIVE_ARG_NAMES
        ):
            redacted.append(redact_sensitive_paths(token) if redact_paths else token)
            redact_next = True
            continue
        redacted.append(redact_cli_arg(token, redact_paths=redact_paths))
    return redacted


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
        try:
            self._current_username = psutil.Process(self._current_pid).username()
        except psutil.Error:
            self._current_username = None
        self._cache_lock = threading.Lock()
        self._static_meta_cache: OrderedDict[
            tuple[int, float], tuple[int | None, str | None, list[str], str | None, str | None]
        ] = OrderedDict()
        self._proc_cpu_cache: OrderedDict[int, tuple[psutil.Process, float]] = OrderedDict()

    @staticmethod
    def _deny_pid_access(
        caller: UserResponse,
        pid: int,
        reason: str,
        *,
        from_exc: Exception | None = None,
    ) -> None:
        emit_security_audit(
            "suspicious_process_access",
            f"Blocked unauthorized PID inspection ({reason}).",
            level=logging.WARNING,
            actor_id=caller.id,
            resource_type="process",
            resource_id=str(pid),
            outcome="denied",
            role=caller.role,
            reason=reason,
        )
        err = AuthorizationError(
            "Access to inspect this target PID is denied by security policy.",
            details={"pid": pid, "role": caller.role},
        )
        if from_exc is not None:
            raise err from from_exc
        raise err

    def ensure_pid_authorized(
        self,
        pid: int,
        *,
        caller: UserResponse | None,
        allow_external: bool = True,
        allowed_pids: list[int] | None = None,
    ) -> None:
        """Enforce PID inspection policy cleanly without allowing PID existence enumeration."""
        if pid <= 0:
            raise InvalidPidError(
                f"PID must be a positive integer, received {pid}.",
                details={"pid": pid},
            )
        if caller is None or caller.role == "admin":
            return

        explicit_allow = set(allowed_pids or [])
        if pid == self._current_pid or pid in explicit_allow:
            return

        if caller.role == "viewer" or not allow_external:
            self._deny_pid_access(caller, pid, "role_or_external_policy_disabled")

        # Operator with external monitoring enabled: still block non-owned/system PIDs uniformly
        # without revealing existence differences across missing vs protected PIDs.
        try:
            proc = psutil.Process(pid)
            proc_user = self._safe_call(proc.username)
            if (
                self._current_username
                and proc_user
                and proc_user.lower() != self._current_username.lower()
            ):
                self._deny_pid_access(caller, pid, "cross_os_user_process")
        except psutil.AccessDenied as exc:
            self._deny_pid_access(caller, pid, "os_access_denied", from_exc=exc)
        except psutil.NoSuchProcess as exc:
            self._deny_pid_access(caller, pid, "nonexistent_external_pid", from_exc=exc)

    def _is_summary_visible(
        self,
        summary: ProcessSummary,
        *,
        caller: UserResponse | None,
        allow_external: bool,
        allowed_pids: list[int] | None,
    ) -> bool:
        if caller is None or caller.role == "admin":
            return True
        explicit_allow = set(allowed_pids or [])
        if summary.is_current_process or summary.pid in explicit_allow:
            return True
        if caller.role == "viewer" or not allow_external:
            return False
        if not summary.accessible:
            return False
        if (
            self._current_username
            and summary.username
            and summary.username.lower() != self._current_username.lower()
        ):
            return False
        return True

    @staticmethod
    def redact_summary(
        summary: ProcessSummary,
        *,
        caller: UserResponse | None,
        redact_sensitive: bool = True,
    ) -> ProcessSummary:
        """Apply role-based redaction of sensitive CLI args, paths, and usernames."""
        if caller is not None and caller.role == "admin":
            return summary
        if caller is None and not redact_sensitive:
            return summary
        if caller is not None and caller.role == "viewer":
            return summary.model_copy(
                update={
                    "username": "<redacted>" if summary.username else None,
                    "cmdline_preview": f"{summary.name} <redacted>" if summary.cmdline_preview else None,
                }
            )
        # Non-admin operator or redacted mode: scrub secrets and local home paths
        clean_preview = (
            " ".join(redact_cmdline(summary.cmdline_preview.split(" "), redact_paths=True))[:200]
            if summary.cmdline_preview
            else None
        )
        return summary.model_copy(
            update={
                "username": "<redacted>" if caller is not None and summary.username else summary.username,
                "cmdline_preview": clean_preview,
            }
        )

    @staticmethod
    def redact_metadata(
        metadata: ProcessMetadata,
        *,
        caller: UserResponse | None,
        redact_sensitive: bool = True,
    ) -> ProcessMetadata:
        """Redact sensitive arguments, environment secrets, usernames, and paths for non-admins."""
        if caller is not None and caller.role == "admin":
            return metadata
        if caller is None and not redact_sensitive:
            return metadata
        if caller is not None and caller.role == "viewer":
            return metadata.model_copy(
                update={
                    "exe": redact_sensitive_paths(metadata.exe) if metadata.exe else None,
                    "cwd": "<redacted>",
                    "username": "<redacted>",
                    "cmdline": [Path(metadata.cmdline[0]).name, "<redacted>"] if metadata.cmdline else [],
                }
            )
        return metadata.model_copy(
            update={
                "exe": redact_sensitive_paths(metadata.exe) if metadata.exe else None,
                "cwd": redact_sensitive_paths(metadata.cwd) if metadata.cwd and caller is None else ("<redacted>" if caller is not None else None),
                "username": "<redacted>" if caller is not None and metadata.username else metadata.username,
                "cmdline": redact_cmdline(metadata.cmdline, redact_paths=True),
            }
        )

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

        if caps.tachyon_sampling_available and caps.tachyon_sampling_implemented:
            return True, "tachyon_profiling_sampling", "Python 3.15 Tachyon out-of-process sampler available."
        if caps.py_spy_available:
            safe_path = redact_sensitive_paths(caps.py_spy_path or "py-spy")
            elev_note = (
                " (backend is not elevated; Windows may require Administrator privileges)"
                if caps.platform_system == "Windows" and not caps.is_elevated
                else ""
            )
            return True, "py_spy", f"External sampling via py-spy ({safe_path}){elev_note}."

        if caps.tachyon_sampling_available and not caps.tachyon_sampling_implemented:
            reason = (
                f"Python {caps.python_version} provides profiling.sampling, but the TachyonPulse "
                "runtime adapter is not yet implemented and py-spy is not installed on PATH."
            )
        elif caps.platform_system == "Windows":
            reason = (
                f"External stack attachment is unsupported on Python {caps.python_version} "
                "(Windows) without py-spy (>=0.4.2) installed on PATH or an implemented "
                "Python 3.15 profiling.sampling adapter. Run elevated if Windows denies access."
            )
        else:
            reason = (
                f"External stack attachment is unsupported on Python {caps.python_version} "
                f"({caps.platform_system}) without Python 3.15 profiling.sampling or py-spy installed."
            )
        return False, None, reason

    def list_python_processes(
        self,
        *,
        limit: int = 100,
        include_inaccessible: bool = True,
        caller: UserResponse | None = None,
        allow_external: bool = True,
        allowed_pids: list[int] | None = None,
        redact_sensitive: bool = True,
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
        filtered = [
            self.redact_summary(item, caller=caller, redact_sensitive=redact_sensitive)
            for item in results
            if self._is_summary_visible(
                item,
                caller=caller,
                allow_external=allow_external,
                allowed_pids=allowed_pids,
            )
        ]
        filtered.sort(key=lambda item: (not item.is_current_process, item.pid))
        return filtered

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
    async def _terminate_subprocess(proc: asyncio.subprocess.Process, *, timeout: float = 2.0) -> None:
        """Best-effort terminate and bounded reap of an external profiler subprocess."""
        try:
            proc.kill()
        except OSError:
            pass
        try:
            await asyncio.wait_for(proc.wait(), timeout=timeout)
        except (TimeoutError, OSError):
            pass

    @staticmethod
    async def _sample_with_py_spy(*, pid: int, max_frames: int) -> StackSampleSnapshot:
        max_threads = 256
        max_filename_len = 512
        max_symbol_len = 256

        py_spy = shutil.which("py-spy")
        if not py_spy:
            raise UnsupportedAttachmentError(
                "py-spy executable was not found on PATH.",
                details={"pid": pid},
            )
        t0 = time.perf_counter()
        try:
            proc = await asyncio.create_subprocess_exec(
                py_spy,
                "dump",
                "--pid",
                str(pid),
                "--json",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except (FileNotFoundError, OSError) as exc:
            safe_exc = redact_sensitive_paths(str(exc))
            raise UnsupportedAttachmentError(
                f"Failed to launch py-spy for PID {pid}: {safe_exc}",
                details={"pid": pid},
            ) from exc

        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)
        except asyncio.CancelledError:
            await ExternalPidProfiler._terminate_subprocess(proc, timeout=2.0)
            raise
        except TimeoutError as exc:
            await ExternalPidProfiler._terminate_subprocess(proc, timeout=2.0)
            raise UnsupportedAttachmentError(
                f"py-spy timed out after 5.0s while sampling PID {pid}.",
                details={"pid": pid, "timeout_seconds": 5.0},
            ) from exc

        if proc.returncode != 0:
            raw_err = stderr.decode("utf-8", errors="replace").strip()
            err_msg = redact_sensitive_paths(raw_err)
            lowered_err = raw_err.lower()
            if "permission" in lowered_err or "access is denied" in lowered_err:
                hint = (
                    " Run TachyonPulse as Administrator to attach on Windows."
                    if sys.platform == "win32"
                    else " Ensure matching user privileges or ptrace permissions."
                )
                raise ProcessAccessDeniedError(
                    f"py-spy permission error attaching to PID {pid}: {err_msg}.{hint}",
                    details={"pid": pid},
                )
            if "no such process" in lowered_err or not psutil.pid_exists(pid):
                raise ProcessNotFoundError(
                    f"Target PID {pid} exited during py-spy attachment.",
                    details={"pid": pid},
                )
            raise UnsupportedAttachmentError(
                f"py-spy failed for PID {pid}: {err_msg or 'unknown error'}",
                details={"pid": pid, "returncode": proc.returncode},
            )

        try:
            parsed = json.loads(stdout.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            raise UnsupportedAttachmentError(
                f"py-spy returned malformed JSON output for PID {pid}.",
                details={"pid": pid},
            ) from exc

        if not isinstance(parsed, list):
            raise UnsupportedAttachmentError(
                f"py-spy returned unexpected output schema for PID {pid} (expected JSON array).",
                details={"pid": pid, "actual_type": type(parsed).__name__},
            )

        thread_samples: list[ThreadStackSample] = []
        for entry in parsed[:max_threads]:
            if not isinstance(entry, dict):
                raise UnsupportedAttachmentError(
                    f"py-spy returned invalid thread entry for PID {pid} (expected JSON object).",
                    details={"pid": pid},
                )
            raw_frames = entry.get("frames")
            if raw_frames is None:
                frame_list: list[object] = []
            elif isinstance(raw_frames, list):
                frame_list = raw_frames
            else:
                raise UnsupportedAttachmentError(
                    f"py-spy returned invalid frames schema for PID {pid} (expected JSON array).",
                    details={"pid": pid},
                )
            frames: list[StackFrame] = []
            for f in frame_list[:max_frames]:
                if not isinstance(f, dict):
                    raise UnsupportedAttachmentError(
                        f"py-spy returned invalid stack frame entry for PID {pid} (expected JSON object).",
                        details={"pid": pid},
                    )
                raw_line = f.get("line", 0)
                if isinstance(raw_line, bool):
                    raise UnsupportedAttachmentError(
                        f"py-spy returned boolean line number for PID {pid}.",
                        details={"pid": pid},
                    )
                try:
                    lineno = int(raw_line) if raw_line is not None else 0
                except (TypeError, ValueError) as exc:
                    raise UnsupportedAttachmentError(
                        f"py-spy returned invalid line number for PID {pid}.",
                        details={"pid": pid},
                    ) from exc
                raw_filename = f.get("filename")
                raw_func = f.get("name")
                frames.append(
                    StackFrame(
                        filename=redact_sensitive_paths(str(raw_filename or "<unknown>"))[:max_filename_len],
                        lineno=max(0, lineno),
                        function=str(raw_func or "<unknown>")[:max_symbol_len],
                        code_line=None,
                    )
                )
            raw_tid = entry.get("thread_id", 0)
            if isinstance(raw_tid, bool):
                raise UnsupportedAttachmentError(
                    f"py-spy returned boolean thread_id for PID {pid}.",
                    details={"pid": pid},
                )
            try:
                thread_id = int(raw_tid) if raw_tid is not None else 0
            except (TypeError, ValueError) as exc:
                raise UnsupportedAttachmentError(
                    f"py-spy returned invalid thread_id for PID {pid}.",
                    details={"pid": pid},
                ) from exc
            raw_tname = entry.get("thread_name")
            thread_samples.append(
                ThreadStackSample(
                    thread_id=thread_id,
                    thread_name=str(raw_tname)[:max_symbol_len] if raw_tname is not None else None,
                    frames=frames,
                )
            )
        return StackSampleSnapshot(
            sampled_at=datetime.now(timezone.utc),
            sample_duration_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            threads=thread_samples,
        )
