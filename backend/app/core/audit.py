"""Security audit logging and HTTP request correlation helpers."""

from __future__ import annotations

import logging
from contextvars import ContextVar, Token
from typing import Any

_request_id_var: ContextVar[str | None] = ContextVar("tachyon_request_id", default=None)

security_logger = logging.getLogger("app.security")

_SENSITIVE_FIELD_KEYS = frozenset(
    {
        "password",
        "secret",
        "secret_key",
        "token",
        "access_token",
        "bearer_token",
        "api_key",
        "raw_key",
        "ticket",
        "raw_ticket",
        "authorization",
    }
)


def set_request_id(request_id: str | None) -> Token[str | None]:
    """Bind the active HTTP/WebSocket correlation ID into async context."""
    return _request_id_var.set(request_id)


def reset_request_id(token: Token[str | None]) -> None:
    """Restore previous correlation ID token."""
    _request_id_var.reset(token)


def get_request_id() -> str | None:
    """Return the active correlation ID if set."""
    return _request_id_var.get()


def emit_security_audit(
    event: str,
    message: str,
    *,
    level: int = logging.INFO,
    actor_id: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    outcome: str = "success",
    **details: Any,
) -> None:
    """Emit a structured JSON security audit log without ever leaking credentials."""
    extra: dict[str, Any] = {
        "event": event,
        "outcome": outcome,
        "request_id": get_request_id(),
    }
    if actor_id is not None:
        extra["actor_id"] = actor_id
    if resource_type is not None:
        extra["resource_type"] = resource_type
    if resource_id is not None:
        extra["resource_id"] = resource_id

    for key, value in details.items():
        if key.lower() in _SENSITIVE_FIELD_KEYS:
            extra[key] = "<redacted>"
        else:
            extra[key] = value

    security_logger.log(level, message, extra=extra)
