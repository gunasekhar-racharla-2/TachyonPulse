"""Authentication service coordinating user accounts, login, and token revocation."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from app.auth.security import (
    ROLE_RANK,
    TokenClaims,
    create_access_token,
    decode_access_token,
    dummy_password_check,
    generate_api_key,
    generate_ephemeral_secret,
    generate_ws_ticket,
    hash_password,
    hash_ws_ticket,
    parse_api_key_id,
    verify_api_key_hash,
    verify_password,
)
from app.core.audit import emit_security_audit
from app.core.config import Settings
from app.core.exceptions import AuthenticationError, AuthorizationError, ConflictError
from app.models.schemas import (
    ApiKeyCreateRequest,
    ApiKeyCreatedResponse,
    ApiKeyResponse,
    BootstrapAdminRequest,
    LegacyClaimResponse,
    LegacySummaryResponse,
    TokenResponse,
    UserCreateRequest,
    UserResponse,
    UserRole,
    UserStatusUpdateRequest,
    WsTicketResponse,
)
from app.storage.repository import ProfilerRepository

security_logger = logging.getLogger("app.security")


class AuthService:
    """Manages local user accounts, token issuance, expiry validation, and revocation."""

    def __init__(self, *, settings: Settings, repository: ProfilerRepository) -> None:
        self._settings = settings
        self._repo = repository
        if settings.auth_secret_key and settings.auth_secret_key.strip():
            self._secret_key = settings.auth_secret_key.strip()
        else:
            self._secret_key = generate_ephemeral_secret()
            if settings.auth_mode == "required":
                logging.getLogger(__name__).warning(
                    "TACHYON_AUTH_SECRET_KEY is not set; using an ephemeral signing key for this process."
                )

    def ensure_bootstrap_admin(self) -> UserResponse | None:
        """Create initial admin account from environment variables only when users table is empty."""
        username = (self._settings.auth_bootstrap_admin_username or "").strip()
        password = self._settings.auth_bootstrap_admin_password or ""
        if not username or not password:
            return None
        if self._repo.count_users() > 0:
            return None
        req = BootstrapAdminRequest(username=username, password=password)
        user = self._repo.create_user(
            username=req.username,
            password_hash=hash_password(req.password),
            role="admin",
            is_active=True,
        )
        security_logger.info(
            "Bootstrap admin user initialized from environment configuration.",
            extra={"event": "bootstrap_admin_env", "username": user.username, "user_id": user.id},
        )
        return user

    def bootstrap_initial_admin(self, request: BootstrapAdminRequest) -> UserResponse:
        """Provision the very first admin account if and only if zero users exist."""
        if self._repo.count_users() > 0:
            raise ConflictError(
                "Initial admin bootstrap is disabled because users already exist.",
                details={},
            )
        user = self._repo.create_user(
            username=request.username,
            password_hash=hash_password(request.password),
            role="admin",
            is_active=True,
        )
        security_logger.info(
            "Initial admin account bootstrapped via API.",
            extra={"event": "bootstrap_admin_api", "username": user.username, "user_id": user.id},
        )
        return user

    def login(self, *, username: str, password: str) -> TokenResponse:
        """Validate username and password and return a signed bearer token."""
        record = self._repo.get_user_auth_record(username)
        if record is None:
            dummy_password_check(password)
            security_logger.warning(
                "Failed login attempt for unknown username.",
                extra={"event": "auth_login_failure", "username": username.strip().lower()},
            )
            raise AuthenticationError("Invalid username or password.")

        user, password_hash = record
        if not verify_password(password, password_hash):
            security_logger.warning(
                "Failed login attempt due to invalid password.",
                extra={"event": "auth_login_failure", "username": user.username, "user_id": user.id},
            )
            raise AuthenticationError("Invalid username or password.")

        if not user.is_active:
            security_logger.warning(
                "Failed login attempt for deactivated account.",
                extra={"event": "auth_login_inactive", "username": user.username, "user_id": user.id},
            )
            raise AuthenticationError("User account is disabled.")

        token, _jti, expires_at = create_access_token(
            user_id=user.id,
            username=user.username,
            role=user.role,
            secret_key=self._secret_key,
            ttl_seconds=self._settings.auth_token_ttl_seconds,
        )
        security_logger.info(
            "User logged in cleanly.",
            extra={"event": "auth_login_success", "username": user.username, "user_id": user.id},
        )
        return TokenResponse(
            access_token=token,
            token_type="bearer",
            expires_in=self._settings.auth_token_ttl_seconds,
            expires_at=expires_at,
            user=user,
        )

    def authenticate_bearer_token(self, token: str) -> tuple[UserResponse, TokenClaims]:
        """Validate signature, expiration, revocation state, and active user status."""
        claims = decode_access_token(token, secret_key=self._secret_key)
        if self._repo.is_token_revoked(claims.jti):
            security_logger.warning(
                "Rejected revoked access token.",
                extra={"event": "auth_token_revoked", "user_id": claims.user_id, "jti": claims.jti},
            )
            raise AuthenticationError("Access token has been revoked.")

        try:
            user = self._repo.get_user_by_id(claims.user_id)
        except Exception as exc:
            raise AuthenticationError("Token subject account no longer exists.") from exc

        if not user.is_active:
            raise AuthenticationError("User account is disabled.")
        return user, claims

    def revoke_token(self, claims: TokenClaims) -> None:
        """Revoke a token by `jti` and prune expired entries."""
        self._repo.revoke_token(
            jti=claims.jti,
            user_id=claims.user_id,
            expires_at=claims.expires_at,
        )
        self._repo.prune_revoked_tokens(now=datetime.now(timezone.utc))
        security_logger.info(
            "Access token revoked on logout.",
            extra={"event": "auth_logout_revoked", "user_id": claims.user_id, "jti": claims.jti},
        )

    def create_user(self, request: UserCreateRequest) -> UserResponse:
        """Create a new team user account (admin-only at REST boundary)."""
        user = self._repo.create_user(
            username=request.username,
            password_hash=hash_password(request.password),
            role=request.role,
            is_active=True,
        )
        security_logger.info(
            "User account created.",
            extra={"event": "auth_user_created", "user_id": user.id, "role": user.role},
        )
        return user

    def list_users(self, *, limit: int = 100) -> list[UserResponse]:
        return self._repo.list_users(limit=limit)

    def update_user(self, user_id: str, request: UserStatusUpdateRequest) -> UserResponse:
        return self._repo.update_user(
            user_id,
            is_active=request.is_active,
            role=request.role,
        )

    def count_users(self) -> int:
        return self._repo.count_users()

    # -----------------------------------------------------------------------
    # Scoped API Keys & Audited Legacy Ownership Claims
    # -----------------------------------------------------------------------

    def create_api_key(
        self,
        *,
        user: UserResponse,
        request: ApiKeyCreateRequest,
    ) -> ApiKeyCreatedResponse:
        requested_role: UserRole = request.role or user.role
        if ROLE_RANK[requested_role] > ROLE_RANK[user.role]:
            raise AuthorizationError(
                f"Cannot create an API key with role '{requested_role}' exceeding caller role '{user.role}'.",
                details={"caller_role": user.role, "requested_role": requested_role},
            )

        key_id, prefix, full_token, key_hash = generate_api_key()
        expires_at = (
            datetime.now(timezone.utc) + timedelta(days=request.expires_in_days)
            if request.expires_in_days is not None
            else None
        )
        record = self._repo.create_api_key(
            key_id=key_id,
            user_id=user.id,
            name=request.name,
            key_prefix=prefix,
            key_hash=key_hash,
            role=requested_role,
            expires_at=expires_at,
        )
        security_logger.info(
            "API key created.",
            extra={
                "event": "api_key_created",
                "key_id": key_id,
                "user_id": user.id,
                "role": requested_role,
            },
        )
        return ApiKeyCreatedResponse(api_key=record, secret_key=full_token)

    def authenticate_api_key(self, raw_key: str) -> UserResponse:
        """Validate `tpk_<id>.<secret>`, hash, expiration, revocation, active owner, and update last_used."""
        key_id = parse_api_key_id(raw_key)
        record = self._repo.get_api_key_auth_record(key_id)
        if record is None:
            security_logger.warning(
                "Rejected unknown API key.",
                extra={"event": "api_key_invalid", "key_id": key_id},
            )
            raise AuthenticationError("Invalid API key.")

        api_key, stored_hash, user = record
        if not verify_api_key_hash(raw_key, stored_hash):
            security_logger.warning(
                "Rejected API key due to secret mismatch.",
                extra={"event": "api_key_invalid", "key_id": key_id, "user_id": user.id},
            )
            raise AuthenticationError("Invalid API key.")

        if api_key.revoked_at is not None:
            security_logger.warning(
                "Rejected revoked API key.",
                extra={"event": "api_key_revoked", "key_id": key_id, "user_id": user.id},
            )
            raise AuthenticationError("API key has been revoked.")

        now_utc = datetime.now(timezone.utc)
        if api_key.expires_at is not None and now_utc >= api_key.expires_at:
            security_logger.warning(
                "Rejected expired API key.",
                extra={"event": "api_key_expired", "key_id": key_id, "user_id": user.id},
            )
            raise AuthenticationError("API key has expired.")

        if not user.is_active:
            raise AuthenticationError("API key owner account is disabled.")

        self._repo.touch_api_key_last_used(key_id)
        # Apply key's scoped effective role (cannot exceed active user role).
        effective_role = (
            api_key.role if ROLE_RANK[api_key.role] <= ROLE_RANK[user.role] else user.role
        )
        return user.model_copy(update={"role": effective_role})

    def list_api_keys(
        self,
        *,
        caller: UserResponse,
        include_all: bool = False,
        limit: int = 100,
    ) -> list[ApiKeyResponse]:
        if include_all:
            if caller.role != "admin":
                raise AuthorizationError(
                    "Only administrators can list API keys across all users.",
                    details={"caller_role": caller.role},
                )
            security_logger.info(
                "Admin queried cross-user API keys list.",
                extra={"event": "admin_cross_tenant_access", "admin_id": caller.id, "resource": "api_keys"},
            )
            return self._repo.list_api_keys(user_id=None, limit=limit)
        return self._repo.list_api_keys(user_id=caller.id, limit=limit)

    def revoke_api_key(
        self,
        *,
        key_id: str,
        caller: UserResponse,
        admin_override: bool = False,
    ) -> ApiKeyResponse:
        if admin_override:
            if caller.role != "admin":
                raise AuthorizationError(
                    "Only administrators may revoke another user's API key.",
                    details={"caller_role": caller.role},
                )
            revoked = self._repo.revoke_api_key(key_id, owner_id=None)
            security_logger.info(
                "Admin revoked API key via explicit override.",
                extra={
                    "event": "api_key_admin_revoked",
                    "admin_id": caller.id,
                    "target_user_id": revoked.user_id,
                    "key_id": key_id,
                },
            )
            return revoked

        revoked = self._repo.revoke_api_key(key_id, owner_id=caller.id)
        security_logger.info(
            "User revoked own API key.",
            extra={"event": "api_key_revoked_by_owner", "user_id": caller.id, "key_id": key_id},
        )
        return revoked

    def get_legacy_unowned_summary(self, *, admin: UserResponse) -> LegacySummaryResponse:
        summary = self._repo.get_legacy_unowned_summary()
        security_logger.info(
            "Admin inspected legacy unowned records summary.",
            extra={
                "event": "admin_legacy_summary_viewed",
                "admin_id": admin.id,
                "legacy_total": summary.total,
            },
        )
        return summary

    def claim_legacy_unowned_records(
        self,
        *,
        admin: UserResponse,
        target_user_id: str,
    ) -> LegacyClaimResponse:
        result = self._repo.claim_legacy_unowned_records(target_user_id)
        security_logger.warning(
            "Admin explicitly assigned legacy_unowned records to user.",
            extra={
                "event": "admin_legacy_ownership_claimed",
                "admin_id": admin.id,
                "target_user_id": target_user_id,
                "claimed_sessions": result.claimed_counts.sessions,
                "claimed_snapshots": result.claimed_counts.snapshots,
                "claimed_comparisons": result.claimed_counts.comparisons,
                "claimed_incidents": result.claimed_counts.incidents,
                "claimed_watch_targets": result.claimed_counts.watch_targets,
            },
        )
        return result

    # -----------------------------------------------------------------------
    # Short-Lived Single-Use WebSocket Tickets (Phase 10 Day 4)
    # -----------------------------------------------------------------------

    def issue_ws_ticket(
        self,
        *,
        user: UserResponse,
        bound_session_jti: str | None = None,
    ) -> WsTicketResponse:
        """Mint a short-lived single-use ticket bound to the authenticated user & session."""
        raw_ticket, ticket_hash = generate_ws_ticket()
        ttl = self._settings.ws_ticket_ttl_seconds
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl)
        self._repo.create_ws_ticket(
            ticket_hash=ticket_hash,
            user_id=user.id,
            role=user.role,
            bound_session_jti=bound_session_jti,
            expires_at=expires_at,
        )
        emit_security_audit(
            "ws_ticket_issued",
            "Issued short-lived WebSocket authentication ticket.",
            actor_id=user.id,
            resource_type="ws_ticket",
            outcome="success",
            role=user.role,
            ttl_seconds=ttl,
            ticket_fingerprint=ticket_hash[:12],
        )
        return WsTicketResponse(ticket=raw_ticket, expires_in=ttl, expires_at=expires_at)

    def consume_ws_ticket(self, raw_ticket: str) -> UserResponse:
        """Validate and consume a single-use WebSocket ticket atomically."""
        trimmed = raw_ticket.strip()
        if not trimmed.startswith("ws1_") or len(trimmed) < 20:
            emit_security_audit(
                "ws_auth_failure",
                "Rejected malformed WebSocket authentication ticket.",
                level=logging.WARNING,
                resource_type="ws_ticket",
                outcome="denied",
                reason="malformed_ticket",
            )
            raise AuthenticationError("Invalid or expired WebSocket ticket.")

        ticket_hash = hash_ws_ticket(trimmed)
        consumed = self._repo.consume_ws_ticket(ticket_hash)
        if consumed is None:
            emit_security_audit(
                "ws_auth_failure",
                "Rejected expired, reused, revoked, or unknown WebSocket ticket.",
                level=logging.WARNING,
                resource_type="ws_ticket",
                outcome="denied",
                reason="invalid_expired_or_reused_ticket",
                ticket_fingerprint=ticket_hash[:12],
            )
            raise AuthenticationError("Invalid, expired, or already used WebSocket ticket.")

        user, ticket_role, _bound_jti = consumed
        if not user.is_active:
            emit_security_audit(
                "ws_auth_failure",
                "Rejected WebSocket ticket belonging to inactive user.",
                level=logging.WARNING,
                actor_id=user.id,
                resource_type="ws_ticket",
                outcome="denied",
                reason="user_inactive",
            )
            raise AuthenticationError("User account is disabled.")

        effective_role = (
            ticket_role if ROLE_RANK[ticket_role] <= ROLE_RANK[user.role] else user.role
        )
        return user.model_copy(update={"role": effective_role})
