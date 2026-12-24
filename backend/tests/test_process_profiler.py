"""Tests for external PID discovery, validation, permission handling, and termination."""

from __future__ import annotations

import os
import subprocess
import sys

import httpx
import psutil
import pytest


async def test_process_discovery_includes_current_process(async_client: httpx.AsyncClient) -> None:
    resp = await async_client.get("/api/v1/processes")
    assert resp.status_code == 200
    processes = resp.json()
    assert len(processes) >= 1
    current = [p for p in processes if p["pid"] == os.getpid()]
    assert len(current) == 1
    assert current[0]["is_current_process"] is True
    assert current[0]["accessible"] is True
    assert "ppid" in current[0]


async def test_pid_validation_errors(async_client: httpx.AsyncClient) -> None:
    # Non-positive PID -> custom InvalidPidError (400)
    resp_zero = await async_client.get("/api/v1/processes/0")
    assert resp_zero.status_code == 400
    assert resp_zero.json()["error"]["code"] == "invalid_pid"

    resp_neg = await async_client.get("/api/v1/processes/-42")
    assert resp_neg.status_code == 400
    assert resp_neg.json()["error"]["code"] == "invalid_pid"

    # Non-integer PID -> FastAPI request validation (422)
    resp_alpha = await async_client.get("/api/v1/processes/notapid")
    assert resp_alpha.status_code == 422
    assert resp_alpha.json()["error"]["code"] == "request_validation_error"

    # Non-existent PID -> ProcessNotFoundError (404)
    resp_missing = await async_client.get("/api/v1/processes/99999999")
    assert resp_missing.status_code == 404
    assert resp_missing.json()["error"]["code"] == "process_not_found"


async def test_self_process_stack_sampling(async_client: httpx.AsyncClient) -> None:
    pid = os.getpid()
    meta_resp = await async_client.get(f"/api/v1/processes/{pid}")
    assert meta_resp.status_code == 200
    meta = meta_resp.json()
    assert meta["is_current_process"] is True
    assert meta["is_python_process"] is True
    assert meta["stack_sampling_supported"] is True
    assert meta["stack_sampling_mechanism"] == "self_current_frames"

    stack_resp = await async_client.post(
        f"/api/v1/processes/{pid}/stack-samples",
        json={"sample_count": 2, "interval_ms": 20, "max_frames": 16},
    )
    assert stack_resp.status_code == 200
    batch = stack_resp.json()
    assert batch["pid"] == pid
    assert batch["mechanism"] == "self_current_frames"
    assert batch["collected_samples"] == 2
    assert len(batch["samples"]) == 2
    assert len(batch["samples"][0]["threads"]) >= 1
    assert len(batch["samples"][0]["threads"][0]["frames"]) >= 1


async def test_external_python_process_metadata_and_termination(
    async_client: httpx.AsyncClient,
) -> None:
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(15)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        meta_resp = await async_client.get(f"/api/v1/processes/{proc.pid}")
        assert meta_resp.status_code == 200
        meta = meta_resp.json()
        assert meta["pid"] == proc.pid
        assert meta["is_current_process"] is False
        assert meta["is_python_process"] is True
        assert meta["memory_rss_bytes"] > 0
        assert meta["num_threads"] >= 1

        # On Python <3.15 without py-spy, external stack attachment must honestly report 501.
        if not meta["stack_sampling_supported"]:
            stack_resp = await async_client.post(
                f"/api/v1/processes/{proc.pid}/stack-samples",
                json={"sample_count": 1, "interval_ms": 50},
            )
            assert stack_resp.status_code == 501
            assert stack_resp.json()["error"]["code"] == "unsupported_external_attachment"
    finally:
        proc.terminate()
        proc.wait(timeout=5)

    # After termination, process lookup must fail with 404.
    after_resp = await async_client.get(f"/api/v1/processes/{proc.pid}")
    assert after_resp.status_code == 404
    assert after_resp.json()["error"]["code"] == "process_not_found"


