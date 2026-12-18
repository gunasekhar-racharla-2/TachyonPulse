"""Authentication endpoints for bootstrap, login, token inspection, logout, and users."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.dependencies import (
    enforce_rate_limit,
    get_container,
    get_current_auth,
    get_current_user,
    require_roles,
)
from app.auth.security import TokenClaims
from app.core.container import AppContainer
from app.models.schemas import (
    ApiKeyCreatedResponse,
    ApiKeyCreateRequest,
    ApiKeyResponse,
    BootstrapAdminRequest,
    LegacyClaimRequest,
    LegacyClaimResponse,
    LegacySummaryResponse,
    LoginRequest,
    LogoutResponse,
    TokenResponse,
    UserCreateRequest,
    UserResponse,
    UserStatusUpdateRequest,
    WsTicketResponse,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/bootstrap",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create initial admin user when no users exist",
)
async def bootstrap_admin(
    raw_request: Request,
    request: BootstrapAdminRequest,
    container: AppContainer = Depends(get_container),
) -> UserResponse:
    enforce_rate_limit(
        container,
        raw_request,
        bucket="auth_bootstrap",
        max_requests=container.settings.rate_limit_bootstrap_max,
        window_sec=container.settings.rate_limit_bootstrap_window_sec,
    )
    return await asyncio.to_thread(container.auth_service.bootstrap_initial_admin, request)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate user credentials and issue a signed bearer token",
)
async def login(
    raw_request: Request,
    request: LoginRequest,
    container: AppContainer = Depends(get_container),
) -> TokenResponse:
    enforce_rate_limit(
        container,
        raw_request,
        bucket="auth_login",
        max_requests=container.settings.rate_limit_login_max,
        window_sec=container.settings.rate_limit_login_window_sec,
    )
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


@router.post(
    "/ws-ticket",
    response_model=WsTicketResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Issue a short-lived single-use ticket for WebSocket telemetry connection",
)
async def issue_ws_ticket(
    raw_request: Request,
    user: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> WsTicketResponse:
    enforce_rate_limit(
        container,
        raw_request,
        bucket="ws_ticket",
        max_requests=container.settings.rate_limit_ws_connect_max,
        window_sec=container.settings.rate_limit_ws_connect_window_sec,
        actor=user,
    )
    bound_jti = getattr(raw_request.state, "auth_token_jti", None)
    return await asyncio.to_thread(
        container.auth_service.issue_ws_ticket,
        user=user,
        bound_session_jti=bound_jti,
    )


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


@router.post(
    "/api-keys",
    response_model=ApiKeyCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a scoped API key (secret returned once only)",
)
async def create_api_key(
    raw_request: Request,
    request: ApiKeyCreateRequest,
    user: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> ApiKeyCreatedResponse:
    enforce_rate_limit(
        container,
        raw_request,
        bucket="api_key_manage",
        max_requests=container.settings.rate_limit_api_key_max,
        window_sec=container.settings.rate_limit_api_key_window_sec,
        actor=user,
    )
    return await asyncio.to_thread(
        container.auth_service.create_api_key,
        user=user,
        request=request,
    )


@router.get(
    "/api-keys",
    response_model=list[ApiKeyResponse],
    summary="List API key metadata without secret hashes",
)
async def list_api_keys(
    raw_request: Request,
    include_all: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    user: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> list[ApiKeyResponse]:
    enforce_rate_limit(
        container,
        raw_request,
        bucket="api_key_manage",
        max_requests=container.settings.rate_limit_api_key_max,
        window_sec=container.settings.rate_limit_api_key_window_sec,
        actor=user,
    )
    return await asyncio.to_thread(
        container.auth_service.list_api_keys,
        caller=user,
        include_all=include_all,
        limit=limit,
    )


@router.delete(
    "/api-keys/{key_id}",
    response_model=ApiKeyResponse,
    summary="Revoke an API key immediately",
)
async def revoke_api_key(
    raw_request: Request,
    key_id: str,
    admin_override: bool = Query(default=False),
    user: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> ApiKeyResponse:
    enforce_rate_limit(
        container,
        raw_request,
        bucket="api_key_manage",
        max_requests=container.settings.rate_limit_api_key_max,
        window_sec=container.settings.rate_limit_api_key_window_sec,
        actor=user,
    )
    return await asyncio.to_thread(
        container.auth_service.revoke_api_key,
        key_id=key_id,
        caller=user,
        admin_override=admin_override,
    )


@router.get(
    "/legacy/summary",
    response_model=LegacySummaryResponse,
    summary="Summarize pre-migration legacy_unowned records (admin only)",
)
async def get_legacy_summary(
    admin: UserResponse = Depends(require_roles("admin")),
    container: AppContainer = Depends(get_container),
) -> LegacySummaryResponse:
    return await asyncio.to_thread(
        container.auth_service.get_legacy_unowned_summary,
        admin=admin,
    )


@router.post(
    "/legacy/claim",
    response_model=LegacyClaimResponse,
    summary="Assign legacy_unowned historical records to a specified user (admin only)",
)
async def claim_legacy_records(
    request: LegacyClaimRequest,
    admin: UserResponse = Depends(require_roles("admin")),
    container: AppContainer = Depends(get_container),
) -> LegacyClaimResponse:
    return await asyncio.to_thread(
        container.auth_service.claim_legacy_unowned_records,
        admin=admin,
        target_user_id=request.target_user_id,
    )
