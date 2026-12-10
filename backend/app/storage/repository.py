"""Repository operations for profiling sessions, telemetry metrics, and snapshots."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from app.core.exceptions import ResourceNotFoundError
from app.models.schemas import MetricRecord, SessionResponse, SnapshotResponse
from app.storage.database import SQLiteDatabase


class ProfilerRepository:
    """Data-access layer over SQLiteDatabase for sessions, metrics, and snapshots."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self._db = db

    @staticmethod
    def _parse_dt(value: str | None) -> datetime | None:
        if value is None:
            return None
        return datetime.fromisoformat(value)

    def create_session(
        self,
        *,
        name: str,
        target_pid: int,
        sample_interval_ms: int,
        notes: str | None = None,
    ) -> SessionResponse:
        session_id = uuid.uuid4().hex
        created_at = datetime.now(timezone.utc)
        created_iso = created_at.isoformat()

        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO profiling_sessions
                    (id, name, target_pid, status, sample_interval_ms, created_at, stopped_at, notes)
                VALUES (?, ?, ?, 'active', ?, ?, NULL, ?)
                """,
                (session_id, name, target_pid, sample_interval_ms, created_iso, notes),
            )

        self._db.run_in_tx(_op)
        return SessionResponse(
            id=session_id,
            name=name,
            target_pid=target_pid,
            status="active",
            sample_interval_ms=sample_interval_ms,
            created_at=created_at,
            stopped_at=None,
            notes=notes,
            metrics_count=0,
            snapshots_count=0,
        )

    def stop_session(
        self,
        session_id: str,
        *,
        append_note: str | None = None,
    ) -> SessionResponse:
        stopped_at = datetime.now(timezone.utc)
        stopped_iso = stopped_at.isoformat()

        def _op(conn: sqlite3.Connection) -> sqlite3.Row:
            row = conn.execute(
                "SELECT * FROM profiling_sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                raise ResourceNotFoundError(
                    f"Profiling session '{session_id}' was not found.",
                    details={"session_id": session_id},
                )
            notes = row["notes"]
            if append_note:
                notes = f"{notes}\n{append_note}".strip() if notes else append_note

            effective_stopped = row["stopped_at"] or stopped_iso
            conn.execute(
                """
                UPDATE profiling_sessions
                SET status = 'stopped', stopped_at = ?, notes = ?
                WHERE id = ?
                """,
                (effective_stopped, notes, session_id),
            )
            return self._fetch_session_row(conn, session_id)

        updated = self._db.run_in_tx(_op)
        return self._row_to_session(updated)

    def get_session(self, session_id: str) -> SessionResponse:
        def _op(conn: sqlite3.Connection) -> sqlite3.Row:
            return self._fetch_session_row(conn, session_id)

        row = self._db.run_in_tx(_op)
        return self._row_to_session(row)

    def list_sessions(self, *, limit: int = 50) -> list[SessionResponse]:
        bounded_limit = max(1, min(limit, 200))

        def _op(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            return conn.execute(
                """
                SELECT s.*,
                    (SELECT COUNT(*) FROM telemetry_metrics m WHERE m.session_id = s.id) AS metrics_count,
                    (SELECT COUNT(*) FROM snapshots sn WHERE sn.session_id = s.id) AS snapshots_count
                FROM profiling_sessions s
                ORDER BY s.created_at DESC
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()

        rows = self._db.run_in_tx(_op)
        return [self._row_to_session(r) for r in rows]

    def record_metric(
        self,
        *,
        session_id: str,
        metric_type: Literal["resource", "async", "thread"],
        recorded_at: datetime,
        payload: dict[str, Any],
        cpu_percent: float | None = None,
        memory_rss_bytes: int | None = None,
        event_loop_lag_ms: float | None = None,
        active_async_tasks: int | None = None,
        active_threads: int | None = None,
    ) -> MetricRecord:
        recorded_iso = recorded_at.isoformat()
        payload_json = json.dumps(payload, default=str)

        def _op(conn: sqlite3.Connection) -> int:
            exists = conn.execute(
                "SELECT 1 FROM profiling_sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
            if exists is None:
                raise ResourceNotFoundError(
                    f"Profiling session '{session_id}' was not found.",
                    details={"session_id": session_id},
                )
            cursor = conn.execute(
                """
                INSERT INTO telemetry_metrics (
                    session_id, recorded_at, metric_type, cpu_percent, memory_rss_bytes,
                    event_loop_lag_ms, active_async_tasks, active_threads, payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    recorded_iso,
                    metric_type,
                    cpu_percent,
                    memory_rss_bytes,
                    event_loop_lag_ms,
                    active_async_tasks,
                    active_threads,
                    payload_json,
                ),
            )
            return int(cursor.lastrowid)

        metric_id = self._db.run_in_tx(_op)
        return MetricRecord(
            id=metric_id,
            session_id=session_id,
            recorded_at=recorded_at,
            metric_type=metric_type,
            cpu_percent=cpu_percent,
            memory_rss_bytes=memory_rss_bytes,
            event_loop_lag_ms=event_loop_lag_ms,
            active_async_tasks=active_async_tasks,
            active_threads=active_threads,
            payload=payload,
        )

    def list_metrics(
        self,
        session_id: str,
        *,
        metric_type: Literal["resource", "async", "thread"] | None = None,
        limit: int = 200,
    ) -> list[MetricRecord]:
        bounded_limit = max(1, min(limit, 1000))

        def _op(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            self._fetch_session_row(conn, session_id)
            if metric_type is not None:
                return conn.execute(
                    """
                    SELECT * FROM telemetry_metrics
                    WHERE session_id = ? AND metric_type = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (session_id, metric_type, bounded_limit),
                ).fetchall()
            return conn.execute(
                """
                SELECT * FROM telemetry_metrics
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (session_id, bounded_limit),
            ).fetchall()

        rows = self._db.run_in_tx(_op)
        return [
            MetricRecord(
                id=int(r["id"]),
                session_id=r["session_id"],
                recorded_at=datetime.fromisoformat(r["recorded_at"]),
                metric_type=r["metric_type"],
                cpu_percent=r["cpu_percent"],
                memory_rss_bytes=r["memory_rss_bytes"],
                event_loop_lag_ms=r["event_loop_lag_ms"],
                active_async_tasks=r["active_async_tasks"],
                active_threads=r["active_threads"],
                payload=json.loads(r["payload_json"]),
            )
            for r in rows
        ]

    def create_snapshot(
        self,
        *,
        session_id: str | None,
        label: str,
        snapshot_type: str,
        pid: int,
        metadata: dict[str, Any],
        payload: dict[str, Any],
    ) -> SnapshotResponse:
        snapshot_id = uuid.uuid4().hex
        created_at = datetime.now(timezone.utc)
        created_iso = created_at.isoformat()
        meta_json = json.dumps(metadata, default=str)
        payload_json = json.dumps(payload, default=str)

        def _op(conn: sqlite3.Connection) -> None:
            if session_id is not None:
                self._fetch_session_row(conn, session_id)
            conn.execute(
                """
                INSERT INTO snapshots
                    (id, session_id, label, snapshot_type, created_at, pid, metadata_json, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot_id,
                    session_id,
                    label,
                    snapshot_type,
                    created_iso,
                    pid,
                    meta_json,
                    payload_json,
                ),
            )

        self._db.run_in_tx(_op)
        return SnapshotResponse(
            id=snapshot_id,
            session_id=session_id,
            label=label,
            snapshot_type=snapshot_type,
            created_at=created_at,
            pid=pid,
            metadata=metadata,
            payload=payload,
        )

    def get_snapshot(self, snapshot_id: str) -> SnapshotResponse:
        def _op(conn: sqlite3.Connection) -> sqlite3.Row:
            row = conn.execute(
                "SELECT * FROM snapshots WHERE id = ?",
                (snapshot_id,),
            ).fetchone()
            if row is None:
                raise ResourceNotFoundError(
                    f"Snapshot '{snapshot_id}' was not found.",
                    details={"snapshot_id": snapshot_id},
                )
            return row

        row = self._db.run_in_tx(_op)
        return self._row_to_snapshot(row)

    def list_snapshots(
        self,
        *,
        session_id: str | None = None,
        limit: int = 50,
    ) -> list[SnapshotResponse]:
        bounded_limit = max(1, min(limit, 200))

        def _op(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            if session_id is not None:
                return conn.execute(
                    """
                    SELECT * FROM snapshots
                    WHERE session_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (session_id, bounded_limit),
                ).fetchall()
            return conn.execute(
                """
                SELECT * FROM snapshots
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()

        rows = self._db.run_in_tx(_op)
        return [self._row_to_snapshot(r) for r in rows]

    @staticmethod
    def _fetch_session_row(conn: sqlite3.Connection, session_id: str) -> sqlite3.Row:
        row = conn.execute(
            """
            SELECT s.*,
                (SELECT COUNT(*) FROM telemetry_metrics m WHERE m.session_id = s.id) AS metrics_count,
                (SELECT COUNT(*) FROM snapshots sn WHERE sn.session_id = s.id) AS snapshots_count
            FROM profiling_sessions s
            WHERE s.id = ?
            """,
            (session_id,),
        ).fetchone()
        if row is None:
            raise ResourceNotFoundError(
                f"Profiling session '{session_id}' was not found.",
                details={"session_id": session_id},
            )
        return row

    @classmethod
    def _row_to_session(cls, row: sqlite3.Row) -> SessionResponse:
        return SessionResponse(
            id=row["id"],
            name=row["name"],
            target_pid=int(row["target_pid"]),
            status=row["status"],
            sample_interval_ms=int(row["sample_interval_ms"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            stopped_at=cls._parse_dt(row["stopped_at"]),
            notes=row["notes"],
            metrics_count=int(row["metrics_count"]) if "metrics_count" in row.keys() else 0,
            snapshots_count=int(row["snapshots_count"]) if "snapshots_count" in row.keys() else 0,
        )

    @staticmethod
    def _row_to_snapshot(row: sqlite3.Row) -> SnapshotResponse:
        return SnapshotResponse(
            id=row["id"],
            session_id=row["session_id"],
            label=row["label"],
            snapshot_type=row["snapshot_type"],
            created_at=datetime.fromisoformat(row["created_at"]),
            pid=int(row["pid"]),
            metadata=json.loads(row["metadata_json"]),
            payload=json.loads(row["payload_json"]),
        )
