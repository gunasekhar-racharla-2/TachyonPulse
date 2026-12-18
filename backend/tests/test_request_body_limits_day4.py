"""Phase 10 Day 4: HTTP Content-Length and chunked transfer-encoding request body size limits."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import AsyncIterator

import httpx

from app.core.config import Settings
from app.main import create_app


async def test_request_body_limit_blocks_content_length_and_chunked_streams_in_asgi(
    tmp_path: Path,
) -> None:
    settings = Settings(
        environment="test",
        db_path=str(tmp_path / "body_limits.db"),
        auth_mode="required",
        auth_secret_key="day4-body-limits-test-secret-01234567",
        max_request_body_bytes=4096,
        rate_limit_enabled=False,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            assert (
                await client.post(
                    "/api/v1/auth/bootstrap",
                    json={"username": "body_adm", "password": "AdminPassword!2026"},
                )
            ).status_code == 201
            tok = (
                await client.post(
                    "/api/v1/auth/login",
                    json={"username": "body_adm", "password": "AdminPassword!2026"},
                )
            ).json()["access_token"]
            hdrs = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}

            # 1. Valid normal request passes cleanly
            ok_resp = await client.post(
                "/api/v1/snapshots",
                headers=hdrs,
                json={"label": "small-ok", "include_resources": True},
            )
            assert ok_resp.status_code == 201

            # 2. Request with explicit Content-Length > 4096 -> 413
            big_json = json.dumps({"label": "big", "custom": {"blob": "A" * 5000}}).encode("utf-8")
            cl_413 = await client.post("/api/v1/snapshots", headers=hdrs, content=big_json)
            assert cl_413.status_code == 413
            assert cl_413.json()["error"]["code"] == "payload_too_large"

            # 3. Streaming generator WITHOUT Content-Length exceeding 4096 bytes -> 413
            async def oversized_chunks() -> AsyncIterator[bytes]:
                yield b'{"label":"chunked","custom":{"blob":"'
                for _ in range(12):
                    yield b"B" * 512
                yield b'"}}'

            chunk_413 = await client.post(
                "/api/v1/snapshots",
                headers=hdrs,
                content=oversized_chunks(),
            )
            assert chunk_413.status_code == 413
            assert chunk_413.json()["error"]["code"] == "payload_too_large"

            # 4. Small chunked generator WITHOUT Content-Length within limit -> 201
            async def valid_chunks() -> AsyncIterator[bytes]:
                yield b'{"label":"'
                yield b'chunked-small",'
                yield b'"include_resources":true}'

            chunk_ok = await client.post(
                "/api/v1/snapshots",
                headers=hdrs,
                content=valid_chunks(),
            )
            assert chunk_ok.status_code == 201
            assert chunk_ok.json()["label"] == "chunked-small"


def test_live_uvicorn_rejects_raw_http_transfer_encoding_chunked_overflow(
    tmp_path: Path,
) -> None:
    """Send raw TCP Transfer-Encoding: chunked request to Uvicorn verifying 413 rejection."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])

    db_file = tmp_path / "live_chunked.db"
    backend_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["TACHYON_ENVIRONMENT"] = "test"
    env["TACHYON_LOG_LEVEL"] = "WARNING"
    env["TACHYON_DB_PATH"] = str(db_file)
    env["TACHYON_MAX_REQUEST_BODY_BYTES"] = "4096"
    env["TACHYON_RATE_LIMIT_ENABLED"] = "false"

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(backend_dir),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        base_url = f"http://127.0.0.1:{port}"
        ready = False
        for _ in range(50):
            try:
                if httpx.get(f"{base_url}/health", timeout=1.0).status_code == 200:
                    ready = True
                    break
            except httpx.RequestError:
                pass
            time.sleep(0.1)
        assert ready

        httpx.post(
            f"{base_url}/api/v1/auth/bootstrap",
            json={"username": "tcp_adm", "password": "AdminPassword!2026"},
        )
        tok = httpx.post(
            f"{base_url}/api/v1/auth/login",
            json={"username": "tcp_adm", "password": "AdminPassword!2026"},
        ).json()["access_token"]

        # Craft raw HTTP/1.1 Transfer-Encoding: chunked body > 4096 bytes with NO Content-Length header
        chunk_data = b"C" * 1500
        chunk_frame = f"{len(chunk_data):x}\r\n".encode("ascii") + chunk_data + b"\r\n"
        raw_req = (
            f"POST /api/v1/snapshots HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            f"Authorization: Bearer {tok}\r\n"
            f"Content-Type: application/json\r\n"
            f"Transfer-Encoding: chunked\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("ascii") + (b'4\r\n{"k"\r\n' + chunk_frame * 4 + b"0\r\n\r\n")

        with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
            sock.sendall(raw_req)
            chunks: list[bytes] = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
        raw_resp = b"".join(chunks).decode("utf-8", errors="replace")
        assert "413" in raw_resp.splitlines()[0]
        assert "payload_too_large" in raw_resp
    finally:
        proc.terminate()
        proc.wait(timeout=5)
