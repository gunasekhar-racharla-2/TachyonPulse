"""Authentication service coordinating user accounts, login, and token revocation."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from app.auth.security import (
    TokenClaims,
    create_access_token,
    decode_access_token,
    dummy_password_check,
    generate_ephemeral_secret,
    hash_password,
    verify_password,
)
from app.core.config import Settings
from app.core.exceptions import AuthenticationError, ConflictError
from app.models.schemas import (
    BootstrapAdminRequest,
    TokenResponse,
    UserCreateRequest,
    UserResponse,
    UserRole,
    UserStatusUpdateRequest,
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
