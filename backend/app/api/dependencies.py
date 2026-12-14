"""FastAPI dependency providers for container access and bearer authentication."""

from __future__ import annotations

import asyncio
from typing import Callable

from fastapi import Depends, Request

from app.auth.security import TokenClaims
from app.core.container import AppContainer
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.models.schemas import UserResponse, UserRole


def get_container(request: Request) -> AppContainer:
    """Return the active AppContainer attached to FastAPI app state."""
    return request.app.state.container


def _extract_bearer_token(request: Request) -> str:
    auth_header = request.headers.get("authorization", "")
    scheme, _, token = auth_header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthenticationError("Missing or invalid Bearer authentication token.")
    return token.strip()


async def get_current_auth(
    request: Request,
    container: AppContainer = Depends(get_container),
) -> tuple[UserResponse, TokenClaims]:
    """Authenticate Bearer token and return `(UserResponse, TokenClaims)`."""
    token = _extract_bearer_token(request)
    return await asyncio.to_thread(container.auth_service.authenticate_bearer_token, token)


async def get_current_user(
    auth: tuple[UserResponse, TokenClaims] = Depends(get_current_auth),
) -> UserResponse:
    """Return the authenticated active user from Bearer token."""
    return auth[0]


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
