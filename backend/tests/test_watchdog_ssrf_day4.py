"""Phase 10 Day 4: Watchdog SSRF blocking, DNS rebinding defense, redirect validation, and allowlist."""

from __future__ import annotations

import os
import shutil
import socket
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.profiler import ssrf


def _auth_adm(client: TestClient) -> dict[str, str]:
    client.post(
        "/api/v1/auth/bootstrap",
        json={"username": "ssrf_adm", "password": "AdminPassword!2026"},
    )
    tok = client.post(
        "/api/v1/auth/login",
        json={"username": "ssrf_adm", "password": "AdminPassword!2026"},
    ).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://127.0.0.1:8000/health",
        "http://127.1.2.3/health",
        "http://localhost:8000/health",
        "http://[::1]:8000/health",
        "http://[::ffff:127.0.0.1]/health",
        "http://10.0.0.5/health",
        "http://172.16.10.2/health",
        "http://192.168.1.50/health",
        "http://100.64.1.1/health",
        "http://169.254.169.254/latest/meta-data/",
        "http://169.254.170.2/v2/metadata",
        "http://100.100.100.200/latest/meta-data/",
        "http://[fd00:ec2::254]/latest/meta-data/",
        "http://[fe80::1]/health",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://internal.service.local/health",
        "http://user:pass@93.184.216.34/health",
        "file:///etc/passwd",
        "ftp://93.184.216.34/health",
    ],
)
def test_ssrf_blocks_internal_loopback_metadata_and_unsafe_urls(
    tmp_path: Path,
    blocked_url: str,
) -> None:
    settings = Settings(
        environment="test",
        db_path=str(tmp_path / "ssrf_blocks.db"),
        auth_mode="required",
        auth_secret_key="day4-ssrf-block-test-secret-01234567",
        watchdog_enabled=False,
        watchdog_ssrf_protection=True,
        watchdog_allowed_hosts=[],
        rate_limit_enabled=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        hdrs = _auth_adm(client)
        resp = client.post(
            "/api/v1/incidents/targets",
            headers=hdrs,
            json={"name": "ssrf-probe", "health_url": blocked_url},
        )
        assert resp.status_code == 422, f"Expected 422 for {blocked_url}, got {resp.status_code}"


def test_ssrf_dns_rebinding_defense_and_pinned_connection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Block hostname that resolves cleanly on registration but rebinds to 127.0.0.1 before probe."""
    dns_answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))]
    monkeypatch.setattr(ssrf.socket, "getaddrinfo", lambda *a, **kw: dns_answers)

    settings = Settings(
        environment="test",
        db_path=str(tmp_path / "dns_rebind.db"),
        auth_mode="required",
        auth_secret_key="day4-dns-rebind-test-secret-01234567",
        watchdog_enabled=False,
        watchdog_ssrf_protection=True,
        rate_limit_enabled=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        hdrs = _auth_adm(client)
        reg = client.post(
            "/api/v1/incidents/targets",
            headers=hdrs,
            json={
                "name": "rebind-target",
                "health_url": "http://rebind.public.example/health",
                "failure_threshold": 1,
                "cooldown_sec": 1,
            },
        )
        assert reg.status_code == 201
        tid = reg.json()["id"]

        # Simulate DNS rebinding TTL=0 switch to cloud metadata before health check runs
        dns_answers[:] = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 80))]
        called_network = False

        async def _unexpected_get(*_args: object, **_kwargs: object) -> object:
            nonlocal called_network
            called_network = True
            raise AssertionError("HTTP request should never execute after rebinding detection!")

        monkeypatch.setattr(httpx.AsyncClient, "get", _unexpected_get)

        chk = client.post(f"/api/v1/incidents/targets/{tid}/check", headers=hdrs)
        assert chk.status_code == 200
        body = chk.json()
        assert body["healthy"] is False
        assert body["failure_kind"] == "network_failure"
        assert "SSRF" in body["reason"]
        assert called_network is False


def test_ssrf_redirect_bypass_blocked_while_valid_public_target_succeeds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify 302 redirects to internal/metadata destinations are rejected while valid public health succeeds."""
    captured_requests: list[tuple[str, str | None]] = []

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
            self.end_headers()

        def log_message(self, *_args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        settings = Settings(
            environment="test",
            db_path=str(tmp_path / "ssrf_redirect.db"),
            auth_mode="required",
            auth_secret_key="day4-redirect-ssrf-secret-0123456789",
            watchdog_enabled=False,
            watchdog_ssrf_protection=True,
            watchdog_allowed_hosts=["127.0.0.1"],
            watchdog_max_redirects=2,
            rate_limit_enabled=False,
        )
        app = create_app(settings)
        with TestClient(app) as client:
            hdrs = _auth_adm(client)
            reg_redir = client.post(
                "/api/v1/incidents/targets",
                headers=hdrs,
                json={
                    "name": "evil-redirect-src",
                    "health_url": f"http://127.0.0.1:{server.server_port}/health",
                    "failure_threshold": 1,
                },
            )
            assert reg_redir.status_code == 201
            chk = client.post(
                f"/api/v1/incidents/targets/{reg_redir.json()['id']}/check",
                headers=hdrs,
            )
            assert chk.status_code == 200
            assert chk.json()["healthy"] is False
            assert "Redirect blocked" in chk.json()["reason"]
            assert "169.254.169.254" in chk.json()["reason"]

            # Now test legitimate external public health target via DNS + pinned HTTP transport
            monkeypatch.setattr(
                ssrf.socket,
                "getaddrinfo",
                lambda *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))],
            )

            async def _mock_public_get(self, url: str, **kwargs: object) -> httpx.Response:
                headers = kwargs.get("headers") or {}
                captured_requests.append((str(url), headers.get("Host") if isinstance(headers, dict) else None))
                return httpx.Response(200, request=httpx.Request("GET", str(url)))

            monkeypatch.setattr(httpx.AsyncClient, "get", _mock_public_get)

            reg_pub = client.post(
                "/api/v1/incidents/targets",
                headers=hdrs,
                json={
                    "name": "public-status",
                    "health_url": "http://api.public-health.example/healthz",
                    "failure_threshold": 1,
                },
            )
            assert reg_pub.status_code == 201
            ok_chk = client.post(
                f"/api/v1/incidents/targets/{reg_pub.json()['id']}/check",
                headers=hdrs,
            )
            assert ok_chk.status_code == 200
            assert ok_chk.json()["healthy"] is True
            assert captured_requests == [("http://93.184.216.34/healthz", "api.public-health.example")]
    finally:
        server.shutdown()
        server.server_close()
        t.join(timeout=2)