async def test_process_permission_error_handling(
    async_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_pid = 424242

    monkeypatch.setattr(psutil, "pid_exists", lambda pid: pid == fake_pid)

    class DeniedProcess:
        def __init__(self, pid: int) -> None:
            self.pid = pid

        def status(self) -> str:
            raise psutil.AccessDenied(pid=self.pid)

        def name(self) -> str:
            raise psutil.AccessDenied(pid=self.pid)

    monkeypatch.setattr(psutil, "Process", DeniedProcess)

    resp = await async_client.get(f"/api/v1/processes/{fake_pid}")
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "process_access_denied"


async def test_unimplemented_tachyon_315_does_not_falsely_report_supported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.profiler.external_pid as ext_mod
    from app.core.capabilities import CapabilityReport

    fake_caps = CapabilityReport(
        python_version="3.15.0",
        python_implementation="CPython",
        platform_system="Windows",
        platform_release="11",
        architecture="AMD64",
        pid=100,
        sqlite_version="3.50.4",
        psutil_available=True,
        sys_monitoring_available=True,
        sys_current_frames_available=True,
        sys_remote_exec_available=True,
        tachyon_sampling_available=True,
        tachyon_sampling_implemented=False,
        py_spy_available=False,
        py_spy_path=None,
        py_spy_version=None,
        is_elevated=False,
        in_process_stack_mechanisms=("self_current_frames",),
        external_stack_mechanisms=("self_current_frames",),
        limitations=(),
    )
    monkeypatch.setattr(ext_mod, "detect_capabilities", lambda: fake_caps)

    profiler = ext_mod.ExternalPidProfiler()
    supported, mechanism, reason = profiler._determine_stack_support(os.getpid() + 1000, True)
    assert supported is False
    assert mechanism is None
    assert "not yet implemented" in reason

    # Falls back cleanly to py-spy when available, redacting user paths in stack_sampling_reason.
    fallback_caps = CapabilityReport(
        **{
            **fake_caps.__dict__,
            "py_spy_available": True,
            "py_spy_path": r"C:\Users\alice\tools\py-spy.exe",
            "py_spy_version": "py-spy 0.4.2",
        }
    )
    monkeypatch.setattr(ext_mod, "detect_capabilities", lambda: fallback_caps)
    supported_fb, mechanism_fb, reason_fb = profiler._determine_stack_support(
        os.getpid() + 1000, True
    )
    assert supported_fb is True
    assert mechanism_fb == "py_spy"
    assert "Administrator" in reason_fb
    assert "alice" not in reason_fb
    assert "<user-home>" in reason_fb


async def test_py_spy_sampling_validation_timeout_and_permission_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import json
    import subprocess
    import app.core.capabilities as caps_mod
    import app.profiler.external_pid as ext_mod
    from app.core.exceptions import (
        ProcessAccessDeniedError,
        ProcessNotFoundError,
        UnsupportedAttachmentError,
    )

    monkeypatch.setattr(ext_mod.shutil, "which", lambda name: "fake-py-spy")

    class FakeProc:
        def __init__(
            self,
            stdout: bytes = b"",
            stderr: bytes = b"",
            returncode: int = 0,
            hang: bool = False,
            hang_wait: bool = False,
        ):
            self._stdout = stdout
            self._stderr = stderr
            self.returncode = returncode
            self._hang = hang
            self._hang_wait = hang_wait
            self.killed = False
            self.waited = False

        async def communicate(self):
            if self._hang:
                await asyncio.sleep(10)
            return self._stdout, self._stderr

        def kill(self):
            self.killed = True
            self._hang = False

        async def wait(self):
            self.waited = True
            if self._hang_wait:
                await asyncio.sleep(10)
            return -9

    # 1. Valid JSON parsed cleanly, respects max_frames, bounds strings and thread count
    long_path = r"C:\Users\alice\proj\\" + ("a" * 600) + ".py"
    long_name = "fn_" + ("x" * 350)
    many_threads = [
        {
            "thread_id": idx,
            "thread_name": f"Worker-{idx}-" + ("t" * 300),
            "frames": [
                {"filename": long_path, "line": 10, "name": long_name},
                {"filename": "app.py", "line": 20, "name": "inner"},
            ],
        }
        for idx in range(265)
    ]

    async def fake_ok(*args, **kwargs):
        return FakeProc(stdout=json.dumps(many_threads).encode("utf-8"), returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_ok)
    snap = await ext_mod.ExternalPidProfiler._sample_with_py_spy(pid=9999, max_frames=1)
    assert len(snap.threads) == 256
    assert snap.threads[0].thread_id == 0
    assert len(snap.threads[0].thread_name or "") == 256
    assert len(snap.threads[0].frames) == 1
    assert len(snap.threads[0].frames[0].filename) == 512
    assert "alice" not in snap.threads[0].frames[0].filename
    assert "<user-home>" in snap.threads[0].frames[0].filename
    assert len(snap.threads[0].frames[0].function) == 256

    # 2. Malformed JSON -> UnsupportedAttachmentError
    async def fake_bad_json(*args, **kwargs):
        return FakeProc(stdout=b"{bad json", returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_bad_json)
    with pytest.raises(UnsupportedAttachmentError, match="malformed JSON"):
        await ext_mod.ExternalPidProfiler._sample_with_py_spy(pid=9999, max_frames=4)

    # 3. Unexpected top-level schema -> UnsupportedAttachmentError
    async def fake_bad_schema(*args, **kwargs):
        return FakeProc(stdout=b'{"oops": true}', returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_bad_schema)
    with pytest.raises(UnsupportedAttachmentError, match="unexpected output schema"):
        await ext_mod.ExternalPidProfiler._sample_with_py_spy(pid=9999, max_frames=4)

    # 4. Non-dict thread entry -> rejected rather than silently yielding empty threads
    async def fake_bad_entry(*args, **kwargs):
        return FakeProc(stdout=json.dumps(["bad-entry"]).encode("utf-8"), returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_bad_entry)
    with pytest.raises(UnsupportedAttachmentError, match="invalid thread entry"):
        await ext_mod.ExternalPidProfiler._sample_with_py_spy(pid=9999, max_frames=4)

    # 5. Bool line number and bool thread_id -> rejected
    async def fake_bool_line(*args, **kwargs):
        payload = json.dumps(
            [{"thread_id": 1, "frames": [{"filename": "a.py", "line": True, "name": "f"}]}]
        ).encode("utf-8")
        return FakeProc(stdout=payload, returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_bool_line)
    with pytest.raises(UnsupportedAttachmentError, match="boolean line number"):
        await ext_mod.ExternalPidProfiler._sample_with_py_spy(pid=9999, max_frames=4)

    async def fake_bool_tid(*args, **kwargs):
        payload = json.dumps([{"thread_id": True, "frames": []}]).encode("utf-8")
        return FakeProc(stdout=payload, returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_bool_tid)
    with pytest.raises(UnsupportedAttachmentError, match="boolean thread_id"):
        await ext_mod.ExternalPidProfiler._sample_with_py_spy(pid=9999, max_frames=4)

    # 6. Launch error (FileNotFoundError / OSError) -> redacts local user path
    async def fake_launch_fail(*args, **kwargs):
        raise FileNotFoundError(r"C:\Users\bob\bin\py-spy.exe not found")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_launch_fail)
    with pytest.raises(UnsupportedAttachmentError) as launch_exc:
        await ext_mod.ExternalPidProfiler._sample_with_py_spy(pid=9999, max_frames=4)
    assert "bob" not in str(launch_exc.value)
    assert "<user-home>" in str(launch_exc.value)

    # 7. Timeout -> kills subprocess and bounds reap wait
    timed_proc = FakeProc(hang=True, hang_wait=True)

    async def fake_timeout(*args, **kwargs):
        return timed_proc

    orig_wait_for = asyncio.wait_for

    async def fast_wait_for(coro, timeout):
        return await orig_wait_for(coro, timeout=0.01)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_timeout)
    monkeypatch.setattr(asyncio, "wait_for", fast_wait_for)
    with pytest.raises(UnsupportedAttachmentError, match="timed out"):
        await ext_mod.ExternalPidProfiler._sample_with_py_spy(pid=9999, max_frames=4)
    assert timed_proc.killed is True
    assert timed_proc.waited is True

    # 8. CancelledError -> kills & reaps subprocess cleanly and re-raises CancelledError
    cancel_proc = FakeProc(hang=True)

    async def fake_cancel_proc(*args, **kwargs):
        return cancel_proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_cancel_proc)
    monkeypatch.setattr(asyncio, "wait_for", orig_wait_for)
    task = asyncio.create_task(ext_mod.ExternalPidProfiler._sample_with_py_spy(pid=9999, max_frames=4))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cancel_proc.killed is True
    assert cancel_proc.waited is True

    # 9. Permission denied -> ProcessAccessDeniedError with redacted path + Windows hint
    async def fake_denied(*args, **kwargs):
        return FakeProc(
            stderr=rb"Access is denied (os error 5) reading C:\Users\carol\app.py",
            returncode=1,
        )

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_denied)
    with pytest.raises(ProcessAccessDeniedError) as denied_exc:
        await ext_mod.ExternalPidProfiler._sample_with_py_spy(pid=9999, max_frames=4)
    denied_msg = str(denied_exc.value)
    assert "carol" not in denied_msg
    assert "<user-home>" in denied_msg
    if sys.platform == "win32":
        assert "Administrator" in denied_msg

    # 10. Exited PID -> ProcessNotFoundError
    async def fake_exited(*args, **kwargs):
        return FakeProc(stderr=b"No such process", returncode=1)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exited)
    with pytest.raises(ProcessNotFoundError, match="exited"):
        await ext_mod.ExternalPidProfiler._sample_with_py_spy(pid=99999999, max_frames=4)

    # 11. Generic non-zero exit -> UnsupportedAttachmentError with redacted stderr
    monkeypatch.setattr(ext_mod.psutil, "pid_exists", lambda pid: True)

    async def fake_generic_err(*args, **kwargs):
        return FakeProc(
            stderr=rb"unsupported target binary at C:\Users\dan\python.exe",
            returncode=2,
        )

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_generic_err)
    with pytest.raises(UnsupportedAttachmentError) as gen_exc:
        await ext_mod.ExternalPidProfiler._sample_with_py_spy(pid=9999, max_frames=4)
    assert "dan" not in str(gen_exc.value)
    assert "<user-home>" in str(gen_exc.value)

    # 12. Capability probes: _probe_py_spy_version & _detect_is_elevated error handling
    monkeypatch.setattr(
        caps_mod.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a[0], 0, stdout="py-spy 0.4.2\n", stderr=""),
    )
    assert caps_mod._probe_py_spy_version("py-spy") == "py-spy 0.4.2"

    def _raise_timeout(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="py-spy", timeout=2.0)

    monkeypatch.setattr(caps_mod.subprocess, "run", _raise_timeout)
    assert caps_mod._probe_py_spy_version("py-spy") is None

    if sys.platform == "win32":
        monkeypatch.setattr(caps_mod.ctypes.windll.shell32, "IsUserAnAdmin", lambda: 1)
        assert caps_mod._detect_is_elevated() is True
        monkeypatch.setattr(caps_mod.ctypes.windll.shell32, "IsUserAnAdmin", lambda: 0)
        assert caps_mod._detect_is_elevated() is False
