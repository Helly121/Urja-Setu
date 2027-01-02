from __future__ import annotations

from dataclasses import dataclass, field
import math
import os
from pathlib import Path
import tempfile
from urllib.parse import urlsplit


def _default_model_path() -> Path:
    if os.name == "nt":
        model_root = Path(os.environ.get("LOCALAPPDATA", Path.home()))
        return model_root / "UrjaSetu" / "models" / "yolo11n.pt"
    return Path.home() / ".cache" / "urjasetu" / "models" / "yolo11n.pt"


@dataclass(frozen=True)
class TrafficSettings:
    storage_dir: Path
    max_upload_bytes: int = 100 * 1024 * 1024
    max_duration_seconds: float = 600.0
    video_retention_hours: float = 24.0
    metadata_retention_days: int = 30
    cleanup_interval_seconds: float = 3600.0
    model_path: Path = field(default_factory=_default_model_path)
    confidence_threshold: float = 0.25
    image_size: int = 640
    metrics_interval_seconds: float = 1.0
    stopped_speed_threshold_px_s: float = 4.0
    webcam_idle_timeout_seconds: float = 30.0
    recommendation_cooldown_seconds: float = 300.0
    rtsp_allowed_hosts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.max_upload_bytes <= 0:
            raise ValueError("Traffic max upload size must be positive")
        if not math.isfinite(self.max_duration_seconds) or self.max_duration_seconds <= 0:
            raise ValueError("Traffic max duration must be finite and positive")
        if not math.isfinite(self.video_retention_hours) or self.video_retention_hours <= 0:
            raise ValueError("Traffic video retention must be finite and positive")
        if self.metadata_retention_days <= 0:
            raise ValueError("Traffic metadata retention must be positive")
        if not math.isfinite(self.cleanup_interval_seconds) or self.cleanup_interval_seconds <= 0:
            raise ValueError("Traffic cleanup interval must be finite and positive")
        if self.metadata_retention_days * 24 < self.video_retention_hours:
            raise ValueError("Traffic metadata retention cannot be shorter than video retention")
        if not 0 < self.confidence_threshold <= 1:
            raise ValueError("Traffic confidence threshold must be in (0, 1]")
        if self.image_size <= 0:
            raise ValueError("Traffic image size must be positive")
        if not math.isfinite(self.metrics_interval_seconds) or self.metrics_interval_seconds <= 0:
            raise ValueError("Traffic metrics interval must be finite and positive")
        if not math.isfinite(self.stopped_speed_threshold_px_s) or self.stopped_speed_threshold_px_s < 0:
            raise ValueError("Traffic stopped-vehicle threshold must be finite and non-negative")
        if not math.isfinite(self.webcam_idle_timeout_seconds) or self.webcam_idle_timeout_seconds <= 0:
            raise ValueError("Webcam idle timeout must be finite and positive")
        if (
            not math.isfinite(self.recommendation_cooldown_seconds)
            or self.recommendation_cooldown_seconds < 0
        ):
            raise ValueError("Recommendation cooldown must be finite and non-negative")

    @classmethod
    def from_env(cls) -> TrafficSettings:
        default_dir = Path(tempfile.gettempdir()) / "urjasetu-public-traffic"
        return cls(
            storage_dir=Path(os.environ.get("URJASETU_TRAFFIC_STORAGE_DIR", str(default_dir))),
            max_upload_bytes=int(os.environ.get("URJASETU_TRAFFIC_MAX_UPLOAD_BYTES", str(100 * 1024 * 1024))),
            max_duration_seconds=float(os.environ.get("URJASETU_TRAFFIC_MAX_DURATION_SECONDS", "600")),
            video_retention_hours=float(os.environ.get("URJASETU_TRAFFIC_VIDEO_RETENTION_HOURS", "24")),
            metadata_retention_days=int(os.environ.get("URJASETU_TRAFFIC_METADATA_RETENTION_DAYS", "30")),
            cleanup_interval_seconds=float(os.environ.get("URJASETU_TRAFFIC_CLEANUP_INTERVAL_SECONDS", "3600")),
            model_path=Path(os.environ.get("URJASETU_TRAFFIC_MODEL_PATH", str(_default_model_path()))),
            confidence_threshold=float(os.environ.get("URJASETU_TRAFFIC_CONFIDENCE", "0.25")),
            image_size=int(os.environ.get("URJASETU_TRAFFIC_IMAGE_SIZE", "640")),
            metrics_interval_seconds=float(os.environ.get("URJASETU_TRAFFIC_METRICS_INTERVAL_SECONDS", "1")),
            stopped_speed_threshold_px_s=float(
                os.environ.get("URJASETU_TRAFFIC_STOPPED_THRESHOLD_PX_S", "4")
            ),
            webcam_idle_timeout_seconds=float(
                os.environ.get("URJASETU_TRAFFIC_WEBCAM_IDLE_TIMEOUT_SECONDS", "30")
            ),
            recommendation_cooldown_seconds=float(
                os.environ.get("URJASETU_TRAFFIC_RECOMMENDATION_COOLDOWN_SECONDS", "300")
            ),
            rtsp_allowed_hosts=tuple(
                host.strip().lower().rstrip(".")
                for host in os.environ.get("URJASETU_TRAFFIC_RTSP_ALLOWED_HOSTS", "").split(",")
                if host.strip()
            ),
        )

    @property
    def database_path(self) -> Path:
        return self.storage_dir / "sessions.sqlite3"

    def ensure_storage_dir(self) -> None:
        self.storage_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name != "nt":
            self.storage_dir.chmod(0o700)

    def allows_rtsp_url(self, url: str) -> bool:
        hostname = urlsplit(url).hostname
        return bool(
            hostname
            and hostname.lower().rstrip(".") in self.rtsp_allowed_hosts
        )