def _find_openssl() -> str:
    found = shutil.which("openssl")
    if found:
        return found
    git_openssl = Path(r"C:\Program Files\Git\usr\bin\openssl.exe")
    if git_openssl.exists():
        return str(git_openssl)
    pytest.skip("OpenSSL CLI binary is required to mint ephemeral test TLS certificates.")


def _create_tls_cert(cert_dir: Path, name: str, dns_sans: list[str]) -> tuple[Path, Path]:
    """Generate a self-signed X.509 v3 RSA certificate restricted strictly to specified DNS SANs."""
    cert_dir.mkdir(parents=True, exist_ok=True)
    key_path = cert_dir / f"{name}.key.pem"
    cert_path = cert_dir / f"{name}.cert.pem"
    cfg_path = cert_dir / f"{name}.cnf"
    san_line = ",".join(f"DNS:{d}" for d in dns_sans)
    cfg_path.write_text(
        "[req]\n"
        "distinguished_name = req_distinguished_name\n"
        "x509_extensions = v3_req\n"
        "prompt = no\n"
        "[req_distinguished_name]\n"
        f"CN = {dns_sans[0]}\n"
        "[v3_req]\n"
        "basicConstraints = CA:TRUE\n"
        "keyUsage = critical, digitalSignature, keyEncipherment, keyCertSign\n"
        "extendedKeyUsage = serverAuth\n"
        f"subjectAltName = {san_line}\n",
        encoding="utf-8",
    )
    openssl_bin = _find_openssl()
    subprocess.run(
        [
            openssl_bin,
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key_path),
            "-out",
            str(cert_path),
            "-days",
            "2",
            "-config",
            str(cfg_path),
            "-extensions",
            "v3_req",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return cert_path, key_path


def _start_tls_server(
    cert_path: Path,
    key_path: Path,
    *,
    redirect_location: str | None = None,
) -> tuple[ThreadingHTTPServer, threading.Thread, list[str], list[str | None]]:
    observed_sni: list[str] = []
    observed_hosts: list[str | None] = []

    class _TlsHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            observed_hosts.append(self.headers.get("Host"))
            if redirect_location is not None:
                self.send_response(302)
                self.send_header("Location", redirect_location)
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')

        def log_message(self, *_args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _TlsHandler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))

    def _capture_sni(_sock: ssl.SSLSocket, server_name: str | None, _ctx: ssl.SSLContext) -> None:
        if server_name is not None:
            observed_sni.append(server_name)

    ctx.sni_callback = _capture_sni
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, observed_sni, observed_hosts


