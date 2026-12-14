"""Authentication endpoints for bootstrap, login, token inspection, logout, and users."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import get_container, get_current_auth, get_current_user, require_roles
from app.auth.security import TokenClaims
from app.core.container import AppContainer
from app.models.schemas import (
    BootstrapAdminRequest,
    LoginRequest,
    LogoutResponse,
    TokenResponse,
    UserCreateRequest,
    UserResponse,
    UserStatusUpdateRequest,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/bootstrap",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create initial admin user when no users exist",
)
async def bootstrap_admin(
    request: BootstrapAdminRequest,
    container: AppContainer = Depends(get_container),
) -> UserResponse:
    return await asyncio.to_thread(container.auth_service.bootstrap_initial_admin, request)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate user credentials and issue a signed bearer token",
)
async def login(
    request: LoginRequest,
    container: AppContainer = Depends(get_container),
) -> TokenResponse:
    return await asyncio.to_thread(
        container.auth_service.login,
        username=request.username,
        password=request.password,
    )


@router.post(
    "/logout",
    response_model=LogoutResponse,
    summary="Revoke the active bearer token immediately",
)
async def logout(
    auth: tuple[UserResponse, TokenClaims] = Depends(get_current_auth),
    container: AppContainer = Depends(get_container),
) -> LogoutResponse:
    _user, claims = auth
    await asyncio.to_thread(container.auth_service.revoke_token, claims)
    return LogoutResponse(revoked=True, jti=claims.jti)


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Return the currently authenticated user profile",
)
async def get_me(user: UserResponse = Depends(get_current_user)) -> UserResponse:
    return user


@router.get(
    "/users",
    response_model=list[UserResponse],
    summary="List provisioned team accounts (admin only)",
)
async def list_users(
    limit: int = Query(default=100, ge=1, le=500),
    _admin: UserResponse = Depends(require_roles("admin")),
    container: AppContainer = Depends(get_container),
) -> list[UserResponse]:
    return await asyncio.to_thread(container.auth_service.list_users, limit=limit)


@router.post(
    "/users",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new user account (admin only)",
)
async def create_user(
    request: UserCreateRequest,
    _admin: UserResponse = Depends(require_roles("admin")),
    container: AppContainer = Depends(get_container),
) -> UserResponse:
    return await asyncio.to_thread(container.auth_service.create_user, request)


@router.patch(
    "/users/{user_id}",
    response_model=UserResponse,
    summary="Update user activation status or role (admin only)",
)
async def update_user(
    user_id: str,
    request: UserStatusUpdateRequest,
    _admin: UserResponse = Depends(require_roles("admin")),
    container: AppContainer = Depends(get_container),
) -> UserResponse:
    return await asyncio.to_thread(container.auth_service.update_user, user_id, request)
