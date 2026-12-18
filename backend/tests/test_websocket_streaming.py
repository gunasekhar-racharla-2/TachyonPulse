"""Tests for WebSocket live telemetry streaming, multi-client safety, controls, and flamegraphs."""

from __future__ import annotations

import os
import subprocess
import sys

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.config import Settings
from app.main import create_app
from app.models.schemas import CProfileRecord, StackFrame, ThreadDumpEntry
from app.profiler.flamegraph import (
    build_flamegraph_from_cprofile,
    build_flamegraph_from_thread_dumps,
)


def _auth_headers(client: TestClient) -> dict[str, str]:
    client.post(
        "/api/v1/auth/bootstrap",
        json={"username": "ws_admin", "password": "AdminPassword!2026"},
    )
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": "ws_admin", "password": "AdminPassword!2026"},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _mint_ws_ticket(client: TestClient, headers: dict[str, str]) -> str:
    resp = client.post("/api/v1/auth/ws-ticket", headers=headers)
    assert resp.status_code == 201, resp.text
    return str(resp.json()["ticket"])


def test_websocket_streams_telemetry_and_default_interval(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        hdrs = _auth_headers(client)
        ticket = _mint_ws_ticket(client, hdrs)
        with client.websocket_connect(f"/api/v1/ws/metrics?ticket={ticket}") as ws:
            msg = ws.receive_json()
            assert msg["type"] == "telemetry"
            assert msg["target_pid"] == os.getpid()
            assert msg["is_current_process"] is True
            assert msg["profiler_status"]["stream_interval_ms"] == 2000
            assert msg["profiler_status"]["async_profiler_running"] is True
            assert msg["profiler_status"]["active_ws_clients"] >= 1
            assert msg["resources"]["process"]["pid"] == os.getpid()
            assert msg["async_metrics"] is not None
            assert msg["thread_metrics"] is not None
            assert msg["flamegraph"] is not None
            assert len(msg["flamegraph"]["children"]) >= 1


def test_websocket_periodic_streaming_and_reconnect(test_settings: Settings) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        hdrs = _auth_headers(client)
        t1 = _mint_ws_ticket(client, hdrs)
        with client.websocket_connect(f"/api/v1/ws/metrics?ticket={t1}&interval_ms=500") as ws:
            first = ws.receive_json()
            second = ws.receive_json()
            assert first["type"] == "telemetry"
            assert second["type"] == "telemetry"
            assert second["timestamp"] >= first["timestamp"]

        # Reconnect after clean disconnect using a fresh single-use ticket.
        t2 = _mint_ws_ticket(client, hdrs)
        with client.websocket_connect(f"/api/v1/ws/metrics?ticket={t2}&interval_ms=500") as ws2:
            reconnected = ws2.receive_json()
            assert reconnected["type"] == "telemetry"
            assert reconnected["profiler_status"]["active_ws_clients"] == 1


def test_websocket_multiple_clients_and_control_messages(test_settings: Settings) -> None:
    app = create_app(test_settings)
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(15)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        with TestClient(app) as client:
            hdrs = _auth_headers(client)
            t1 = _mint_ws_ticket(client, hdrs)
            t2 = _mint_ws_ticket(client, hdrs)
            with client.websocket_connect(f"/api/v1/ws/metrics?ticket={t1}&interval_ms=500") as ws1:
                _ = ws1.receive_json()
                with client.websocket_connect(f"/api/v1/ws/metrics?ticket={t2}&interval_ms=500") as ws2:
                    msg2 = ws2.receive_json()
                    assert msg2["profiler_status"]["active_ws_clients"] == 2

                    # Ping/pong control check.
                    ws2.send_json({"action": "ping"})
                    pong = ws2.receive_json()
                    if pong["type"] == "telemetry":
                        pong = ws2.receive_json()
                    assert pong["type"] == "pong"

                    # Switch ws2 to external child PID -> honest unavailable_reasons.
                    ws2.send_json({"action": "set_pid", "pid": proc.pid})
                    ext_msg = ws2.receive_json()
                    while ext_msg["type"] == "telemetry" and ext_msg["target_pid"] != proc.pid:
                        ext_msg = ws2.receive_json()
                    assert ext_msg["type"] == "telemetry"
                    assert ext_msg["target_pid"] == proc.pid
                    assert ext_msg["is_current_process"] is False
                    assert ext_msg["async_metrics"] is None
                    assert ext_msg["thread_metrics"] is None
                    assert ext_msg["flamegraph"] is None
                    assert "flamegraph" in ext_msg["unavailable_reasons"]

                    # Invalid control message should return structured error without drop.
                    ws2.send_text("not-json")
                    err = ws2.receive_json()
                    while err["type"] == "telemetry":
                        err = ws2.receive_json()
                    assert err["type"] == "error"
                    assert err["code"] == "invalid_ws_message"

                    # Invalid PID in set_pid returns error without dropping stream.
                    ws2.send_json({"action": "set_pid", "pid": 99999999})
                    pid_err = ws2.receive_json()
                    while pid_err["type"] == "telemetry":
                        pid_err = ws2.receive_json()
                    assert pid_err["type"] == "error"
                    assert pid_err["code"] == "process_not_found"
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_websocket_initial_invalid_pid_and_connection_limit(test_settings: Settings) -> None:
    limited_settings = test_settings.model_copy(update={"ws_max_connections": 1})
    app = create_app(limited_settings)
    with TestClient(app) as client:
        hdrs = _auth_headers(client)
        t_bad = _mint_ws_ticket(client, hdrs)
        with client.websocket_connect(f"/api/v1/ws/metrics?ticket={t_bad}&pid=99999999") as bad_ws:
            err = bad_ws.receive_json()
            assert err["type"] == "error"
            assert err["code"] == "process_not_found"
            try:
                bad_ws.receive_json()
            except WebSocketDisconnect as exc:
                assert exc.code == 1008

        # Connection limit enforcement when 1 client is already connected.
        t_ok = _mint_ws_ticket(client, hdrs)
        t_excess = _mint_ws_ticket(client, hdrs)
        with client.websocket_connect(f"/api/v1/ws/metrics?ticket={t_ok}") as active_ws:
            _ = active_ws.receive_json()
            with client.websocket_connect(f"/api/v1/ws/metrics?ticket={t_excess}") as excess_ws:
                limit_err = excess_ws.receive_json()
                assert limit_err["type"] == "error"
                assert limit_err["code"] == "too_many_connections"
                try:
                    excess_ws.receive_json()
                except WebSocketDisconnect as exc:
                    assert exc.code == 1013


def test_websocket_handles_target_termination_mid_stream(test_settings: Settings) -> None:
    app = create_app(test_settings)
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(15)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        with TestClient(app) as client:
            hdrs = _auth_headers(client)
            t_proc = _mint_ws_ticket(client, hdrs)
            with client.websocket_connect(
                f"/api/v1/ws/metrics?ticket={t_proc}&pid={proc.pid}&interval_ms=500"
            ) as ws:
                first = ws.receive_json()
                assert first["type"] == "telemetry"
                assert first["target_pid"] == proc.pid

                proc.terminate()
                proc.wait(timeout=5)

                next_msg = ws.receive_json()
                while next_msg["type"] == "telemetry":
                    next_msg = ws.receive_json()
                assert next_msg["type"] == "error"
                assert next_msg["code"] == "process_not_found"
                assert next_msg["details"]["stream_paused"] is True
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)


