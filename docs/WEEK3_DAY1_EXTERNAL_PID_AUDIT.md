# TachyonPulse — Week 3, Day 1: External PID Profiling Compatibility Audit

**Date:** 2026-12-24
**Baseline Commit:** `f22bf26a826d551c09512de9f9f9c84c195b4564` (`main`)
**Environment:** Windows 11 (`10.0.26300`, 64-bit), CPython `3.14.2` (`AMD64`, standard non-elevated user), SQLite `3.50.4`, `psutil 7.2.2`.

## 1. Current Environment Capability Matrix

| Capability | Status on Windows / CPython `3.14.2` | Details |
| :--- | :---: | :--- |
| Python Process Discovery & Metadata | **Available** | `psutil 7.2.2` (`pid`, `ppid`, CPU, RSS/VMS, threads, uptime, status, role-based redaction) |
| In-Process Thread Stack Sampling | **Available** | `sys._current_frames()` + `ThreadProfiler` (local FastAPI worker only) |
| In-Process Async / Event-Loop Profiling | **Available** | `asyncio` tasks, coroutine names, lag & blocker detection (`AsyncProfiler`) |
| In-Process `cProfile` Capture | **Available** | On-demand bounded capture with overhead disclosure (`CProfileRunner`) |
| `sys.monitoring` (PEP 669) | Present (unused) | Available in CPython `3.14.2` for in-process event monitoring only |
| `sys.remote_exec` (PEP 768) | Present (**not used**) | Code-injection API with no return channel or execution-timing guarantee; intentionally excluded as a zero-overhead sampler |
| Python 3.15 `profiling.sampling` (Tachyon, PEP 799) | **Unavailable** | Not present on CPython `3.14.2`; adapter not yet implemented (`tachyon_sampling_implemented=false`) |
| `py-spy` External Sampler | **Not installed** | Not on `PATH` and not in `backend/.venv`. Official docs confirm `py-spy >= 0.4.2` supports 64-bit Windows Python `3.14` when run as Administrator |

*(Installed interpreters detected via `py --list`: only Python `3.14` 64-bit.)*

## 2. Defects & Gaps Found During Audit

1. **False-Positive Python 3.15 Capability Flag:** `ExternalPidProfiler._determine_stack_support()` returned `stack_sampling_supported=True` for `profiling.sampling` whenever detected, even though `collect_stack_samples()` does not yet implement the `tachyon_profiling_sampling` adapter and raises `501 UnsupportedAttachmentError`.
2. **Unbounded `py-spy` Subprocess Error Handling:** `_sample_with_py_spy()` did not catch `TimeoutError` (leaving the subprocess running and returning HTTP `500`), `FileNotFoundError`/`OSError`, `json.JSONDecodeError`, or non-list/malformed JSON payloads.
3. **Missing Privilege & Version Visibility:** `/api/v1/capabilities` and `CapabilitiesNotice` did not report OS privilege elevation (`is_elevated`), `py-spy` version, `tachyon_sampling_implemented`, or distinguish `in_process_stack_mechanisms` from external mechanisms.

## 3. Minimal Safe Improvements Implemented

- **`backend/app/core/capabilities.py`:** Added backward-compatible fields `tachyon_sampling_implemented` (`False`), `py_spy_version`, `is_elevated`, and `in_process_stack_mechanisms` (keeping `external_stack_mechanisms` intact). Updated limitation strings to give actionable Windows `py-spy (>=0.4.2)` and Administrator elevation guidance.
- **`backend/app/profiler/external_pid.py`:**
  - Updated `_determine_stack_support()` so `tachyon_profiling_sampling` is reported supported **only** when both available **and** implemented; otherwise falls back honestly to `py-spy` (with `redact_sensitive_paths()` on `py_spy_path`) or returns `False` with an actionable reason.
  - Hardened `_sample_with_py_spy()` to terminate/reap `py-spy` subprocesses safely with a bounded wait timeout on both `TimeoutError` and `asyncio.CancelledError` (re-raising cancellation), redact sensitive filesystem paths from launch errors, stderr, and frame filenames via `redact_sensitive_paths()`, reject non-dict entries and `bool` `line`/`thread_id` values, cap returned threads (`256`) and string lengths (`filename <= 512`, `function`/`thread_name <= 256`), and return structured `UnsupportedAttachmentError` (`501`), `ProcessNotFoundError` (`404`), or Windows-aware `ProcessAccessDeniedError` (`403`).
- **`frontend/src/types/telemetry.ts` & `frontend/src/components/CapabilitiesNotice.tsx`:** Added optional/nullable additive capability fields, guarded `Privilege` rendering with `typeof capabilities.is_elevated === "boolean"`, and displayed `py-spy` version and `"detected (adapter pending)"` when Python 3.15 `profiling.sampling` is present without an implemented adapter.
- **No new dependencies added;** zero authentication, authorization, redaction, SSRF, or WebSocket controls modified.

## 4. Remaining Limitations

1. Out-of-process stack-frame sampling still requires installing `py-spy >= 0.4.2` on 64-bit Windows (typically elevated as Administrator) or running on Python 3.15 once a real `profiling.sampling` adapter is built.
2. Asyncio task/coroutine state inspection remains in-process only.
3. `py-spy` live execution against an external Windows PID could not be run end-to-end here because `py-spy` is not installed and the session is non-elevated; `_sample_with_py_spy()` parsing, timeout cleanup, malformed output, and permission-denied handling are covered via unit tests with mocked subprocesses.
