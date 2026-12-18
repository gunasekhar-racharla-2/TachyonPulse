"""Repository operations for profiling sessions, telemetry metrics, and snapshots."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from app.core.exceptions import (
    ConflictError,
    PayloadTooLargeError,
    QuotaExceededError,
    ResourceNotFoundError,
)
from app.models.schemas import (
    ApiKeyResponse,
    ComparisonResultResponse,
    ComparisonSummaryResponse,
    IncidentFailureKind,
    IncidentResponse,
    IncidentStatus,
    LegacyClaimResponse,
    LegacySummaryResponse,
    MetricRecord,
    SessionResponse,
    SnapshotResponse,
    UserResponse,
    UserRole,
    WatchTargetResponse,
)
from app.storage.database import LEGACY_UNOWNED_OWNER_ID, SQLiteDatabase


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
        owner_id: str = LEGACY_UNOWNED_OWNER_ID,
        max_per_user: int | None = None,
        max_global: int | None = None,
    ) -> SessionResponse:
        session_id = uuid.uuid4().hex
        created_at = datetime.now(timezone.utc)
        created_iso = created_at.isoformat()

        def _op(conn: sqlite3.Connection) -> None:
            if max_global is not None:
                row_g = conn.execute(
                    "SELECT COUNT(*) FROM profiling_sessions WHERE status = 'active'"
                ).fetchone()
                active_global = int(row_g[0]) if row_g else 0
                if active_global >= max_global:
                    raise QuotaExceededError(
                        f"Global active profiling session quota ({max_global}) reached.",
                        details={"active_global": active_global, "max_global": max_global},
                    )
            if max_per_user is not None and owner_id != LEGACY_UNOWNED_OWNER_ID:
                row_u = conn.execute(
                    "SELECT COUNT(*) FROM profiling_sessions WHERE status = 'active' AND owner_id = ?",
                    (owner_id,),
                ).fetchone()
                active_user = int(row_u[0]) if row_u else 0
                if active_user >= max_per_user:
                    raise QuotaExceededError(
                        f"Per-user active profiling session quota ({max_per_user}) reached.",
                        details={"active_user": active_user, "max_per_user": max_per_user},
                    )
            conn.execute(
                """
                INSERT INTO profiling_sessions
                    (id, owner_id, name, target_pid, status, sample_interval_ms, created_at, stopped_at, notes)
                VALUES (?, ?, ?, ?, 'active', ?, ?, NULL, ?)
                """,
                (session_id, owner_id, name, target_pid, sample_interval_ms, created_iso, notes),
            )

        self._db.run_in_tx(_op)
        return SessionResponse(
            id=session_id,
            owner_id=owner_id,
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

    def stop_stale_active_sessions(self) -> int:
        """Mark leftover active sessions from an unclean prior shutdown as stopped on startup."""
        stopped_iso = datetime.now(timezone.utc).isoformat()
        note_line = "Auto-stopped on startup: previous runtime exited before stopping session."

        def _op(conn: sqlite3.Connection) -> int:
            cur = conn.execute(
                """
                UPDATE profiling_sessions
                SET status = 'stopped',
                    stopped_at = COALESCE(stopped_at, ?),
                    notes = CASE
                        WHEN notes IS NULL OR notes = '' THEN ?
                        ELSE notes || char(10) || ?
                    END
                WHERE status = 'active'
                """,
                (stopped_iso, note_line, note_line),
            )
            return int(cur.rowcount)

        return self._db.run_in_tx(_op)

    def stop_session(
        self,
        session_id: str,
        *,
        append_note: str | None = None,
        owner_id: str | None = None,
    ) -> SessionResponse:
        stopped_at = datetime.now(timezone.utc)
        stopped_iso = stopped_at.isoformat()

        def _op(conn: sqlite3.Connection) -> sqlite3.Row:
            row = self._fetch_session_row(conn, session_id, owner_id=owner_id)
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
            return self._fetch_session_row(conn, session_id, owner_id=owner_id)

        updated = self._db.run_in_tx(_op)
        return self._row_to_session(updated)

    def get_session(self, session_id: str, *, owner_id: str | None = None) -> SessionResponse:
        def _op(conn: sqlite3.Connection) -> sqlite3.Row:
            return self._fetch_session_row(conn, session_id, owner_id=owner_id)

        row = self._db.run_in_tx(_op)
        return self._row_to_session(row)

    def list_sessions(
        self,
        *,
        limit: int = 50,
        owner_id: str | None = None,
    ) -> list[SessionResponse]:
        bounded_limit = max(1, min(limit, 200))

        def _op(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            if owner_id is not None:
                return conn.execute(
                    """
                    SELECT s.*,
                        (SELECT COUNT(*) FROM telemetry_metrics m WHERE m.session_id = s.id) AS metrics_count,
                        (SELECT COUNT(*) FROM snapshots sn WHERE sn.session_id = s.id) AS snapshots_count
                    FROM profiling_sessions s
                    WHERE s.owner_id = ?
                    ORDER BY s.created_at DESC
                    LIMIT ?
                    """,
                    (owner_id, bounded_limit),
                ).fetchall()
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

    def record_metrics_batch(
        self,
        *,
        session_id: str,
        items: list[dict[str, Any]],
    ) -> int:
        """Persist multiple telemetry metric records for a session in one SQLite transaction."""
        if not items:
            return 0

        rows_to_insert = [
            (
                session_id,
                item["recorded_at"].isoformat(),
                item["metric_type"],
                item.get("cpu_percent"),
                item.get("memory_rss_bytes"),
                item.get("event_loop_lag_ms"),
                item.get("active_async_tasks"),
                item.get("active_threads"),
                json.dumps(item["payload"], default=str),
            )
            for item in items
        ]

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
            conn.executemany(
                """
                INSERT INTO telemetry_metrics (
                    session_id, recorded_at, metric_type, cpu_percent, memory_rss_bytes,
                    event_loop_lag_ms, active_async_tasks, active_threads, payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows_to_insert,
            )
            return len(rows_to_insert)

        return self._db.run_in_tx(_op)

    def list_metrics(
        self,
        session_id: str,
        *,
        metric_type: Literal["resource", "async", "thread"] | None = None,
        limit: int = 200,
        owner_id: str | None = None,
    ) -> list[MetricRecord]:
        bounded_limit = max(1, min(limit, 1000))

        def _op(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            self._fetch_session_row(conn, session_id, owner_id=owner_id)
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
        owner_id: str = LEGACY_UNOWNED_OWNER_ID,
        enforce_session_owner: str | None = None,
        max_payload_bytes: int | None = None,
        max_snapshots_per_user: int | None = None,
    ) -> SnapshotResponse:
        snapshot_id = uuid.uuid4().hex
        created_at = datetime.now(timezone.utc)
        created_iso = created_at.isoformat()
        meta_json = json.dumps(metadata, default=str)
        payload_json = json.dumps(payload, default=str)
        payload_bytes = len(payload_json.encode("utf-8"))
        if max_payload_bytes is not None and payload_bytes > max_payload_bytes:
            raise PayloadTooLargeError(
                f"Snapshot payload size ({payload_bytes} bytes) exceeds limit ({max_payload_bytes} bytes).",
                details={"payload_bytes": payload_bytes, "max_snapshot_payload_bytes": max_payload_bytes},
            )

        def _op(conn: sqlite3.Connection) -> None:
            if session_id is not None:
                self._fetch_session_row(conn, session_id, owner_id=enforce_session_owner)
            if (
                max_snapshots_per_user is not None
                and snapshot_type == "manual"
                and owner_id != LEGACY_UNOWNED_OWNER_ID
            ):
                row_s = conn.execute(
                    "SELECT COUNT(*) FROM snapshots WHERE owner_id = ? AND snapshot_type = 'manual'",
                    (owner_id,),
                ).fetchone()
                snap_cnt = int(row_s[0]) if row_s else 0
                if snap_cnt >= max_snapshots_per_user:
                    raise QuotaExceededError(
                        f"Per-user snapshot quota ({max_snapshots_per_user}) reached.",
                        details={"count": snap_cnt, "max_snapshots_per_user": max_snapshots_per_user},
                    )
            conn.execute(
                """
                INSERT INTO snapshots
                    (id, owner_id, session_id, label, snapshot_type, created_at, pid, metadata_json, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot_id,
                    owner_id,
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
            owner_id=owner_id,
            session_id=session_id,
            label=label,
            snapshot_type=snapshot_type,
            created_at=created_at,
            pid=pid,
            metadata=metadata,
            payload=payload,
        )

    def get_snapshot(self, snapshot_id: str, *, owner_id: str | None = None) -> SnapshotResponse:
        def _op(conn: sqlite3.Connection) -> sqlite3.Row:
            if owner_id is not None:
                row = conn.execute(
                    "SELECT * FROM snapshots WHERE id = ? AND owner_id = ?",
                    (snapshot_id, owner_id),
                ).fetchone()
            else:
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
        snapshot_type: str | None = None,
        limit: int = 50,
        owner_id: str | None = None,
    ) -> list[SnapshotResponse]:
        bounded_limit = max(1, min(limit, 200))

        def _op(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            clauses: list[str] = []
            params: list[Any] = []
            if owner_id is not None:
                clauses.append("owner_id = ?")
                params.append(owner_id)
            if session_id is not None:
                clauses.append("session_id = ?")
                params.append(session_id)
            if snapshot_type is not None:
                clauses.append("snapshot_type = ?")
                params.append(snapshot_type)
            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            params.append(bounded_limit)
            return conn.execute(
                f"""
                SELECT * FROM snapshots
                {where_sql}
                ORDER BY created_at DESC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()

        rows = self._db.run_in_tx(_op)
        return [self._row_to_snapshot(r) for r in rows]

    def prune_diagnostic_snapshots(self, *, max_keep: int = 200) -> int:
        """Delete oldest diagnostic_hang snapshots beyond max_keep to keep storage bounded."""
        keep = max(1, max_keep)

        def _op(conn: sqlite3.Connection) -> int:
            cursor = conn.execute(
                """
                DELETE FROM snapshots
                WHERE snapshot_type = 'diagnostic_hang'
                  AND id NOT IN (
                    SELECT id FROM snapshots
                    WHERE snapshot_type = 'diagnostic_hang'
                    ORDER BY created_at DESC
                    LIMIT ?
                  )
                """,
                (keep,),
            )
            return int(cursor.rowcount)

        return self._db.run_in_tx(_op)

    @staticmethod
    def _fetch_session_row(
        conn: sqlite3.Connection,
        session_id: str,
        *,
        owner_id: str | None = None,
    ) -> sqlite3.Row:
        if owner_id is not None:
            row = conn.execute(
                """
                SELECT s.*,
                    (SELECT COUNT(*) FROM telemetry_metrics m WHERE m.session_id = s.id) AS metrics_count,
                    (SELECT COUNT(*) FROM snapshots sn WHERE sn.session_id = s.id) AS snapshots_count
                FROM profiling_sessions s
                WHERE s.id = ? AND s.owner_id = ?
                """,
                (session_id, owner_id),
            ).fetchone()
        else:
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
        keys = row.keys()
        return SessionResponse(
            id=row["id"],
            owner_id=str(row["owner_id"]) if "owner_id" in keys else LEGACY_UNOWNED_OWNER_ID,
            name=row["name"],
            target_pid=int(row["target_pid"]),
            status=row["status"],
            sample_interval_ms=int(row["sample_interval_ms"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            stopped_at=cls._parse_dt(row["stopped_at"]),
            notes=row["notes"],
            metrics_count=int(row["metrics_count"]) if "metrics_count" in keys else 0,
            snapshots_count=int(row["snapshots_count"]) if "snapshots_count" in keys else 0,
        )

    @staticmethod
    def _row_to_snapshot(row: sqlite3.Row) -> SnapshotResponse:
        keys = row.keys()
        return SnapshotResponse(
            id=row["id"],
            owner_id=str(row["owner_id"]) if "owner_id" in keys else LEGACY_UNOWNED_OWNER_ID,
            session_id=row["session_id"],
            label=row["label"],
            snapshot_type=row["snapshot_type"],
            created_at=datetime.fromisoformat(row["created_at"]),
            pid=int(row["pid"]),
            metadata=json.loads(row["metadata_json"]),
            payload=json.loads(row["payload_json"]),
        )

    def save_comparison(
        self,
        result: ComparisonResultResponse,
        *,
        owner_id: str = LEGACY_UNOWNED_OWNER_ID,
        enforce_session_owner: str | None = None,
    ) -> ComparisonResultResponse:
        """Persist a computed session comparison result in SQLite."""
        result.owner_id = owner_id
        created_iso = result.created_at.isoformat()
        result_json = result.model_dump_json()

        def _op(conn: sqlite3.Connection) -> None:
            self._fetch_session_row(conn, result.baseline_session_id, owner_id=enforce_session_owner)
            self._fetch_session_row(conn, result.comparison_session_id, owner_id=enforce_session_owner)
            conn.execute(
                """
                INSERT INTO session_comparisons (
                    id, owner_id, name, baseline_session_id, comparison_session_id, created_at,
                    compatibility_status, overall_status, regression_count, improvement_count,
                    result_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.id,
                    owner_id,
                    result.name,
                    result.baseline_session_id,
                    result.comparison_session_id,
                    created_iso,
                    result.compatibility_status,
                    result.overall_status,
                    result.regression_count,
                    result.improvement_count,
                    result_json,
                ),
            )

        self._db.run_in_tx(_op)
        return result

    def get_comparison(
        self,
        comparison_id: str,
        *,
        owner_id: str | None = None,
    ) -> ComparisonResultResponse:
        """Retrieve a full persisted comparison result by ID."""

        def _op(conn: sqlite3.Connection) -> sqlite3.Row:
            if owner_id is not None:
                row = conn.execute(
                    "SELECT * FROM session_comparisons WHERE id = ? AND owner_id = ?",
                    (comparison_id, owner_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM session_comparisons WHERE id = ?",
                    (comparison_id,),
                ).fetchone()
            if row is None:
                raise ResourceNotFoundError(
                    f"Comparison '{comparison_id}' was not found.",
                    details={"comparison_id": comparison_id},
                )
            return row

        row = self._db.run_in_tx(_op)
        parsed = ComparisonResultResponse.model_validate_json(row["result_json"])
        if "owner_id" in row.keys():
            parsed.owner_id = str(row["owner_id"])
        return parsed

    def list_comparisons(
        self,
        *,
        limit: int = 50,
        owner_id: str | None = None,
    ) -> list[ComparisonSummaryResponse]:
        """List stored comparison metadata summaries newest-first."""
        bounded_limit = max(1, min(limit, 200))

        def _op(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            if owner_id is not None:
                return conn.execute(
                    """
                    SELECT id, owner_id, name, baseline_session_id, comparison_session_id, created_at,
                           compatibility_status, overall_status, regression_count, improvement_count
                    FROM session_comparisons
                    WHERE owner_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (owner_id, bounded_limit),
                ).fetchall()
            return conn.execute(
                """
                SELECT id, owner_id, name, baseline_session_id, comparison_session_id, created_at,
                       compatibility_status, overall_status, regression_count, improvement_count
                FROM session_comparisons
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()

        rows = self._db.run_in_tx(_op)
        return [
            ComparisonSummaryResponse(
                id=r["id"],
                owner_id=str(r["owner_id"]) if "owner_id" in r.keys() else LEGACY_UNOWNED_OWNER_ID,
                name=r["name"],
                baseline_session_id=r["baseline_session_id"],
                comparison_session_id=r["comparison_session_id"],
                created_at=datetime.fromisoformat(r["created_at"]),
                compatibility_status=r["compatibility_status"],
                overall_status=r["overall_status"],
                regression_count=int(r["regression_count"]),
                improvement_count=int(r["improvement_count"]),
            )
            for r in rows
        ]

    # -----------------------------------------------------------------------
    # Hung Process Incidents
    # -----------------------------------------------------------------------

    def create_incident(
        self,
        *,
        target_id: str,
        target_name: str,
        pid: int | None,
        health_url: str | None,
        status: IncidentStatus,
        severity: Literal["critical", "warning", "info"],
        failure_kind: IncidentFailureKind,
        detection_reason: str,
        snapshot_id: str | None = None,
        capabilities: dict[str, Any] | None = None,
        details: dict[str, Any] | None = None,
        owner_id: str = LEGACY_UNOWNED_OWNER_ID,
    ) -> IncidentResponse:
        incident_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        caps_obj = capabilities or {}
        details_obj = details or {}

        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO incidents (
                    id, owner_id, target_id, target_name, pid, health_url, status, severity,
                    failure_kind, detection_reason, detected_at, last_seen_at, recovered_at,
                    occurrence_count, snapshot_id, capabilities_json, details_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 1, ?, ?, ?)
                """,
                (
                    incident_id,
                    owner_id,
                    target_id,
                    target_name,
                    pid,
                    health_url,
                    status,
                    severity,
                    failure_kind,
                    detection_reason,
                    now_iso,
                    now_iso,
                    snapshot_id,
                    json.dumps(caps_obj, default=str),
                    json.dumps(details_obj, default=str),
                ),
            )

        self._db.run_in_tx(_op)
        return IncidentResponse(
            id=incident_id,
            owner_id=owner_id,
            target_id=target_id,
            target_name=target_name,
            pid=pid,
            health_url=health_url,
            status=status,
            severity=severity,
            failure_kind=failure_kind,
            detection_reason=detection_reason,
            detected_at=now,
            last_seen_at=now,
            recovered_at=None,
            occurrence_count=1,
            snapshot_id=snapshot_id,
            capabilities=caps_obj,
            details=details_obj,
        )

    def record_incident_occurrence(
        self,
        incident_id: str,
        *,
        detection_reason: str | None = None,
        status: IncidentStatus | None = None,
        snapshot_id: str | None = None,
    ) -> IncidentResponse:
        now_iso = datetime.now(timezone.utc).isoformat()

        def _op(conn: sqlite3.Connection) -> sqlite3.Row:
            row = conn.execute(
                "SELECT * FROM incidents WHERE id = ?",
                (incident_id,),
            ).fetchone()
            if row is None:
                raise ResourceNotFoundError(
                    f"Incident '{incident_id}' was not found.",
                    details={"incident_id": incident_id},
                )
            next_reason = detection_reason or row["detection_reason"]
            next_status = status or row["status"]
            next_snap = snapshot_id or row["snapshot_id"]
            conn.execute(
                """
                UPDATE incidents
                SET occurrence_count = occurrence_count + 1,
                    last_seen_at = ?,
                    detection_reason = ?,
                    status = ?,
                    snapshot_id = ?
                WHERE id = ?
                """,
                (now_iso, next_reason, next_status, next_snap, incident_id),
            )
            return conn.execute(
                "SELECT * FROM incidents WHERE id = ?",
                (incident_id,),
            ).fetchone()

        updated = self._db.run_in_tx(_op)
        return self._row_to_incident(updated)

    def update_incident_status(
        self,
        incident_id: str,
        *,
        status: IncidentStatus,
        note: str | None = None,
        owner_id: str | None = None,
    ) -> IncidentResponse:
        now_iso = datetime.now(timezone.utc).isoformat()

        def _op(conn: sqlite3.Connection) -> sqlite3.Row:
            if owner_id is not None:
                row = conn.execute(
                    "SELECT * FROM incidents WHERE id = ? AND owner_id = ?",
                    (incident_id, owner_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM incidents WHERE id = ?",
                    (incident_id,),
                ).fetchone()
            if row is None:
                raise ResourceNotFoundError(
                    f"Incident '{incident_id}' was not found.",
                    details={"incident_id": incident_id},
                )
            recovered_iso = row["recovered_at"]
            if status == "recovered" and recovered_iso is None:
                recovered_iso = now_iso
            elif status != "recovered":
                recovered_iso = None

            details = json.loads(row["details_json"])
            if note:
                notes_list = details.get("notes", [])
                notes_list.append({"timestamp": now_iso, "note": note})
                details["notes"] = notes_list[-20:]

            conn.execute(
                """
                UPDATE incidents
                SET status = ?, recovered_at = ?, last_seen_at = ?, details_json = ?
                WHERE id = ?
                """,
                (status, recovered_iso, now_iso, json.dumps(details, default=str), incident_id),
            )
            return conn.execute(
                "SELECT * FROM incidents WHERE id = ?",
                (incident_id,),
            ).fetchone()

        updated = self._db.run_in_tx(_op)
        return self._row_to_incident(updated)

    def get_incident(self, incident_id: str, *, owner_id: str | None = None) -> IncidentResponse:
        def _op(conn: sqlite3.Connection) -> sqlite3.Row:
            if owner_id is not None:
                row = conn.execute(
                    "SELECT * FROM incidents WHERE id = ? AND owner_id = ?",
                    (incident_id, owner_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM incidents WHERE id = ?",
                    (incident_id,),
                ).fetchone()
            if row is None:
                raise ResourceNotFoundError(
                    f"Incident '{incident_id}' was not found.",
                    details={"incident_id": incident_id},
                )
            return row

        return self._row_to_incident(self._db.run_in_tx(_op))

    def list_incidents(
        self,
        *,
        status: IncidentStatus | None = None,
        pid: int | None = None,
        search: str | None = None,
        limit: int = 50,
        owner_id: str | None = None,
    ) -> list[IncidentResponse]:
        bounded_limit = max(1, min(limit, 200))

        def _op(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            clauses: list[str] = []
            params: list[Any] = []
            if owner_id is not None:
                clauses.append("owner_id = ?")
                params.append(owner_id)
            if status is not None:
                clauses.append("status = ?")
                params.append(status)
            if pid is not None:
                clauses.append("pid = ?")
                params.append(pid)
            if search:
                like = f"%{search.strip()}%"
                clauses.append(
                    "(target_name LIKE ? OR detection_reason LIKE ? OR failure_kind LIKE ? OR CAST(pid AS TEXT) LIKE ?)"
                )
                params.extend([like, like, like, like])
            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            params.append(bounded_limit)
            return conn.execute(
                f"""
                SELECT * FROM incidents
                {where_sql}
                ORDER BY detected_at DESC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()

        rows = self._db.run_in_tx(_op)
        return [self._row_to_incident(r) for r in rows]

    def prune_incidents(self, *, max_keep: int = 500) -> int:
        keep = max(1, max_keep)

        def _op(conn: sqlite3.Connection) -> int:
            cursor = conn.execute(
                """
                DELETE FROM incidents
                WHERE status = 'recovered'
                  AND id NOT IN (
                    SELECT id FROM incidents
                    ORDER BY detected_at DESC
                    LIMIT ?
                  )
                """,
                (keep,),
            )
            return int(cursor.rowcount)

        return self._db.run_in_tx(_op)

    @classmethod
    def _row_to_incident(cls, row: sqlite3.Row) -> IncidentResponse:
        keys = row.keys()
        return IncidentResponse(
            id=row["id"],
            owner_id=str(row["owner_id"]) if "owner_id" in keys else LEGACY_UNOWNED_OWNER_ID,
            target_id=row["target_id"],
            target_name=row["target_name"],
            pid=int(row["pid"]) if row["pid"] is not None else None,
            health_url=row["health_url"],
            status=row["status"],
            severity=row["severity"],
            failure_kind=row["failure_kind"],
            detection_reason=row["detection_reason"],
            detected_at=datetime.fromisoformat(row["detected_at"]),
            last_seen_at=datetime.fromisoformat(row["last_seen_at"]),
            recovered_at=cls._parse_dt(row["recovered_at"]),
            occurrence_count=int(row["occurrence_count"]),
            snapshot_id=row["snapshot_id"],
            capabilities=json.loads(row["capabilities_json"]),
            details=json.loads(row["details_json"]),
        )

    # -----------------------------------------------------------------------
    # Persistent Watchdog Targets
    # -----------------------------------------------------------------------

    def save_watch_target(self, target: WatchTargetResponse) -> None:
        """Insert or update a persisted watchdog target in SQLite."""
        now_iso = datetime.now(timezone.utc).isoformat()
        last_checked_iso = target.last_checked_at.isoformat() if target.last_checked_at else None

        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO watch_targets (
                    id, owner_id, name, pid, health_url, check_interval_ms, timeout_ms, cooldown_sec,
                    failure_threshold, check_event_loop, enabled, consecutive_failures,
                    last_checked_at, last_status, last_latency_ms, last_error,
                    active_incident_id, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    owner_id = excluded.owner_id,
                    name = excluded.name,
                    pid = excluded.pid,
                    health_url = excluded.health_url,
                    check_interval_ms = excluded.check_interval_ms,
                    timeout_ms = excluded.timeout_ms,
                    cooldown_sec = excluded.cooldown_sec,
                    failure_threshold = excluded.failure_threshold,
                    check_event_loop = excluded.check_event_loop,
                    enabled = excluded.enabled,
                    consecutive_failures = excluded.consecutive_failures,
                    last_checked_at = excluded.last_checked_at,
                    last_status = excluded.last_status,
                    last_latency_ms = excluded.last_latency_ms,
                    last_error = excluded.last_error,
                    active_incident_id = excluded.active_incident_id,
                    updated_at = excluded.updated_at
                """,
                (
                    target.id,
                    target.owner_id,
                    target.name,
                    target.pid,
                    target.health_url,
                    target.check_interval_ms,
                    target.timeout_ms,
                    target.cooldown_sec,
                    target.failure_threshold,
                    1 if target.check_event_loop else 0,
                    1 if target.enabled else 0,
                    target.consecutive_failures,
                    last_checked_iso,
                    target.last_status,
                    target.last_latency_ms,
                    target.last_error,
                    target.active_incident_id,
                    now_iso,
                    now_iso,
                ),
            )

        self._db.run_in_tx(_op)

    def list_watch_targets(
        self,
        *,
        limit: int = 200,
        owner_id: str | None = None,
    ) -> list[WatchTargetResponse]:
        """Return persisted watchdog targets ordered by registration time."""
        bounded_limit = max(1, min(limit, 500))

        def _op(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            if owner_id is not None:
                return conn.execute(
                    """
                    SELECT * FROM watch_targets
                    WHERE owner_id = ?
                    ORDER BY created_at ASC
                    LIMIT ?
                    """,
                    (owner_id, bounded_limit),
                ).fetchall()
            return conn.execute(
                """
                SELECT * FROM watch_targets
                ORDER BY created_at ASC
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()

        rows = self._db.run_in_tx(_op)
        return [self._row_to_watch_target(r) for r in rows]

    def delete_watch_target(self, target_id: str, *, owner_id: str | None = None) -> bool:
        """Delete a persisted watchdog target by ID."""

        def _op(conn: sqlite3.Connection) -> bool:
            if owner_id is not None:
                cursor = conn.execute(
                    "DELETE FROM watch_targets WHERE id = ? AND owner_id = ?",
                    (target_id, owner_id),
                )
            else:
                cursor = conn.execute("DELETE FROM watch_targets WHERE id = ?", (target_id,))
            return int(cursor.rowcount) > 0

        return self._db.run_in_tx(_op)

    @classmethod
    def _row_to_watch_target(cls, row: sqlite3.Row) -> WatchTargetResponse:
        keys = row.keys()
        return WatchTargetResponse(
            id=row["id"],
            owner_id=str(row["owner_id"]) if "owner_id" in keys else LEGACY_UNOWNED_OWNER_ID,
            name=row["name"],
            pid=int(row["pid"]) if row["pid"] is not None else None,
            health_url=row["health_url"],
            check_interval_ms=int(row["check_interval_ms"]),
            timeout_ms=int(row["timeout_ms"]),
            cooldown_sec=float(row["cooldown_sec"]),
            failure_threshold=int(row["failure_threshold"]),
            check_event_loop=bool(row["check_event_loop"]),
            enabled=bool(row["enabled"]),
            consecutive_failures=int(row["consecutive_failures"]),
            last_checked_at=cls._parse_dt(row["last_checked_at"]),
            last_status=row["last_status"],
            last_latency_ms=(
                float(row["last_latency_ms"]) if row["last_latency_ms"] is not None else None
            ),
            last_error=row["last_error"],
            active_incident_id=row["active_incident_id"],
        )

    def create_user(
        self,
        *,
        username: str,
        password_hash: str,
        role: UserRole = "operator",
        is_active: bool = True,
    ) -> UserResponse:
        """Create a normalized user account in SQLite."""
        user_id = uuid.uuid4().hex
        now_iso = datetime.now(timezone.utc).isoformat()
        normalized = username.strip().lower()

        def _op(conn: sqlite3.Connection) -> sqlite3.Row:
            try:
                conn.execute(
                    """
                    INSERT INTO users (id, username, password_hash, role, is_active, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        normalized,
                        password_hash,
                        role,
                        1 if is_active else 0,
                        now_iso,
                        now_iso,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ConflictError(
                    f"Username '{normalized}' already exists.",
                    details={"username": normalized},
                ) from exc
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            assert row is not None
            return row

        row = self._db.run_in_tx(_op)
        return self._row_to_user(row)

    def get_user_auth_record(self, username: str) -> tuple[UserResponse, str] | None:
        """Return `(UserResponse, password_hash)` for authentication lookup, or None."""
        normalized = username.strip().lower()

        def _op(conn: sqlite3.Connection) -> sqlite3.Row | None:
            return conn.execute(
                "SELECT * FROM users WHERE username = ?",
                (normalized,),
            ).fetchone()

        row = self._db.run_in_tx(_op)
        if row is None:
            return None
        return self._row_to_user(row), str(row["password_hash"])

    def get_user_by_id(self, user_id: str) -> UserResponse:
        """Return a user account by ID."""

        def _op(conn: sqlite3.Connection) -> sqlite3.Row | None:
            return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

        row = self._db.run_in_tx(_op)
        if row is None:
            raise ResourceNotFoundError(
                f"User '{user_id}' was not found.",
                details={"user_id": user_id},
            )
        return self._row_to_user(row)

    def list_users(self, *, limit: int = 100) -> list[UserResponse]:
        """List user accounts without exposing password hashes."""
        bounded_limit = max(1, min(limit, 500))

        def _op(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            return conn.execute(
                "SELECT * FROM users ORDER BY created_at ASC LIMIT ?",
                (bounded_limit,),
            ).fetchall()

        return [self._row_to_user(r) for r in self._db.run_in_tx(_op)]

    def count_users(self) -> int:
        """Count total provisioned user accounts."""

        def _op(conn: sqlite3.Connection) -> int:
            row = conn.execute("SELECT COUNT(*) FROM users").fetchone()
            return int(row[0]) if row else 0

        return self._db.run_in_tx(_op)

    def update_user(
        self,
        user_id: str,
        *,
        is_active: bool | None = None,
        role: UserRole | None = None,
    ) -> UserResponse:
        """Update active state or role for a provisioned user account."""
        now_iso = datetime.now(timezone.utc).isoformat()

        def _op(conn: sqlite3.Connection) -> sqlite3.Row | None:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                return None
            new_active = int(row["is_active"]) if is_active is None else (1 if is_active else 0)
            new_role = str(row["role"]) if role is None else role
            conn.execute(
                """
                UPDATE users
                SET is_active = ?, role = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_active, new_role, now_iso, user_id),
            )
            return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

        updated = self._db.run_in_tx(_op)
        if updated is None:
            raise ResourceNotFoundError(
                f"User '{user_id}' was not found.",
                details={"user_id": user_id},
            )
        return self._row_to_user(updated)

    def revoke_token(self, *, jti: str, user_id: str, expires_at: datetime) -> None:
        """Persist a revoked token identifier until after its expiration timestamp."""
        revoked_iso = datetime.now(timezone.utc).isoformat()
        exp_iso = expires_at.isoformat()

        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT OR IGNORE INTO revoked_tokens (jti, user_id, expires_at, revoked_at)
                VALUES (?, ?, ?, ?)
                """,
                (jti, user_id, exp_iso, revoked_iso),
            )

        self._db.run_in_tx(_op)

    def is_token_revoked(self, jti: str) -> bool:
        """Return True if a token identifier has been explicitly revoked."""

        def _op(conn: sqlite3.Connection) -> bool:
            row = conn.execute(
                "SELECT 1 FROM revoked_tokens WHERE jti = ? LIMIT 1",
                (jti,),
            ).fetchone()
            return row is not None

        return self._db.run_in_tx(_op)

    def prune_revoked_tokens(self, *, now: datetime | None = None) -> int:
        """Remove expired token revocation entries to keep SQLite bounded."""
        cutoff = (now or datetime.now(timezone.utc)).isoformat()

        def _op(conn: sqlite3.Connection) -> int:
            cursor = conn.execute("DELETE FROM revoked_tokens WHERE expires_at <= ?", (cutoff,))
            return int(cursor.rowcount)

        return self._db.run_in_tx(_op)

    @classmethod
    def _row_to_user(cls, row: sqlite3.Row) -> UserResponse:
        return UserResponse(
            id=str(row["id"]),
            username=str(row["username"]),
            role=row["role"],
            is_active=bool(row["is_active"]),
            created_at=cls._parse_dt(row["created_at"]) or datetime.now(timezone.utc),
            updated_at=cls._parse_dt(row["updated_at"]) or datetime.now(timezone.utc),
        )

    # -----------------------------------------------------------------------
    # API Keys & Legacy Historical Data Isolation
    # -----------------------------------------------------------------------

    def create_api_key(
        self,
        *,
        key_id: str,
        user_id: str,
        name: str,
        key_prefix: str,
        key_hash: str,
        role: UserRole,
        expires_at: datetime | None = None,
    ) -> ApiKeyResponse:
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        exp_iso = expires_at.isoformat() if expires_at is not None else None

        def _op(conn: sqlite3.Connection) -> sqlite3.Row:
            conn.execute(
                """
                INSERT INTO api_keys (
                    id, user_id, name, key_prefix, key_hash, role, expires_at, revoked_at, last_used_at, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)
                """,
                (key_id, user_id, name, key_prefix, key_hash, role, exp_iso, now_iso),
            )
            row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
            assert row is not None
            return row

        return self._row_to_api_key(self._db.run_in_tx(_op))

    def get_api_key_auth_record(
        self,
        key_id: str,
    ) -> tuple[ApiKeyResponse, str, UserResponse] | None:
        """Fetch `(ApiKeyResponse, key_hash, UserResponse)` for constant-time key verification."""

        def _op(conn: sqlite3.Connection) -> sqlite3.Row | None:
            return conn.execute(
                """
                SELECT k.*,
                       u.id AS u_id, u.username AS u_username, u.role AS u_role,
                       u.is_active AS u_is_active, u.created_at AS u_created_at,
                       u.updated_at AS u_updated_at
                FROM api_keys k
                JOIN users u ON u.id = k.user_id
                WHERE k.id = ?
                """,
                (key_id,),
            ).fetchone()

        row = self._db.run_in_tx(_op)
        if row is None:
            return None
        api_key = self._row_to_api_key(row)
        user = UserResponse(
            id=str(row["u_id"]),
            username=str(row["u_username"]),
            role=row["u_role"],
            is_active=bool(row["u_is_active"]),
            created_at=self._parse_dt(row["u_created_at"]) or datetime.now(timezone.utc),
            updated_at=self._parse_dt(row["u_updated_at"]) or datetime.now(timezone.utc),
        )
        return api_key, str(row["key_hash"]), user

    def list_api_keys(
        self,
        *,
        user_id: str | None = None,
        limit: int = 100,
    ) -> list[ApiKeyResponse]:
        bounded_limit = max(1, min(limit, 500))

        def _op(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            if user_id is not None:
                return conn.execute(
                    """
                    SELECT * FROM api_keys
                    WHERE user_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (user_id, bounded_limit),
                ).fetchall()
            return conn.execute(
                "SELECT * FROM api_keys ORDER BY created_at DESC LIMIT ?",
                (bounded_limit,),
            ).fetchall()

        return [self._row_to_api_key(r) for r in self._db.run_in_tx(_op)]

    def revoke_api_key(self, key_id: str, *, owner_id: str | None = None) -> ApiKeyResponse:
        now_iso = datetime.now(timezone.utc).isoformat()

        def _op(conn: sqlite3.Connection) -> sqlite3.Row:
            if owner_id is not None:
                row = conn.execute(
                    "SELECT * FROM api_keys WHERE id = ? AND user_id = ?",
                    (key_id, owner_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM api_keys WHERE id = ?",
                    (key_id,),
                ).fetchone()
            if row is None:
                raise ResourceNotFoundError(
                    f"API key '{key_id}' was not found.",
                    details={"key_id": key_id},
                )
            effective_revoked = row["revoked_at"] or now_iso
            conn.execute(
                "UPDATE api_keys SET revoked_at = ? WHERE id = ?",
                (effective_revoked, key_id),
            )
            updated = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
            assert updated is not None
            return updated

        return self._row_to_api_key(self._db.run_in_tx(_op))

    def touch_api_key_last_used(self, key_id: str) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()

        def _op(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE api_keys SET last_used_at = ? WHERE id = ?",
                (now_iso, key_id),
            )

        self._db.run_in_tx(_op)

    def get_legacy_unowned_summary(self) -> LegacySummaryResponse:
        """Count historical records still marked `legacy_unowned` across all owned tables."""

        def _op(conn: sqlite3.Connection) -> LegacySummaryResponse:
            def _cnt(table: str) -> int:
                r = conn.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE owner_id = ?",
                    (LEGACY_UNOWNED_OWNER_ID,),
                ).fetchone()
                return int(r[0]) if r else 0

            return LegacySummaryResponse(
                sessions=_cnt("profiling_sessions"),
                snapshots=_cnt("snapshots"),
                comparisons=_cnt("session_comparisons"),
                incidents=_cnt("incidents"),
                watch_targets=_cnt("watch_targets"),
            )

        return self._db.run_in_tx(_op)

    def claim_legacy_unowned_records(self, target_user_id: str) -> LegacyClaimResponse:
        """Explicitly assign `legacy_unowned` historical records to a verified active user."""

        def _op(conn: sqlite3.Connection) -> LegacySummaryResponse:
            user_row = conn.execute(
                "SELECT id FROM users WHERE id = ?",
                (target_user_id,),
            ).fetchone()
            if user_row is None:
                raise ResourceNotFoundError(
                    f"Target user '{target_user_id}' was not found.",
                    details={"user_id": target_user_id},
                )

            def _claim(table: str) -> int:
                cur = conn.execute(
                    f"UPDATE {table} SET owner_id = ? WHERE owner_id = ?",
                    (target_user_id, LEGACY_UNOWNED_OWNER_ID),
                )
                return int(cur.rowcount)

            return LegacySummaryResponse(
                sessions=_claim("profiling_sessions"),
                snapshots=_claim("snapshots"),
                comparisons=_claim("session_comparisons"),
                incidents=_claim("incidents"),
                watch_targets=_claim("watch_targets"),
            )

        counts = self._db.run_in_tx(_op)
        return LegacyClaimResponse(target_user_id=target_user_id, claimed_counts=counts)

    @classmethod
    def _row_to_api_key(cls, row: sqlite3.Row) -> ApiKeyResponse:
        return ApiKeyResponse(
            id=str(row["id"]),
            user_id=str(row["user_id"]),
            name=str(row["name"]),
            key_prefix=str(row["key_prefix"]),
            role=row["role"],
            expires_at=cls._parse_dt(row["expires_at"]),
            revoked_at=cls._parse_dt(row["revoked_at"]),
            last_used_at=cls._parse_dt(row["last_used_at"]),
            created_at=cls._parse_dt(row["created_at"]) or datetime.now(timezone.utc),
        )

    # -----------------------------------------------------------------------
    # Single-Use WebSocket Authentication Tickets (Phase 10 Day 4)
    # -----------------------------------------------------------------------

    def create_ws_ticket(
        self,
        *,
        ticket_hash: str,
        user_id: str,
        role: UserRole,
        bound_session_jti: str | None,
        expires_at: datetime,
    ) -> None:
        """Persist a SHA-256 hashed short-lived single-use WebSocket ticket."""
        now_iso = datetime.now(timezone.utc).isoformat()
        exp_iso = expires_at.isoformat()

        def _op(conn: sqlite3.Connection) -> None:
            conn.execute("DELETE FROM ws_tickets WHERE expires_at <= ?", (now_iso,))
            conn.execute(
                """
                INSERT INTO ws_tickets (
                    ticket_hash, user_id, role, bound_session_jti, expires_at, used_at, created_at
                )
                VALUES (?, ?, ?, ?, ?, NULL, ?)
                """,
                (ticket_hash, user_id, role, bound_session_jti, exp_iso, now_iso),
            )

        self._db.run_in_tx(_op)

    def consume_ws_ticket(
        self,
        ticket_hash: str,
    ) -> tuple[UserResponse, UserRole, str | None] | None:
        """Atomically validate and burn a WebSocket ticket, returning `(user, ticket_role, bound_jti)`."""
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()

        def _op(conn: sqlite3.Connection) -> tuple[UserResponse, UserRole, str | None] | None:
            row = conn.execute(
                """
                SELECT t.user_id, t.role AS ticket_role, t.bound_session_jti, t.expires_at, t.used_at,
                       u.id AS u_id, u.username AS u_username, u.role AS u_role,
                       u.is_active AS u_is_active, u.created_at AS u_created_at,
                       u.updated_at AS u_updated_at
                FROM ws_tickets t
                JOIN users u ON u.id = t.user_id
                WHERE t.ticket_hash = ?
                """,
                (ticket_hash,),
            ).fetchone()
            if row is None or row["used_at"] is not None:
                return None

            exp_dt = self._parse_dt(row["expires_at"])
            if exp_dt is None or now >= exp_dt:
                return None

            bound_jti = str(row["bound_session_jti"]) if row["bound_session_jti"] else None
            if bound_jti is not None:
                revoked_row = conn.execute(
                    "SELECT 1 FROM revoked_tokens WHERE jti = ? LIMIT 1",
                    (bound_jti,),
                ).fetchone()
                if revoked_row is not None:
                    return None

            # Atomic single-use CAS guard: only one concurrent caller can consume the ticket.
            cur = conn.execute(
                """
                UPDATE ws_tickets
                SET used_at = ?
                WHERE ticket_hash = ? AND used_at IS NULL
                """,
                (now_iso, ticket_hash),
            )
            if int(cur.rowcount) != 1:
                return None

            user = UserResponse(
                id=str(row["u_id"]),
                username=str(row["u_username"]),
                role=row["u_role"],
                is_active=bool(row["u_is_active"]),
                created_at=self._parse_dt(row["u_created_at"]) or now,
                updated_at=self._parse_dt(row["u_updated_at"]) or now,
            )
            return user, row["ticket_role"], bound_jti

        return self._db.run_in_tx(_op)
