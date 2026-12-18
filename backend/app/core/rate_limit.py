"""Atomic SQLite-backed fixed-window rate limiter without plaintext secrets in keys."""

from __future__ import annotations

import hashlib
import logging
import sqlite3
import time

from fastapi import Request

from app.core.audit import emit_security_audit
from app.core.exceptions import RateLimitExceededError
from app.storage.database import SQLiteDatabase

logger = logging.getLogger(__name__)


def extract_rate_limit_client_ip(request: Request) -> str:
    """Extract client IP directly from transport socket without trusting spoofable X-Forwarded-For."""
    if request.client and request.client.host:
        return str(request.client.host).strip()
    return "unknown"


def _hash_subject(bucket: str, subject: str) -> str:
    """Hash rate-limit bucket key so raw secrets, usernames, or IPs are never persisted."""
    digest = hashlib.sha256(f"{bucket}:{subject}".encode("utf-8")).hexdigest()[:32]
    return f"{bucket}:{digest}"


class RateLimiter:
    """Enforces atomic per-window quotas in SQLite across concurrent requests."""

    def __init__(self, database: SQLiteDatabase) -> None:
        self._db = database
        self._write_ops = 0

    def consume(
        self,
        *,
        bucket: str,
        subject: str,
        max_requests: int,
        window_sec: int,
        actor_id: str | None = None,
        enabled: bool = True,
    ) -> int:
        """Consume one unit for `bucket`/`subject` or raise RateLimitExceededError with Retry-After."""
        if not enabled:
            return max_requests

        safe_window = max(1, int(window_sec))
        safe_max = max(1, int(max_requests))
        now_sec = int(time.time())
        window_start = now_sec - (now_sec % safe_window)
        retry_after = max(1, (window_start + safe_window) - now_sec)
        bucket_key = _hash_subject(bucket, subject)

        self._write_ops += 1
        do_prune = (self._write_ops % 50) == 0

        def _op(conn: sqlite3.Connection) -> tuple[bool, int]:
            if do_prune:
                conn.execute(
                    "DELETE FROM rate_limit_buckets WHERE updated_at < ?",
                    (now_sec - 3600,),
                )
            row = conn.execute(
                "SELECT window_start, count FROM rate_limit_buckets WHERE bucket_key = ?",
                (bucket_key,),
            ).fetchone()
            if row is None or int(row["window_start"]) != window_start:
                conn.execute(
                    """
                    INSERT INTO rate_limit_buckets (bucket_key, window_start, count, updated_at)
                    VALUES (?, ?, 1, ?)
                    ON CONFLICT(bucket_key) DO UPDATE SET
                        window_start = excluded.window_start,
                        count = 1,
                        updated_at = excluded.updated_at
                    """,
                    (bucket_key, window_start, now_sec),
                )
                return True, safe_max - 1

            current_count = int(row["count"])
            if current_count >= safe_max:
                return False, 0

            conn.execute(
                """
                UPDATE rate_limit_buckets
                SET count = count + 1, updated_at = ?
                WHERE bucket_key = ? AND window_start = ?
                """,
                (now_sec, bucket_key, window_start),
            )
            return True, max(0, safe_max - (current_count + 1))

        allowed, remaining = self._db.run_in_tx(_op)
        if not allowed:
            emit_security_audit(
                "rate_limit_exceeded",
                f"Rate limit exceeded on bucket '{bucket}'.",
                level=logging.WARNING,
                actor_id=actor_id,
                resource_type="rate_limit",
                resource_id=bucket,
                outcome="denied",
                bucket=bucket,
                limit=safe_max,
                window_sec=safe_window,
                retry_after_seconds=retry_after,
            )
            raise RateLimitExceededError(
                f"Rate limit exceeded for '{bucket}'. Retry after {retry_after} seconds.",
                details={
                    "bucket": bucket,
                    "limit": safe_max,
                    "window_seconds": safe_window,
                    "retry_after_seconds": retry_after,
                },
            )
        return remaining
