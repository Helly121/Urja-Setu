from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3

from traffic.store import TrafficSessionStore


def test_existing_upload_database_migrates_additively(tmp_path: Path) -> None:
    database = tmp_path / "legacy.sqlite3"
    created = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            CREATE TABLE traffic_video_sessions (
                session_id TEXT PRIMARY KEY,
                owner_username TEXT NOT NULL,
                original_filename TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                video_expires_at TEXT NOT NULL,
                metadata_expires_at TEXT NOT NULL,
                file_size_bytes INTEGER NOT NULL DEFAULT 0,
                video_metadata_json TEXT,
                error_message TEXT
            )
            """
        )
        connection.execute(
            """
            INSERT INTO traffic_video_sessions (
                session_id, owner_username, original_filename, status,
                created_at, video_expires_at, metadata_expires_at
            ) VALUES (?, ?, ?, 'ready', ?, ?, ?)
            """,
            ("a" * 32, "civic_user", "legacy.mp4", created, created, created),
        )

    store = TrafficSessionStore(database)
    legacy = store.get_session("a" * 32)
    assert legacy is not None
    assert legacy["source_type"] == "uploaded_video"
    assert legacy["processing_status"] == "not_started"
    assert legacy["camera_configuration"] is None
    assert store.list_metrics("a" * 32) == []


def test_traffic_metrics_survive_store_reopen(tmp_path: Path) -> None:
    database = tmp_path / "traffic.sqlite3"
    store = TrafficSessionStore(database)
    created = datetime.now(timezone.utc)
    store.create_source_session(
        session_id="b" * 32,
        owner_username="civic_user",
        source_type="browser_camera",
        name="Local webcam",
        encrypted_source=None,
        created_at=created,
        video_expires_at=created,
        metadata_expires_at=created,
    )
    payload = {"session_id": "b" * 32, "visible_tracks": 2, "is_simulated": False}
    store.add_metric("b" * 32, created, payload)

    reopened = TrafficSessionStore(database)
    persisted = reopened.list_metrics("b" * 32)
    assert persisted == [json.loads(json.dumps(payload))]


def test_history_retention_prunes_only_old_samples(tmp_path: Path) -> None:
    store = TrafficSessionStore(tmp_path / "retention.sqlite3")
    now = datetime.now(timezone.utc)
    store.create_source_session(
        session_id="c" * 32,
        owner_username="civic_user",
        source_type="browser_camera",
        name="Local webcam",
        encrypted_source=None,
        created_at=now,
        video_expires_at=now,
        metadata_expires_at=now,
    )
    store.add_metric("c" * 32, now - timedelta(days=365), {"visible_tracks": 1})
    store.add_metric("c" * 32, now, {"visible_tracks": 2})

    store.delete_history_before(now - timedelta(days=30))

    assert [item["visible_tracks"] for item in store.list_metrics("c" * 32)] == [2]
