from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from collections.abc import Iterator
from typing import Any
import uuid


class TrafficSessionStore:
    """Private SQLite store for uploaded-video session metadata, separate from edge outputs."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS traffic_video_sessions (
                    session_id TEXT PRIMARY KEY,
                    owner_username TEXT NOT NULL,
                    original_filename TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('validating', 'ready', 'failed', 'expired')),
                    created_at TEXT NOT NULL,
                    video_expires_at TEXT NOT NULL,
                    metadata_expires_at TEXT NOT NULL,
                    file_size_bytes INTEGER NOT NULL DEFAULT 0,
                    video_metadata_json TEXT,
                    error_message TEXT,
                    source_type TEXT NOT NULL DEFAULT 'uploaded_video',
                    processing_status TEXT NOT NULL DEFAULT 'not_started',
                    source_config_encrypted TEXT,
                    camera_configuration_json TEXT,
                    processing_error TEXT,
                    updated_at TEXT
                )
                """
            )
            self._migrate_session_columns(connection)
            connection.execute(
                "CREATE INDEX IF NOT EXISTS ix_traffic_video_sessions_expiry "
                "ON traffic_video_sessions(video_expires_at, metadata_expires_at)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS traffic_metric_samples (
                    sample_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    metrics_json TEXT NOT NULL,
                    UNIQUE(session_id, timestamp)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS traffic_recommendations (
                    recommendation_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    rule_key TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    supporting_metric_json TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    suggested_action TEXT NOT NULL,
                    evidence_level TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    acknowledged_by TEXT,
                    decision_by TEXT,
                    decision_at TEXT,
                    decision_note TEXT
                )
                """
            )
            self._migrate_recommendation_columns(connection)
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS traffic_forecast_evaluations (
                    evaluation_id TEXT PRIMARY KEY,
                    owner_username TEXT NOT NULL,
                    camera_name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    model_version TEXT NOT NULL,
                    observation_count INTEGER NOT NULL,
                    span_seconds REAL NOT NULL,
                    mae REAL NOT NULL,
                    rmse REAL NOT NULL,
                    horizon_seconds REAL NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS ix_traffic_recommendations_session "
                "ON traffic_recommendations(session_id, timestamp)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS traffic_processing_events (
                    event_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    message TEXT NOT NULL
                )
                """
            )

    @staticmethod
    def _migrate_session_columns(connection: sqlite3.Connection) -> None:
        existing = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(traffic_video_sessions)")
        }
        migrations = {
            "source_type": "TEXT NOT NULL DEFAULT 'uploaded_video'",
            "processing_status": "TEXT NOT NULL DEFAULT 'not_started'",
            "source_config_encrypted": "TEXT",
            "camera_configuration_json": "TEXT",
            "processing_error": "TEXT",
            "updated_at": "TEXT",
        }
        for name, declaration in migrations.items():
            if name not in existing:
                connection.execute(
                    f"ALTER TABLE traffic_video_sessions ADD COLUMN {name} {declaration}"
                )

    @staticmethod
    def _migrate_recommendation_columns(connection: sqlite3.Connection) -> None:
        existing = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(traffic_recommendations)")
        }
        if not existing:
            return
        for name in ("decision_by", "decision_at", "decision_note"):
            if name not in existing:
                connection.execute(f"ALTER TABLE traffic_recommendations ADD COLUMN {name} TEXT")

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def create_session(
        self,
        *,
        session_id: str,
        owner_username: str,
        original_filename: str,
        created_at: datetime,
        video_expires_at: datetime,
        metadata_expires_at: datetime,
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO traffic_video_sessions (
                    session_id, owner_username, original_filename, status,
                    created_at, video_expires_at, metadata_expires_at,
                    source_type, processing_status, updated_at
                ) VALUES (?, ?, ?, 'validating', ?, ?, ?, 'uploaded_video', 'not_started', ?)
                """,
                (
                    session_id,
                    owner_username,
                    original_filename,
                    created_at.isoformat(),
                    video_expires_at.isoformat(),
                    metadata_expires_at.isoformat(),
                    created_at.isoformat(),
                ),
            )
        self.add_processing_event(session_id, "upload_started", "Video upload started")

    def create_source_session(
        self,
        *,
        session_id: str,
        owner_username: str,
        source_type: str,
        name: str,
        encrypted_source: str | None,
        created_at: datetime,
        video_expires_at: datetime,
        metadata_expires_at: datetime,
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO traffic_video_sessions (
                    session_id, owner_username, original_filename, status,
                    created_at, video_expires_at, metadata_expires_at, file_size_bytes,
                    source_type, processing_status, source_config_encrypted, updated_at
                ) VALUES (?, ?, ?, 'ready', ?, ?, ?, 0, ?, 'not_started', ?, ?)
                """,
                (
                    session_id,
                    owner_username,
                    name,
                    created_at.isoformat(),
                    video_expires_at.isoformat(),
                    metadata_expires_at.isoformat(),
                    source_type,
                    encrypted_source,
                    created_at.isoformat(),
                ),
            )
        self.add_processing_event(session_id, "source_created", f"{source_type} source configured")

    def mark_ready(
        self,
        session_id: str,
        *,
        file_size_bytes: int,
        video_metadata: dict[str, Any],
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                UPDATE traffic_video_sessions
                SET status = 'ready', file_size_bytes = ?, video_metadata_json = ?,
                    error_message = NULL, updated_at = ?
                WHERE session_id = ?
                """,
                (
                    file_size_bytes,
                    json.dumps(video_metadata, separators=(",", ":")),
                    datetime.now(timezone.utc).isoformat(),
                    session_id,
                ),
            )

    def mark_failed(self, session_id: str, message: str) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                UPDATE traffic_video_sessions
                SET status = 'failed', file_size_bytes = 0,
                    video_metadata_json = NULL, error_message = ?, updated_at = ?
                WHERE session_id = ?
                """,
                (message, datetime.now(timezone.utc).isoformat(), session_id),
            )
        self.add_processing_event(session_id, "upload_failed", message)

    def set_processing_status(
        self,
        session_id: str,
        processing_status: str,
        *,
        error: str | None = None,
        event_type: str | None = None,
        message: str | None = None,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            connection.execute(
                """
                UPDATE traffic_video_sessions
                SET processing_status = ?, processing_error = ?, updated_at = ?
                WHERE session_id = ?
                """,
                (processing_status, error, now, session_id),
            )
        if event_type and message:
            self.add_processing_event(session_id, event_type, message)

    def set_camera_configuration(self, session_id: str, configuration: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                UPDATE traffic_video_sessions
                SET camera_configuration_json = ?, updated_at = ?
                WHERE session_id = ?
                """,
                (
                    json.dumps(configuration, separators=(",", ":")),
                    datetime.now(timezone.utc).isoformat(),
                    session_id,
                ),
            )

    def add_metric(self, session_id: str, timestamp: datetime, metrics: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO traffic_metric_samples(session_id, timestamp, metrics_json)
                VALUES (?, ?, ?)
                """,
                (
                    session_id,
                    timestamp.isoformat(),
                    json.dumps(metrics, separators=(",", ":")),
                ),
            )

    def list_metrics(
        self,
        session_id: str,
        *,
        after: str | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        with self._connection() as connection:
            if after:
                rows = connection.execute(
                    """
                    SELECT metrics_json FROM traffic_metric_samples
                    WHERE session_id = ? AND timestamp > ? ORDER BY timestamp LIMIT ?
                    """,
                    (session_id, after, limit),
                ).fetchall()
            else:
                rows = connection.execute(
                    """
                    SELECT metrics_json FROM traffic_metric_samples
                    WHERE session_id = ? ORDER BY timestamp DESC LIMIT ?
                    """,
                    (session_id, limit),
                ).fetchall()
        results = [json.loads(row["metrics_json"]) for row in rows]
        if not after:
            results.reverse()
        return results

    def add_recommendation(self, recommendation: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO traffic_recommendations (
                    recommendation_id, session_id, rule_key, timestamp, reason,
                    supporting_metric_json, severity, suggested_action, evidence_level, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    recommendation["recommendation_id"],
                    recommendation["session_id"],
                    recommendation["rule_key"],
                    recommendation["timestamp"],
                    recommendation["reason"],
                    json.dumps(recommendation["supporting_metric"], separators=(",", ":")),
                    recommendation["severity"],
                    recommendation["suggested_action"],
                    recommendation["evidence_level"],
                    recommendation.get("status", "pending"),
                ),
            )

    def list_recommendations(self, session_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM traffic_recommendations
                WHERE session_id = ? ORDER BY timestamp DESC
                """,
                (session_id,),
            ).fetchall()
        recommendations = []
        for row in rows:
            item = dict(row)
            item["supporting_metric"] = json.loads(item.pop("supporting_metric_json"))
            recommendations.append(item)
        return recommendations

    def get_recommendation(self, recommendation_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM traffic_recommendations WHERE recommendation_id = ?",
                (recommendation_id,),
            ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["supporting_metric"] = json.loads(result.pop("supporting_metric_json"))
        return result

    def acknowledge_recommendation(
        self,
        recommendation_id: str,
        *,
        acknowledged_by: str,
    ) -> bool:
        with self._connection() as connection:
            result = connection.execute(
                """
                UPDATE traffic_recommendations
                SET status = 'acknowledged', acknowledged_by = ?, decision_at = ?
                WHERE recommendation_id = ? AND status IN ('open', 'pending')
                """,
                (acknowledged_by, datetime.now(timezone.utc).isoformat(), recommendation_id),
            )
        return result.rowcount == 1

    def decide_recommendation(
        self,
        recommendation_id: str,
        *,
        decision: str,
        actor: str,
        note: str | None,
    ) -> bool:
        allowed = {
            "approved": ("pending", "open"),
            "rejected": ("pending", "open"),
            "resolved": ("approved", "acknowledged"),
        }
        sources = allowed.get(decision)
        if sources is None:
            return False
        placeholders = ", ".join("?" for _ in sources)
        with self._connection() as connection:
            result = connection.execute(
                f"""
                UPDATE traffic_recommendations
                SET status = ?, decision_by = ?, decision_at = ?, decision_note = ?
                WHERE recommendation_id = ? AND status IN ({placeholders})
                """,
                (
                    decision,
                    actor,
                    datetime.now(timezone.utc).isoformat(),
                    note,
                    recommendation_id,
                    *sources,
                ),
            )
        return result.rowcount == 1

    def recommendation_on_cooldown(
        self,
        session_id: str,
        rule_key: str,
        *,
        now: datetime,
        cooldown_seconds: float,
    ) -> bool:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT status, timestamp FROM traffic_recommendations
                WHERE session_id = ? AND rule_key = ?
                ORDER BY timestamp DESC LIMIT 1
                """,
                (session_id, rule_key),
            ).fetchone()
        if row is None:
            return False
        if str(row["status"]) in {"pending", "open", "approved"}:
            return True
        try:
            previous = datetime.fromisoformat(str(row["timestamp"]))
        except ValueError:
            return False
        if previous.tzinfo is None:
            previous = previous.replace(tzinfo=timezone.utc)
        return (now - previous).total_seconds() < cooldown_seconds

    def list_history(
        self,
        *,
        owner_username: str | None,
        start: str | None = None,
        end: str | None = None,
        limit: int = 2000,
    ) -> list[dict[str, Any]]:
        query = [
            """
            SELECT s.session_id, s.owner_username, s.source_type, s.original_filename,
                   s.created_at, s.camera_configuration_json, s.processing_status,
                   m.timestamp AS sample_timestamp, m.metrics_json
            FROM traffic_video_sessions s
            LEFT JOIN traffic_metric_samples m ON m.session_id = s.session_id
            WHERE 1 = 1
            """
        ]
        parameters: list[Any] = []
        if owner_username is not None:
            query.append("AND s.owner_username = ?")
            parameters.append(owner_username)
        if start is not None:
            query.append("AND (m.timestamp IS NULL OR m.timestamp >= ?)")
            parameters.append(start)
        if end is not None:
            query.append("AND (m.timestamp IS NULL OR m.timestamp <= ?)")
            parameters.append(end)
        query.append("ORDER BY s.created_at DESC, m.timestamp ASC LIMIT ?")
        parameters.append(limit)
        with self._connection() as connection:
            rows = connection.execute(" ".join(query), parameters).fetchall()
        return [dict(row) for row in rows]

    def record_forecast_evaluation(
        self,
        *,
        owner_username: str,
        camera_name: str,
        model_version: str,
        observation_count: int,
        span_seconds: float,
        mae: float,
        rmse: float,
        horizon_seconds: float,
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO traffic_forecast_evaluations (
                    evaluation_id, owner_username, camera_name, created_at, model_version,
                    observation_count, span_seconds, mae, rmse, horizon_seconds
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    uuid.uuid4().hex,
                    owner_username,
                    camera_name,
                    datetime.now(timezone.utc).isoformat(),
                    model_version,
                    observation_count,
                    span_seconds,
                    mae,
                    rmse,
                    horizon_seconds,
                ),
            )

    def add_processing_event(self, session_id: str, event_type: str, message: str) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO traffic_processing_events(event_id, session_id, timestamp, event_type, message)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    uuid.uuid4().hex,
                    session_id,
                    datetime.now(timezone.utc).isoformat(),
                    event_type,
                    message,
                ),
            )

    def list_processing_events(self, session_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT timestamp, event_type, message FROM traffic_processing_events
                WHERE session_id = ? ORDER BY timestamp
                """,
                (session_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def mark_expired(self, session_id: str) -> None:
        with self._connection() as connection:
            connection.execute(
                "UPDATE traffic_video_sessions SET status = 'expired', updated_at = ? WHERE session_id = ?",
                (datetime.now(timezone.utc).isoformat(), session_id),
            )

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM traffic_video_sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        result = dict(row)
        raw_metadata = result.pop("video_metadata_json")
        result["video_metadata"] = json.loads(raw_metadata) if raw_metadata else None
        raw_configuration = result.pop("camera_configuration_json")
        result["camera_configuration"] = json.loads(raw_configuration) if raw_configuration else None
        return result

    def list_sessions(
        self,
        *,
        owner_username: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        with self._connection() as connection:
            if owner_username is None:
                rows = connection.execute(
                    """
                    SELECT session_id FROM traffic_video_sessions
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            else:
                rows = connection.execute(
                    """
                    SELECT session_id FROM traffic_video_sessions
                    WHERE owner_username = ? ORDER BY created_at DESC LIMIT ?
                    """,
                    (owner_username, limit),
                ).fetchall()
        sessions = [self.get_session(str(row["session_id"])) for row in rows]
        return [session for session in sessions if session is not None]

    def cleanup_candidates(self) -> list[dict[str, str]]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT session_id, status, source_type, processing_status,
                       video_expires_at, metadata_expires_at
                FROM traffic_video_sessions
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def active_video_ids(self, now: datetime) -> set[str]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT session_id FROM traffic_video_sessions
                WHERE source_type = 'uploaded_video'
                  AND status = 'ready'
                  AND (
                      video_expires_at > ?
                      OR processing_status IN ('queued', 'processing', 'stopping')
                  )
                """,
                (now.isoformat(),),
            ).fetchall()
        return {str(row["session_id"]) for row in rows}

    def active_upload_ids(self) -> set[str]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT session_id FROM traffic_video_sessions
                WHERE status = 'validating'
                """
            ).fetchall()
        return {str(row["session_id"]) for row in rows}

    def delete_session(self, session_id: str) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM traffic_metric_samples WHERE session_id = ?", (session_id,))
            connection.execute("DELETE FROM traffic_recommendations WHERE session_id = ?", (session_id,))
            connection.execute("DELETE FROM traffic_processing_events WHERE session_id = ?", (session_id,))
            connection.execute(
                "DELETE FROM traffic_video_sessions WHERE session_id = ?",
                (session_id,),
            )

    def delete_history_before(self, cutoff: datetime) -> None:
        cutoff_value = cutoff.isoformat()
        with self._connection() as connection:
            connection.execute(
                "DELETE FROM traffic_metric_samples WHERE timestamp < ?",
                (cutoff_value,),
            )
            connection.execute(
                "DELETE FROM traffic_recommendations WHERE timestamp < ?",
                (cutoff_value,),
            )
            connection.execute(
                "DELETE FROM traffic_processing_events WHERE timestamp < ?",
                (cutoff_value,),
            )

    def close(self) -> None:
        return
