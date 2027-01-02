from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from traffic.config import TrafficSettings
from traffic.store import TrafficSessionStore


def video_path(storage_dir: Path, session_id: str) -> Path:
    return storage_dir / f"{session_id}.mp4"


def cleanup_expired_sessions(
    store: TrafficSessionStore,
    settings: TrafficSettings,
    *,
    now: datetime | None = None,
) -> None:
    settings.ensure_storage_dir()
    current_time = now or datetime.now(timezone.utc)
    store.delete_history_before(current_time - timedelta(days=settings.metadata_retention_days))
    for row in store.cleanup_candidates():
        session_id = row["session_id"]
        video_file = video_path(settings.storage_dir, session_id)
        if (
            row["source_type"] == "uploaded_video"
            and row["status"] != "expired"
            and row["processing_status"] not in {"queued", "processing", "stopping"}
            and datetime.fromisoformat(row["video_expires_at"]) <= current_time
        ):
            if video_file.exists():
                video_file.unlink()
            store.mark_expired(session_id)
        if (
            row["processing_status"] not in {"queued", "processing", "stopping"}
            and datetime.fromisoformat(row["metadata_expires_at"]) <= current_time
        ):
            if video_file.exists():
                video_file.unlink()
            store.delete_session(session_id)

    active_ids = store.active_video_ids(current_time)
    active_upload_ids = store.active_upload_ids()
    for path in settings.storage_dir.iterdir():
        if not path.is_file() or path.suffix.lower() not in {".mp4", ".part"}:
            continue
        if path.suffix.lower() == ".mp4" and path.stem in active_ids:
            continue
        if path.suffix.lower() == ".part" and path.stem in active_upload_ids:
            continue
        if path.suffix.lower() == ".part" and current_time.timestamp() - path.stat().st_mtime < 3600:
            continue
        path.unlink()
