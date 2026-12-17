"""FastAPI dependency providers for container access, bearer tokens, API keys, and tenant scope."""

from __future__ import annotations

import asyncio
import logging
from typing import Callable

from fastapi import Depends, Query, Request

from app.auth.security import TokenClaims
from app.core.container import AppContainer
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.models.schemas import UserResponse, UserRole
from app.storage.database import LEGACY_UNOWNED_OWNER_ID

security_logger = logging.getLogger("app.security")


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
            raise AuthenticationError("Missing or invalid Bearer authentication token.")
        if stripped.startswith("tpk_"):
            return ("api_key", stripped)
        return ("bearer", stripped)

    if x_api_key is not None:
        if not x_api_key.strip():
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
        raise AuthenticationError("Missing or invalid Bearer authentication token.")
    kind, secret = cred
    if kind != "bearer":
        raise AuthenticationError(
            "Signed Bearer access token required for this operation; use API key management endpoints for API keys."
        )
    return await asyncio.to_thread(container.auth_service.authenticate_bearer_token, secret)


async def get_current_user(
    request: Request,
    container: AppContainer = Depends(get_container),
) -> UserResponse:
    """Authenticate either a Bearer access token or an API key (`X-API-Key` / `Bearer tpk_...`)."""
    cred = _extract_raw_credential(request)
    if cred is None:
        raise AuthenticationError("Authentication credentials are required.")
    kind, secret = cred
    if kind == "api_key":
        return await asyncio.to_thread(container.auth_service.authenticate_api_key, secret)
    user, _claims = await asyncio.to_thread(container.auth_service.authenticate_bearer_token, secret)
    return user


async def get_optional_user(
    request: Request,
    container: AppContainer = Depends(get_container),
) -> UserResponse | None:
    """Authenticate credentials when provided; reject invalid credentials strictly."""
    cred = _extract_raw_credential(request)
    if cred is None:
        return None
    kind, secret = cred
    if kind == "api_key":
        return await asyncio.to_thread(container.auth_service.authenticate_api_key, secret)
    user, _claims = await asyncio.to_thread(container.auth_service.authenticate_bearer_token, secret)
    return user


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
            security_logger.warning(
                "Denied unauthorized cross-tenant override attempt.",
                extra={
                    "event": "cross_tenant_override_denied",
                    "user_id": user.id,
                    "role": user.role,
                    "resource": resource_label,
                },
            )
            raise AuthorizationError(
                f"Administrator role required to access all users' {resource_label}.",
                details={"caller_role": user.role},
            )
        security_logger.info(
            "Admin performed deliberate cross-tenant access.",
            extra={
                "event": "admin_cross_tenant_access",
                "admin_id": user.id,
                "resource": resource_label,
            },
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
        security_logger.warning(
            "Denied profiling/mutation action due to insufficient role.",
            extra={
                "event": "authorization_denied",
                "user_id": user.id,
                "role": user.role,
                "operation": operation,
            },
        )
        raise AuthorizationError(
            f"Role '{user.role}' is not authorized to execute {operation}.",
            details={"required_roles": list(allowed_roles), "user_role": user.role},
        )


def require_roles(*allowed_roles: UserRole) -> Callable[..., UserResponse]:
    """Build a FastAPI dependency enforcing role membership on the authenticated user."""

    async def _dependency(user: UserResponse = Depends(get_current_user)) -> UserResponse:
        if user.role not in allowed_roles:
            raise AuthorizationError(
                f"Operation requires one of roles {list(allowed_roles)}.",
                details={"required_roles": list(allowed_roles), "user_role": user.role},
            )
        return user

    return _dependency
