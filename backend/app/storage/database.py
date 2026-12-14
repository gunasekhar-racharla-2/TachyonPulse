"""SQLite connection management, WAL initialization, and schema setup."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any, Callable, TypeVar

from app.core.exceptions import StorageError

T = TypeVar("T")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS profiling_sessions (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    target_pid INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'stopped')),
    sample_interval_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    stopped_at TEXT,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS telemetry_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    metric_type TEXT NOT NULL CHECK (metric_type IN ('resource', 'async', 'thread')),
    cpu_percent REAL,
    memory_rss_bytes INTEGER,
    event_loop_lag_ms REAL,
    active_async_tasks INTEGER,
    active_threads INTEGER,
    payload_json TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES profiling_sessions(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_metrics_session_time
    ON telemetry_metrics (session_id, recorded_at DESC);

CREATE TABLE IF NOT EXISTS snapshots (
    id TEXT PRIMARY KEY,
    session_id TEXT,
    label TEXT NOT NULL,
    snapshot_type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    pid INTEGER NOT NULL,
    metadata_json TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES profiling_sessions(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_snapshots_session_time
    ON snapshots (session_id, created_at DESC);

CREATE TABLE IF NOT EXISTS session_comparisons (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    baseline_session_id TEXT NOT NULL,
    comparison_session_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    compatibility_status TEXT NOT NULL,
    overall_status TEXT NOT NULL,
    regression_count INTEGER NOT NULL,
    improvement_count INTEGER NOT NULL,
    result_json TEXT NOT NULL,
    FOREIGN KEY (baseline_session_id) REFERENCES profiling_sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (comparison_session_id) REFERENCES profiling_sessions(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_comparisons_created
    ON session_comparisons (created_at DESC);

CREATE TABLE IF NOT EXISTS incidents (
    id TEXT PRIMARY KEY,
    target_id TEXT NOT NULL,
    target_name TEXT NOT NULL,
    pid INTEGER,
    health_url TEXT,
    status TEXT NOT NULL CHECK (status IN ('detected', 'investigating', 'recovered')),
    severity TEXT NOT NULL CHECK (severity IN ('critical', 'warning', 'info')),
    failure_kind TEXT NOT NULL,
    detection_reason TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    recovered_at TEXT,
    occurrence_count INTEGER NOT NULL DEFAULT 1,
    snapshot_id TEXT,
    capabilities_json TEXT NOT NULL,
    details_json TEXT NOT NULL,
    FOREIGN KEY (snapshot_id) REFERENCES snapshots(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_incidents_status_time
    ON incidents (status, detected_at DESC);

CREATE TABLE IF NOT EXISTS watch_targets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    pid INTEGER,
    health_url TEXT,
    check_interval_ms INTEGER NOT NULL,
    timeout_ms INTEGER NOT NULL,
    cooldown_sec REAL NOT NULL,
    failure_threshold INTEGER NOT NULL,
    check_event_loop INTEGER NOT NULL CHECK (check_event_loop IN (0, 1)),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_checked_at TEXT,
    last_status TEXT NOT NULL DEFAULT 'pending',
    last_latency_ms REAL,
    last_error TEXT,
    active_incident_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (active_incident_id) REFERENCES incidents(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_watch_targets_enabled_created
    ON watch_targets (enabled, created_at ASC);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('viewer', 'operator', 'admin')),
    is_active INTEGER NOT NULL CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS revoked_tokens (
    jti TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_revoked_tokens_expires
    ON revoked_tokens (expires_at ASC);
"""


class SQLiteDatabase:
    """Thread-safe SQLite wrapper supporting WAL mode and schema initialization."""

    def __init__(self, db_path: Path | str, *, busy_timeout_ms: int = 5000) -> None:
        self._db_path = db_path
        self._busy_timeout_ms = busy_timeout_ms
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._wal_enabled = False

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._conn is not None

    @property
    def wal_enabled(self) -> bool:
        return self._wal_enabled

    def initialize(self) -> None:
        """Open SQLite connection, configure pragmas/WAL, and ensure tables exist."""
        with self._lock:
            try:
                if self._db_path != ":memory:":
                    path_obj = Path(self._db_path)
                    path_obj.parent.mkdir(parents=True, exist_ok=True)
                    conn_target = str(path_obj)
                else:
                    conn_target = ":memory:"

                self._conn = sqlite3.connect(
                    conn_target,
                    timeout=self._busy_timeout_ms / 1000.0,
                    check_same_thread=False,
                )
                self._conn.row_factory = sqlite3.Row
                self._conn.execute("PRAGMA foreign_keys = ON;")
                self._conn.execute(f"PRAGMA busy_timeout = {int(self._busy_timeout_ms)};")

                if conn_target != ":memory:":
                    row = self._conn.execute("PRAGMA journal_mode = WAL;").fetchone()
                    mode = str(row[0]).lower() if row else ""
                    self._wal_enabled = mode == "wal"
                    self._conn.execute("PRAGMA synchronous = NORMAL;")
                else:
                    self._wal_enabled = False

                self._conn.executescript(_SCHEMA_SQL)
                self._conn.commit()
            except sqlite3.Error as exc:
                raise StorageError(
                    f"Failed to initialize SQLite database: {exc}",
                    details={"db_path": str(self._db_path)},
                ) from exc

    def close(self) -> None:
        """Close SQLite connection safely."""
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.Error:
                    pass
                finally:
                    self._conn = None

    def run_in_tx(self, fn: Callable[[sqlite3.Connection], T]) -> T:
        """Execute a synchronous database operation inside a locked transaction."""
        with self._lock:
            if self._conn is None:
                raise StorageError("Database connection is not initialized.")
            try:
                result = fn(self._conn)
                self._conn.commit()
                return result
            except StorageError:
                self._conn.rollback()
                raise
            except sqlite3.Error as exc:
                self._conn.rollback()
                raise StorageError(
                    f"SQLite operation failed: {exc}",
                    details={"error_type": type(exc).__name__},
                ) from exc

    def ping(self) -> bool:
        """Verify database responsiveness."""
        try:
            return self.run_in_tx(lambda conn: conn.execute("SELECT 1;").fetchone() is not None)
        except StorageError:
            return False
