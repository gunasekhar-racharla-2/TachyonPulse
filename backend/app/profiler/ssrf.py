"""SSRF validation, DNS resolution safety, and redirect checks for watchdog health URLs."""

from __future__ import annotations

import ipaddress
import logging
import socket
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlparse

from app.core.audit import emit_security_audit
from app.core.exceptions import ProfilerValidationError

logger = logging.getLogger(__name__)

_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
    }
)
_BLOCKED_HOSTNAME_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".localdomain",
    ".home.arpa",
)
_METADATA_IPS = frozenset(
    {
        ipaddress.ip_address("169.254.169.254"),
        ipaddress.ip_address("169.254.170.2"),
        ipaddress.ip_address("100.100.100.200"),
        ipaddress.ip_address("fd00:ec2::254"),
    }
)
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")

IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
ResolverFn = Callable[..., list[tuple[Any, ...]]]


@dataclass(frozen=True)
class ValidatedUrlTarget:
    """Validated HTTP/HTTPS target along with pinned resolved IP addresses."""

    url: str
    scheme: str
    hostname: str
    port: int
    host_header: str
    resolved_ips: tuple[str, ...]
    pinned_urls: tuple[str, ...]


def is_host_allowlisted(
    hostname: str,
    ip_obj: IpAddress | None,
    allowed_hosts: Sequence[str],
) -> bool:
    """Return True only if hostname or IP matches an administrator-configured allowlist entry."""
    norm_host = hostname.strip().lower().rstrip(".")
    for raw_entry in allowed_hosts:
        entry = raw_entry.strip().lower().rstrip(".")
        if not entry:
            continue
        if entry == norm_host:
            return True
        if ip_obj is not None:
            try:
                if "/" in entry:
                    if ip_obj in ipaddress.ip_network(entry, strict=False):
                        return True
                else:
                    if ip_obj == ipaddress.ip_address(entry):
                        return True
            except ValueError:
                continue
    return False


