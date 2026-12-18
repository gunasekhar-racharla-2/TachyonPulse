"""Cryptographic primitives for password hashing and HMAC-SHA256 bearer tokens."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.core.exceptions import AuthenticationError
from app.models.schemas import UserRole

_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_TOKEN_PREFIX = "tp1"
_API_KEY_PREFIX = "tpk_"
ROLE_RANK: dict[UserRole, int] = {"viewer": 1, "operator": 2, "admin": 3}


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * ((4 - (len(encoded) % 4)) % 4)
    return base64.urlsafe_b64decode(f"{encoded}{padding}".encode("ascii"))


def hash_password(password: str) -> str:
    """Hash a plaintext password using scrypt with a unique random 16-byte salt."""
    if not password:
        raise ValueError("Password cannot be empty.")
    salt = os.urandom(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return (
        f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}$"
        f"{_b64url_encode(salt)}${_b64url_encode(digest)}"
    )


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored scrypt digest using constant-time comparison."""
    try:
        parts = stored_hash.split("$")
        if len(parts) != 6 or parts[0] != "scrypt":
            return False
        n_val = int(parts[1])
        r_val = int(parts[2])
        p_val = int(parts[3])
        salt = _b64url_decode(parts[4])
        expected = _b64url_decode(parts[5])
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n_val,
            r=r_val,
            p=p_val,
            dklen=len(expected),
        )
        return hmac.compare_digest(derived, expected)
    except Exception:
        return False


@dataclass(frozen=True)
class TokenClaims:
    """Validated identity claims extracted from a signed access token."""

    user_id: str
    username: str
    role: UserRole
    jti: str
    issued_at: datetime
    expires_at: datetime


def create_access_token(
    *,
    user_id: str,
    username: str,
    role: UserRole,
    secret_key: str,
    ttl_seconds: int,
    now_ts: float | None = None,
) -> tuple[str, str, datetime]:
    """Create a signed compact HMAC-SHA256 bearer token returning `(token, jti, expires_at)`."""
    if not secret_key:
        raise ValueError("Signing secret key cannot be empty.")
    issued_epoch = int(now_ts if now_ts is not None else time.time())
    exp_epoch = issued_epoch + max(1, int(ttl_seconds))
    jti = uuid.uuid4().hex
    payload = {
        "typ": "access",
        "sub": user_id,
        "usr": username,
        "role": role,
        "jti": jti,
        "iat": issued_epoch,
        "exp": exp_epoch,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_seg = _b64url_encode(payload_bytes)
    signing_input = f"{_TOKEN_PREFIX}.{payload_seg}".encode("ascii")
    sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    token = f"{_TOKEN_PREFIX}.{payload_seg}.{_b64url_encode(sig)}"
    return token, jti, datetime.fromtimestamp(exp_epoch, tz=timezone.utc)


def decode_access_token(
    token: str,
    *,
    secret_key: str,
    now_ts: float | None = None,
) -> TokenClaims:
    """Verify HMAC signature, payload structure, and expiration on an access token."""
    parts = token.strip().split(".")
    if len(parts) != 3 or parts[0] != _TOKEN_PREFIX:
        raise AuthenticationError("Invalid access token format.")
    prefix, payload_seg, sig_seg = parts
    signing_input = f"{prefix}.{payload_seg}".encode("ascii")
    expected_sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    try:
        actual_sig = _b64url_decode(sig_seg)
    except Exception as exc:
        raise AuthenticationError("Malformed access token signature.") from exc

    if not hmac.compare_digest(actual_sig, expected_sig):
        raise AuthenticationError("Invalid access token signature.")

    try:
        data = json.loads(_b64url_decode(payload_seg).decode("utf-8"))
    except Exception as exc:
        raise AuthenticationError("Malformed access token payload.") from exc

    if not isinstance(data, dict) or data.get("typ") != "access":
        raise AuthenticationError("Unsupported token type.")

    sub = data.get("sub")
    usr = data.get("usr")
    role = data.get("role")
    jti = data.get("jti")
    iat = data.get("iat")
    exp = data.get("exp")
    if (
        not isinstance(sub, str)
        or not isinstance(usr, str)
        or role not in ("viewer", "operator", "admin")
        or not isinstance(jti, str)
        or not isinstance(iat, (int, float))
        or not isinstance(exp, (int, float))
    ):
        raise AuthenticationError("Missing required token claims.")

    current_ts = float(now_ts if now_ts is not None else time.time())
    if current_ts >= float(exp):
        raise AuthenticationError("Access token has expired.")

    return TokenClaims(
        user_id=sub,
        username=usr,
        role=role,
        jti=jti,
        issued_at=datetime.fromtimestamp(float(iat), tz=timezone.utc),
        expires_at=datetime.fromtimestamp(float(exp), tz=timezone.utc),
    )


def generate_ephemeral_secret() -> str:
    """Return a high-entropy process-local fallback secret when development key is unset."""
    return secrets.token_urlsafe(32)


def generate_api_key() -> tuple[str, str, str, str]:
    """Generate a new API key returning `(key_id, prefix, full_token, sha256_hex)`."""
    key_id = uuid.uuid4().hex[:12]
    secret = secrets.token_urlsafe(32)
    prefix = f"{_API_KEY_PREFIX}{key_id}"
    full_token = f"{prefix}.{secret}"
    key_hash = hash_api_key_token(full_token)
    return key_id, prefix, full_token, key_hash


def hash_api_key_token(full_token: str) -> str:
    """Return deterministic SHA-256 hex digest for constant-time API key lookup."""
    return hashlib.sha256(full_token.strip().encode("utf-8")).hexdigest()


def parse_api_key_id(full_token: str) -> str:
    """Validate syntactic API key structure (`tpk_<12hex>.<secret>`) and extract key ID."""
    trimmed = full_token.strip()
    if not trimmed.startswith(_API_KEY_PREFIX) or "." not in trimmed:
        raise AuthenticationError("Invalid API key format.")
    prefix_part, secret_part = trimmed.split(".", 1)
    key_id = prefix_part[len(_API_KEY_PREFIX) :]
    if len(key_id) != 12 or not key_id.isalnum() or len(secret_part) < 16:
        raise AuthenticationError("Invalid API key format.")
    return key_id


def verify_api_key_hash(full_token: str, expected_hash_hex: str) -> bool:
    """Verify full API key token against stored SHA-256 hex hash in constant time."""
    candidate_hash = hash_api_key_token(full_token)
    return hmac.compare_digest(candidate_hash, expected_hash_hex)


def generate_ws_ticket() -> tuple[str, str]:
    """Generate a single-use WebSocket ticket returning `(raw_ticket, sha256_hex)`."""
    raw_ticket = f"ws1_{secrets.token_urlsafe(32)}"
    return raw_ticket, hash_ws_ticket(raw_ticket)


def hash_ws_ticket(raw_ticket: str) -> str:
    """Hash a WebSocket ticket using SHA-256 hex for storage and atomic lookup."""
    return hashlib.sha256(raw_ticket.strip().encode("utf-8")).hexdigest()


def dummy_password_check(password: str) -> None:
    """Run constant-cost scrypt work when an unknown username is supplied."""
    try:
        hashlib.scrypt(
            password.encode("utf-8"),
            salt=b"tachyonpulse-dummy-salt",
            n=_SCRYPT_N,
            r=_SCRYPT_R,
            p=_SCRYPT_P,
            dklen=_SCRYPT_DKLEN,
        )
    except Exception:
        pass
