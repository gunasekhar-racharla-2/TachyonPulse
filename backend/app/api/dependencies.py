"""FastAPI dependency providers for container access, mandatory auth, rate limits, and tenant scope."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Callable

from fastapi import Depends, Request

from app.auth.security import TokenClaims
from app.core.audit import emit_security_audit
from app.core.container import AppContainer
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.rate_limit import extract_rate_limit_client_ip
from app.models.schemas import UserResponse, UserRole
from app.storage.database import LEGACY_UNOWNED_OWNER_ID

security_logger = logging.getLogger("app.security")

_LOCAL_DEV_BYPASS_USER = UserResponse(
    id=LEGACY_UNOWNED_OWNER_ID,
    username="local-dev-bypass",
    role="admin",
    is_active=True,
    created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
)


def get_container(request: Request) -> AppContainer:
    """Return the active AppContainer attached to FastAPI app state."""
    return request.app.state.container


def _extract_raw_credential(request: Request) -> tuple[str, str] | None:
    """Return `('api_key' | 'bearer', secret)` if credentials were supplied, else `None`."""
    x_api_key = request.headers.get("x-api-key")
    auth_header = request.headers.get("authorization")

    if auth_header:
        scheme, _, token = auth_header.partition(" ")
        stripped = token.strip()
        if scheme.lower() != "bearer" or not stripped:
            emit_security_audit(
                "auth_failure",
                "Rejected malformed Authorization header.",
                level=logging.WARNING,
                resource_type="http_request",
                resource_id=request.url.path,
                outcome="denied",
                reason="malformed_authorization_header",
            )
            raise AuthenticationError("Missing or invalid Bearer authentication token.")
        if stripped.startswith("tpk_"):
            return ("api_key", stripped)
        return ("bearer", stripped)

    if x_api_key is not None:
        if not x_api_key.strip():
            emit_security_audit(
                "auth_failure",
                "Rejected empty X-API-Key header.",
                level=logging.WARNING,
                resource_type="http_request",
                resource_id=request.url.path,
                outcome="denied",
                reason="empty_api_key_header",
            )
            raise AuthenticationError("Invalid empty X-API-Key header.")
        return ("api_key", x_api_key.strip())

    return None


async def get_current_auth(
    request: Request,
    container: AppContainer = Depends(get_container),
) -> tuple[UserResponse, TokenClaims]:
    """Authenticate signed Bearer token (`tp1.*`) and return `(UserResponse, TokenClaims)`."""
    cred = _extract_raw_credential(request)
    if cred is None:
        emit_security_audit(
            "auth_failure",
            "Rejected unauthenticated request requiring signed bearer token.",
            level=logging.WARNING,
            resource_type="http_request",
            resource_id=request.url.path,
            outcome="denied",
            reason="missing_credentials",
        )
        raise AuthenticationError("Missing or invalid Bearer authentication token.")
    kind, secret = cred
    if kind != "bearer":
        emit_security_audit(
            "auth_failure",
            "Rejected non-bearer credential where signed bearer token is required.",
            level=logging.WARNING,
            resource_type="http_request",
            resource_id=request.url.path,
            outcome="denied",
            reason="bearer_token_required",
        )
        raise AuthenticationError(
            "Signed Bearer access token required for this operation; use API key management endpoints for API keys."
        )
    try:
        return await asyncio.to_thread(container.auth_service.authenticate_bearer_token, secret)
    except AuthenticationError:
        emit_security_audit(
            "auth_failure",
            "Bearer token authentication failed.",
            level=logging.WARNING,
            resource_type="http_request",
            resource_id=request.url.path,
            outcome="denied",
            reason="invalid_or_revoked_bearer",
        )
        raise


async def get_current_user(
    request: Request,
    container: AppContainer = Depends(get_container),
) -> UserResponse:
    """Authenticate Bearer token or API key (`X-API-Key` / `Bearer tpk_...`) on every protected route."""
    cred = _extract_raw_credential(request)
    if cred is None:
        if (
            container.settings.auth_mode == "local_dev_bypass"
            and container.settings.environment != "production"
        ):
            return _LOCAL_DEV_BYPASS_USER
        emit_security_audit(
            "auth_failure",
            f"Rejected unauthenticated request to {request.method} {request.url.path}.",
            level=logging.WARNING,
            resource_type="http_request",
            resource_id=request.url.path,
            outcome="denied",
            reason="missing_credentials",
        )
        raise AuthenticationError("Authentication credentials are required.")

    kind, secret = cred
    try:
        if kind == "api_key":
            return await asyncio.to_thread(container.auth_service.authenticate_api_key, secret)
        user, claims = await asyncio.to_thread(
            container.auth_service.authenticate_bearer_token, secret
        )
        request.state.auth_token_jti = claims.jti
        return user
    except AuthenticationError:
        emit_security_audit(
            "auth_failure",
            f"Rejected invalid {kind} credential on {request.method} {request.url.path}.",
            level=logging.WARNING,
            resource_type="http_request",
            resource_id=request.url.path,
            outcome="denied",
            reason=f"invalid_{kind}",
        )
        raise


def enforce_rate_limit(
    container: AppContainer,
    request: Request,
    *,
    bucket: str,
    max_requests: int,
    window_sec: int,
    actor: UserResponse | None = None,
) -> None:
    """Enforce an atomic rate limit for the caller identity and client transport IP."""
    client_ip = extract_rate_limit_client_ip(request)
    actor_id = actor.id if actor is not None else None
    if actor is not None:
        subject = f"user:{actor.id}"
    else:
        subject = f"ip:{client_ip}"
    container.rate_limiter.consume(
        bucket=bucket,
        subject=subject,
        max_requests=max_requests,
        window_sec=window_sec,
        actor_id=actor_id,
        enabled=container.settings.rate_limit_enabled,
    )


def resolve_owner_scope(
    user: UserResponse | None,
    *,
    include_all: bool = False,
    resource_label: str = "resource",
) -> tuple[str, str | None]:
    """Return `(create_owner_id, query_filter_owner_id)` enforcing tenant isolation and audited admin override."""
    if user is None:
        return LEGACY_UNOWNED_OWNER_ID, None

    if include_all:
        if user.role != "admin":
            emit_security_audit(
                "cross_tenant_override_denied",
                "Denied unauthorized cross-tenant override attempt.",
                level=logging.WARNING,
                actor_id=user.id,
                resource_type=resource_label,
                outcome="denied",
                role=user.role,
            )
            raise AuthorizationError(
                f"Administrator role required to access all users' {resource_label}.",
                details={"caller_role": user.role},
            )
        emit_security_audit(
            "admin_cross_tenant_access",
            "Admin performed deliberate cross-tenant access.",
            actor_id=user.id,
            resource_type=resource_label,
            outcome="success",
            admin_id=user.id,
        )
        return user.id, None

    return user.id, user.id


def require_mutation_role(
    user: UserResponse | None,
    *,
    allowed_roles: tuple[UserRole, ...] = ("operator", "admin"),
    operation: str = "operation",
) -> None:
    """Enforce mutation privileges whenever caller authentication is present."""
    if user is None:
        return
    if user.role not in allowed_roles:
        emit_security_audit(
            "authorization_denied",
            "Denied profiling/mutation action due to insufficient role.",
            level=logging.WARNING,
            actor_id=user.id,
            resource_type="operation",
            resource_id=operation,
            outcome="denied",
            role=user.role,
            operation=operation,
        )
        raise AuthorizationError(
            f"Role '{user.role}' is not authorized to execute {operation}.",
            details={"required_roles": list(allowed_roles), "user_role": user.role},
        )


def require_roles(*allowed_roles: UserRole) -> Callable[..., UserResponse]:
    """Build a FastAPI dependency enforcing role membership on the authenticated user."""

    async def _dependency(user: UserResponse = Depends(get_current_user)) -> UserResponse:
        if user.role not in allowed_roles:
            emit_security_audit(
                "authorization_denied",
                "Denied access due to insufficient user role.",
                level=logging.WARNING,
                actor_id=user.id,
                resource_type="role_guard",
                outcome="denied",
                role=user.role,
                required_roles=list(allowed_roles),
            )
            raise AuthorizationError(
                f"Operation requires one of roles {list(allowed_roles)}.",
                details={"required_roles": list(allowed_roles), "user_role": user.role},
            )
        return user

    return _dependency