def classify_restricted_ip(ip_obj: IpAddress) -> str | None:
    """Return restriction reason if IP belongs to loopback, private, link-local, or metadata ranges."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        mapped_reason = classify_restricted_ip(ip_obj.ipv4_mapped)
        if mapped_reason is not None:
            return f"ipv4-mapped {mapped_reason}"
    if ip_obj in _METADATA_IPS:
        return "cloud metadata endpoint"
    if ip_obj.is_loopback:
        return "loopback address"
    if ip_obj.is_link_local:
        return "link-local address"
    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NET:
        return "shared carrier-grade NAT address"
    if ip_obj.is_private:
        return "private network address"
    if ip_obj.is_multicast:
        return "multicast address"
    if ip_obj.is_unspecified:
        return "unspecified address"
    if ip_obj.is_reserved:
        return "reserved address"
    if not ip_obj.is_global:
        return "non-global address"
    return None


def _reject_ssrf(reason: str, *, hostname: str | None = None, url: str | None = None) -> None:
    emit_security_audit(
        "ssrf_rejected",
        f"Blocked potentially unsafe watchdog target URL: {reason}",
        level=logging.WARNING,
        resource_type="watchdog_url",
        outcome="denied",
        hostname=hostname,
        reason=reason,
    )
    raise ProfilerValidationError(
        f"Watchdog URL blocked by SSRF policy: {reason}.",
        error_code="ssrf_rejected",
        details={"reason": reason, "hostname": hostname, "health_url": url},
    )


def _format_pinned_url(url: str, ip_str: str, port: int) -> str:
    parsed = urlparse(url)
    ip_host = f"[{ip_str}]" if ":" in ip_str else ip_str
    is_default_port = (parsed.scheme == "http" and port == 80) or (
        parsed.scheme == "https" and port == 443
    )
    netloc = ip_host if is_default_port else f"{ip_host}:{port}"
    path = parsed.path or "/"
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{parsed.scheme}://{netloc}{path}{query}"


def validate_ssrf_url(
    raw_url: str,
    *,
    ssrf_enabled: bool = True,
    allowed_hosts: Sequence[str] = (),
    resolve_dns: bool = True,
    allow_unresolved_on_register: bool = False,
    resolver: ResolverFn | None = None,
) -> ValidatedUrlTarget:
    """Validate URL scheme, hostname, resolved IPs, and generate pinned-IP request URLs."""
    active_resolver = resolver or socket.getaddrinfo
    parsed = urlparse(raw_url.strip())
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.netloc or not parsed.hostname:
        raise ProfilerValidationError(
            "health_url must be a valid http:// or https:// URL.",
            details={"health_url": raw_url},
        )
    if parsed.username is not None or parsed.password is not None:
        _reject_ssrf("embedded credentials in URL are not permitted", hostname=parsed.hostname, url=raw_url)
    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise ProfilerValidationError(
            "health_url contains an invalid TCP port.",
            details={"health_url": raw_url},
        ) from exc

    hostname = parsed.hostname.strip().lower().rstrip(".")
    host_header = hostname if ":" not in hostname else f"[{hostname}]"
    if parsed.port is not None:
        host_header = f"{host_header}:{parsed.port}"

    # 1. Inspect literal IP hostnames immediately.
    literal_ip: IpAddress | None = None
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if ssrf_enabled and literal_ip is not None:
        if not is_host_allowlisted(hostname, literal_ip, allowed_hosts):
            reason = classify_restricted_ip(literal_ip)
            if reason is not None:
                _reject_ssrf(f"{reason} ({literal_ip})", hostname=hostname, url=raw_url)

    # 2. Block reserved/internal hostnames unless explicitly allowlisted.
    if ssrf_enabled and literal_ip is None and not is_host_allowlisted(hostname, None, allowed_hosts):
        if hostname in _BLOCKED_HOSTNAMES or any(
            hostname.endswith(suffix) for suffix in _BLOCKED_HOSTNAME_SUFFIXES
        ):
            _reject_ssrf(f"restricted internal hostname '{hostname}'", hostname=hostname, url=raw_url)

    # 3. Resolve DNS before connecting and validate every returned address.
    resolved_ips: list[str] = []
    if literal_ip is not None:
        resolved_ips = [str(literal_ip)]
    elif resolve_dns:
        try:
            infos = active_resolver(hostname, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            if allow_unresolved_on_register:
                return ValidatedUrlTarget(
                    url=raw_url,
                    scheme=scheme,
                    hostname=hostname,
                    port=port,
                    host_header=host_header,
                    resolved_ips=(),
                    pinned_urls=(raw_url,),
                )
            raise ProfilerValidationError(
                f"Unable to resolve watchdog host '{hostname}': {exc}",
                details={"hostname": hostname},
            ) from exc

        seen: set[str] = set()
        for info in infos:
            sockaddr = info[4]
            if not sockaddr:
                continue
            raw_ip = str(sockaddr[0]).split("%", 1)[0]
            if raw_ip in seen:
                continue
            seen.add(raw_ip)
            ip_obj = ipaddress.ip_address(raw_ip)
            if ssrf_enabled and not is_host_allowlisted(hostname, ip_obj, allowed_hosts):
                reason = classify_restricted_ip(ip_obj)
                if reason is not None:
                    _reject_ssrf(
                        f"hostname '{hostname}' resolved to {reason} ({ip_obj})",
                        hostname=hostname,
                        url=raw_url,
                    )
            resolved_ips.append(str(ip_obj))

        if not resolved_ips:
            raise ProfilerValidationError(
                f"Watchdog host '{hostname}' returned no usable IP addresses.",
                details={"hostname": hostname},
            )

    pinned_urls = tuple(_format_pinned_url(raw_url, ip_s, port) for ip_s in resolved_ips) or (raw_url,)
    return ValidatedUrlTarget(
        url=raw_url,
        scheme=scheme,
        hostname=hostname,
        port=port,
        host_header=host_header,
        resolved_ips=tuple(resolved_ips),
        pinned_urls=pinned_urls,
    )


def resolve_redirect_url(base_url: str, location: str) -> str:
    """Resolve an HTTP redirect Location header relative to base_url."""
    return urljoin(base_url, location.strip())
