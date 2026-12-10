"""Shared isolated QA harness for managing servers, databases, and JSON evidence."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

QA_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = QA_ROOT.parent
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
BACKEND_PYTHON = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
QA_CONFIG = json.loads((QA_ROOT / "config" / "qa_config.json").read_text(encoding="utf-8"))


@dataclass
class QATestRecord:
    test_id: str
    section: str
    description: str
    preconditions: str
    input_data: str
    expected_result: str
    actual_result: str
    status: str  # PASS | FAIL | BLOCKED
    evidence_path: str
    error_details: str | None = None
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class QAResultStore:
    """Collects and persists structured QA test records and defect logs."""

    def __init__(self, output_name: str) -> None:
        self.output_path = QA_ROOT / "reports" / f"{output_name}.json"
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.records: list[QATestRecord] = []

    def add(
        self,
        *,
        test_id: str,
        section: str,
        description: str,
        preconditions: str,
        input_data: Any,
        expected_result: str,
        actual_result: str,
        status: str,
        evidence_path: str,
        error_details: str | None = None,
    ) -> None:
        rec = QATestRecord(
            test_id=test_id,
            section=section,
            description=description,
            preconditions=preconditions,
            input_data=input_data if isinstance(input_data, str) else json.dumps(input_data, default=str),
            expected_result=expected_result,
            actual_result=actual_result,
            status=status,
            evidence_path=evidence_path,
            error_details=error_details,
        )
        self.records.append(rec)

    def save(self) -> Path:
        payload = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "total": len(self.records),
            "passed": sum(1 for r in self.records if r.status == "PASS"),
            "failed": sum(1 for r in self.records if r.status == "FAIL"),
            "blocked": sum(1 for r in self.records if r.status == "BLOCKED"),
            "records": [asdict(r) for r in self.records],
        }
        self.output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return self.output_path


class IsolatedBackendServer:
    """Launches TachyonPulse FastAPI backend on an isolated port & SQLite database."""

    def __init__(
        self,
        *,
        port: int,
        db_name: str,
        log_name: str,
        extra_env: dict[str, str] | None = None,
    ) -> None:
        self.port = port
        self.db_path = QA_ROOT / "evidence" / "database" / db_name
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        for suffix in ("", "-wal", "-shm"):
            p = Path(f"{self.db_path}{suffix}")
            if p.exists():
                p.unlink()

        self.log_path = QA_ROOT / "evidence" / "logs" / log_name
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.extra_env = extra_env or {}
        self.proc: subprocess.Popen[str] | None = None
        self._log_file: Any = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def ws_base_url(self) -> str:
        return f"ws://127.0.0.1:{self.port}"

    def start(self) -> None:
        env = os.environ.copy()
        env["TACHYON_ENVIRONMENT"] = "development"
        env["TACHYON_LOG_LEVEL"] = "INFO"
        env["TACHYON_DB_PATH"] = str(self.db_path)
        env["TACHYON_CORS_ORIGINS"] = json.dumps(
            [
                f"http://localhost:{QA_CONFIG['ports']['qa_frontend']}",
                f"http://127.0.0.1:{QA_CONFIG['ports']['qa_frontend']}",
                f"http://localhost:{QA_CONFIG['ports']['qa_preview']}",
                f"http://127.0.0.1:{QA_CONFIG['ports']['qa_preview']}",
                "http://localhost:5173",
                "http://127.0.0.1:5173",
            ]
        )
        env.update(self.extra_env)

        self._log_file = self.log_path.open("w", encoding="utf-8")
        self.proc = subprocess.Popen(
            [
                str(BACKEND_PYTHON),
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
            ],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=self._log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )

        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"QA backend exited early with code {self.proc.returncode}")
            try:
                resp = httpx.get(f"{self.base_url}/api/v1/health", timeout=1.5)
                if resp.status_code == 200:
                    return
            except httpx.RequestError:
                pass
            time.sleep(0.2)
        raise TimeoutError(f"QA backend on port {self.port} did not become healthy in time.")

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        if self._log_file is not None:
            self._log_file.close()
            self._log_file = None

    def __enter__(self) -> IsolatedBackendServer:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


class IsolatedFrontendServer:
    """Launches Vite frontend dev server pointing at the isolated QA backend."""

    def __init__(
        self,
        *,
        port: int,
        api_base_url: str,
        ws_base_url: str,
        log_name: str,
        preview: bool = False,
    ) -> None:
        self.port = port
        self.api_base_url = api_base_url
        self.ws_base_url = ws_base_url
        self.log_path = QA_ROOT / "evidence" / "logs" / log_name
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.preview = preview
        self.proc: subprocess.Popen[str] | None = None
        self._log_file: Any = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        env = os.environ.copy()
        env["VITE_API_BASE_URL"] = self.api_base_url
        env["VITE_WS_BASE_URL"] = self.ws_base_url
        env["VITE_WS_INTERVAL_MS"] = "1000"

        npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
        args = (
            [npm_cmd, "run", "preview", "--", "--host", "127.0.0.1", "--port", str(self.port), "--strictPort"]
            if self.preview
            else [npm_cmd, "run", "dev", "--", "--host", "127.0.0.1", "--port", str(self.port), "--strictPort"]
        )

        self._log_file = self.log_path.open("w", encoding="utf-8")
        self.proc = subprocess.Popen(
            args,
            cwd=str(FRONTEND_DIR),
            env=env,
            stdout=self._log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )

        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"QA frontend exited early with code {self.proc.returncode}")
            try:
                resp = httpx.get(self.url, timeout=1.5)
                if resp.status_code == 200:
                    return
            except httpx.RequestError:
                pass
            time.sleep(0.25)
        raise TimeoutError(f"QA frontend on port {self.port} did not become ready in time.")

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(self.proc.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
            else:
                self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self._log_file is not None:
            self._log_file.close()
            self._log_file = None

    def __enter__(self) -> IsolatedFrontendServer:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


def save_json_evidence(relative_path: str, data: Any) -> str:
    target = QA_ROOT / "evidence" / relative_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    return str(target.relative_to(REPO_ROOT)).replace("\\", "/")