def test_https_pinned_tls_sni_cert_verification_host_header_and_no_second_dns(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prove HTTPS connects directly to pinned IP, sends SNI + Host, verifies SAN, and blocks mismatch."""
    good_cert, good_key = _create_tls_cert(tmp_path / "certs", "good", ["secure-app.public.test"])
    bad_cert, bad_key = _create_tls_cert(tmp_path / "certs", "bad", ["wrong-host.public.test"])

    # Combine both self-signed certs in one trusted test CA bundle so trust fails ONLY on hostname mismatch.
    bundle_path = tmp_path / "certs" / "ca_bundle.pem"
    bundle_path.write_text(
        good_cert.read_text(encoding="utf-8") + "\n" + bad_cert.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    monkeypatch.setenv("SSL_CERT_FILE", str(bundle_path))

    srv_good, t_good, sni_good, hosts_good = _start_tls_server(good_cert, good_key)
    srv_bad, t_bad, sni_bad, _hosts_bad = _start_tls_server(bad_cert, bad_key)
    try:
        dns_calls_for_target: list[tuple[str, str]] = []
        orig_getaddrinfo = socket.getaddrinfo

        def _counting_global_getaddrinfo(host, port, *args, **kwargs):
            if str(host) == "secure-app.public.test":
                dns_calls_for_target.append(("global_socket", str(host)))
                raise AssertionError(
                    "Uncontrolled second socket.getaddrinfo lookup triggered outside SSRF validator!"
                )
            return orig_getaddrinfo(host, port, *args, **kwargs)

        def _controlled_ssrf_resolver(host, port, *args, **kwargs):
            if str(host) == "secure-app.public.test":
                dns_calls_for_target.append(("ssrf_validator", str(host)))
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", int(port or 443)))]
            return orig_getaddrinfo(host, port, *args, **kwargs)

        monkeypatch.setattr(socket, "getaddrinfo", _counting_global_getaddrinfo)
        monkeypatch.setattr(ssrf.socket, "getaddrinfo", _controlled_ssrf_resolver)

        settings = Settings(
            environment="test",
            db_path=str(tmp_path / "https_pin.db"),
            auth_mode="required",
            auth_secret_key="day4-https-ssrf-pin-secret-0123456789",
            watchdog_enabled=False,
            watchdog_ssrf_protection=True,
            watchdog_allowed_hosts=["secure-app.public.test"],
            rate_limit_enabled=False,
        )
        app = create_app(settings)
        with TestClient(app) as client:
            hdrs = _auth_adm(client)
            reg_good = client.post(
                "/api/v1/incidents/targets",
                headers=hdrs,
                json={
                    "name": "https-pinned-good",
                    "health_url": f"https://secure-app.public.test:{srv_good.server_port}/health",
                    "failure_threshold": 1,
                },
            )
            assert reg_good.status_code == 201

            dns_calls_for_target.clear()
            chk_good = client.post(
                f"/api/v1/incidents/targets/{reg_good.json()['id']}/check",
                headers=hdrs,
            )
            assert chk_good.status_code == 200
            assert chk_good.json()["healthy"] is True
            # Resolved strictly ONCE in SSRF validator, never a second time in network transport!
            assert dns_calls_for_target == [("ssrf_validator", "secure-app.public.test")]
            assert sni_good == ["secure-app.public.test"]
            assert hosts_good == [f"secure-app.public.test:{srv_good.server_port}"]

            # Now test certificate hostname mismatch on the pinned IP -> TLS verification MUST fail closed!
            reg_bad = client.post(
                "/api/v1/incidents/targets",
                headers=hdrs,
                json={
                    "name": "https-pinned-wrong-cert",
                    "health_url": f"https://secure-app.public.test:{srv_bad.server_port}/health",
                    "failure_threshold": 1,
                },
            )
            assert reg_bad.status_code == 201
            chk_bad = client.post(
                f"/api/v1/incidents/targets/{reg_bad.json()['id']}/check",
                headers=hdrs,
            )
            assert chk_bad.status_code == 200
            assert chk_bad.json()["healthy"] is False
            assert chk_bad.json()["failure_kind"] == "network_failure"
            assert sni_bad == ["secure-app.public.test"]
    finally:
        srv_good.shutdown()
        srv_good.server_close()
        srv_bad.shutdown()
        srv_bad.server_close()
        t_good.join(timeout=2)
        t_bad.join(timeout=2)


def test_https_redirect_independently_pinned_and_rebinding_plus_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify multi-hop HTTPS redirects repin TLS SNI/Host independently, block SSRF/rebind redirects, and fail closed."""
    cert_a, key_a = _create_tls_cert(tmp_path / "r_certs", "hop_a", ["edge.public.test"])
    cert_b, key_b = _create_tls_cert(tmp_path / "r_certs", "hop_b", ["backend-hop.public.test"])

    bundle = tmp_path / "r_certs" / "bundle.pem"
    bundle.write_text(
        cert_a.read_text(encoding="utf-8") + "\n" + cert_b.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    monkeypatch.setenv("SSL_CERT_FILE", str(bundle))

    srv_b, t_b, sni_b, hosts_b = _start_tls_server(cert_b, key_b)
    srv_a, t_a, sni_a, hosts_a = _start_tls_server(
        cert_a,
        key_a,
        redirect_location=f"https://backend-hop.public.test:{srv_b.server_port}/healthz",
    )
    srv_evil_redir, t_evil, _sni_e, _hosts_e = _start_tls_server(
        cert_a,
        key_a,
        redirect_location="https://rebound.internal.test/secret",
    )
    try:
        dns_table: dict[str, str] = {
            "edge.public.test": "127.0.0.1",
            "backend-hop.public.test": "127.0.0.1",
            "rebound.internal.test": "169.254.169.254",
        }
        orig_getaddrinfo = socket.getaddrinfo

        def _controlled_resolver(host, port, *args, **kwargs):
            h = str(host)
            if h in dns_table:
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (dns_table[h], int(port or 443)))]
            return orig_getaddrinfo(host, port, *args, **kwargs)

        monkeypatch.setattr(ssrf.socket, "getaddrinfo", _controlled_resolver)

        settings = Settings(
            environment="test",
            db_path=str(tmp_path / "https_redir.db"),
            auth_mode="required",
            auth_secret_key="day4-https-redir-ssrf-secret-01234567",
            watchdog_enabled=False,
            watchdog_ssrf_protection=True,
            watchdog_allowed_hosts=["edge.public.test", "backend-hop.public.test"],
            watchdog_max_redirects=2,
            rate_limit_enabled=False,
        )
        app = create_app(settings)
        with TestClient(app) as client:
            hdrs = _auth_adm(client)

            # 1. Valid HTTPS -> HTTPS redirect pins each hop's IP, SNI, Host, and verifies each cert independently!
            r1 = client.post(
                "/api/v1/incidents/targets",
                headers=hdrs,
                json={
                    "name": "https-valid-redir",
                    "health_url": f"https://edge.public.test:{srv_a.server_port}/start",
                    "failure_threshold": 1,
                },
            )
            assert r1.status_code == 201
            chk1 = client.post(f"/api/v1/incidents/targets/{r1.json()['id']}/check", headers=hdrs)
            assert chk1.status_code == 200
            assert chk1.json()["healthy"] is True
            assert sni_a == ["edge.public.test"]
            assert sni_b == ["backend-hop.public.test"]
            assert hosts_a == [f"edge.public.test:{srv_a.server_port}"]
            assert hosts_b == [f"backend-hop.public.test:{srv_b.server_port}"]

            # 2. HTTPS redirect to hostname resolving to 169.254.169.254 MUST fail closed via SSRF block
            r2 = client.post(
                "/api/v1/incidents/targets",
                headers=hdrs,
                json={
                    "name": "https-evil-redir",
                    "health_url": f"https://edge.public.test:{srv_evil_redir.server_port}/start",
                    "failure_threshold": 1,
                },
            )
            assert r2.status_code == 201
            chk2 = client.post(f"/api/v1/incidents/targets/{r2.json()['id']}/check", headers=hdrs)
            assert chk2.status_code == 200
            assert chk2.json()["healthy"] is False
            assert "Redirect blocked" in chk2.json()["reason"]
            assert "169.254.169.254" in chk2.json()["reason"]

            # 3. Failed pinning (empty resolved IPs) MUST fail closed without fallback to current_url
            monkeypatch.setattr(
                "app.profiler.watchdog.validate_ssrf_url",
                lambda *a, **kw: ssrf.ValidatedUrlTarget(
                    url="https://edge.public.test/start",
                    scheme="https",
                    hostname="edge.public.test",
                    port=443,
                    host_header="edge.public.test",
                    resolved_ips=(),
                    pinned_urls=(),
                ),
            )

            async def _no_fallback(*_args: object, **_kwargs: object) -> object:
                raise AssertionError("Network call attempted after failed pinning!")

            monkeypatch.setattr(httpx.AsyncClient, "get", _no_fallback)
            chk3 = client.post(f"/api/v1/incidents/targets/{r1.json()['id']}/check", headers=hdrs)
            assert chk3.status_code == 200
            assert chk3.json()["healthy"] is False
            assert "without fallback" in chk3.json()["reason"]
    finally:
        srv_a.shutdown()
        srv_a.server_close()
        srv_b.shutdown()
        srv_b.server_close()
        srv_evil_redir.shutdown()
        srv_evil_redir.server_close()
        t_a.join(timeout=2)
        t_b.join(timeout=2)
        t_evil.join(timeout=2)