def test_flamegraph_builders_produce_valid_hierarchies() -> None:
    dumps = [
        ThreadDumpEntry(
            ident=101,
            native_id=101,
            name="MainThread",
            daemon=False,
            is_alive=True,
            frames=[
                StackFrame(filename="/app/main.py", lineno=10, function="run", code_line="serve()"),
                StackFrame(filename="/app/worker.py", lineno=25, function="process", code_line="work()"),
            ],
        )
    ]
    thread_tree = build_flamegraph_from_thread_dumps(dumps)
    assert thread_tree.value == 1.0
    assert len(thread_tree.children) == 1
    assert thread_tree.children[0].children[0].name == "run (main.py:10)"
    assert thread_tree.children[0].children[0].children[0].self_value == 1.0

    cp_tree = build_flamegraph_from_cprofile(
        [
            CProfileRecord(
                function_name="compute",
                filename="/app/engine.py",
                lineno=42,
                primitive_calls=5,
                total_calls=5,
                total_time_sec=0.012,
                cumulative_time_sec=0.025,
            )
        ],
        duration_sec=0.5,
    )
    assert cp_tree.value > 0
    assert cp_tree.children[0].name == "engine.py"
    assert cp_tree.children[0].children[0].name == "compute (:42)"


def test_websocket_origin_validation(test_settings: Settings) -> None:
    import pytest

    app = create_app(test_settings)
    with TestClient(app) as client:
        hdrs = _auth_headers(client)
        # Untrusted cross-site origin must be rejected before accept() (CSWSH protection).
        t_evil = _mint_ws_ticket(client, hdrs)
        with pytest.raises(Exception):
            with client.websocket_connect(
                f"/api/v1/ws/metrics?ticket={t_evil}",
                headers={"Origin": "https://evil.example"},
            ):
                pass

        # Configured CORS origin must succeed cleanly.
        trusted_origin = test_settings.cors_origins[0]
        t_good = _mint_ws_ticket(client, hdrs)
        with client.websocket_connect(
            f"/api/v1/ws/metrics?ticket={t_good}",
            headers={"Origin": trusted_origin},
        ) as ws:
            msg = ws.receive_json()
            assert msg["type"] == "telemetry"
