from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from queue import Empty, Full, Queue
import logging
import math
from pathlib import Path
import threading
import time
from typing import Any, Callable, Iterator

import cv2
import numpy as np

from traffic.analytics import TrafficAnalytics, build_recommendations
from traffic.cleanup import video_path
from traffic.config import TrafficSettings
from traffic.detection import ByteTrackSession, TrafficVehicleDetector, VEHICLE_CLASS_NAMES
from traffic.schemas import TrafficCameraConfiguration, TrafficMetricsResponse
from traffic.security import decrypt_rtsp_url
from traffic.store import TrafficSessionStore

LOGGER = logging.getLogger(__name__)


@dataclass
class _ProcessingJob:
    session_id: str
    source_type: str
    stop_event: threading.Event = field(default_factory=threading.Event)
    webcam_frames: Queue[np.ndarray | None] = field(default_factory=lambda: Queue(maxsize=2))
    frame_condition: threading.Condition = field(default_factory=threading.Condition)
    latest_frame: bytes | None = None
    frame_sequence: int = 0
    stop_reason: str = "operator"
    thread: threading.Thread | None = None


class TrafficProcessingError(RuntimeError):
    pass


class TrafficProcessingManager:
    def __init__(
        self,
        *,
        store: TrafficSessionStore,
        settings: TrafficSettings,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        self.store = store
        self.settings = settings
        self.detector = TrafficVehicleDetector(settings)
        self.on_event = on_event or (lambda session_id, event: None)
        self._lock = threading.Lock()
        self._jobs: dict[str, _ProcessingJob] = {}

    def model_status(self) -> dict[str, Any]:
        return {
            "file_present": self.settings.model_path.is_file(),
            "model_name": self.settings.model_path.stem,
            "model_filename": self.settings.model_path.name,
            "device": self.detector.device or "not_initialized",
            "class_mapping": VEHICLE_CLASS_NAMES,
            "auto_rickshaw_supported": False,
        }

    def start(
        self,
        session_id: str,
        *,
        confidence_threshold: float | None = None,
        image_size: int | None = None,
    ) -> None:
        row = self.store.get_session(session_id)
        if row is None:
            raise TrafficProcessingError("Traffic session not found")
        if row["status"] != "ready":
            raise TrafficProcessingError("Only validated or configured sources can be processed")
        if row["source_type"] == "rtsp":
            encrypted = row.get("source_config_encrypted")
            if not encrypted:
                raise TrafficProcessingError("Encrypted RTSP source configuration is missing")
            decrypt_rtsp_url(encrypted)
        with self._lock:
            active = self._jobs.get(session_id)
            if active is not None and active.thread is not None and active.thread.is_alive():
                raise TrafficProcessingError("Traffic session is already processing")
            self.detector.load()
            threshold = confidence_threshold or self.settings.confidence_threshold
            size = image_size or self.settings.image_size
            job = _ProcessingJob(session_id=session_id, source_type=row["source_type"])
            thread = threading.Thread(
                target=self._run,
                args=(job, row, threshold, size),
                name=f"traffic-{session_id[:8]}",
                daemon=True,
            )
            job.thread = thread
            self._jobs[session_id] = job
            self.store.set_processing_status(
                session_id,
                "queued",
                event_type="processing_queued",
                message="Video processing queued",
            )
            thread.start()

    def stop(self, session_id: str, *, reason: str = "operator") -> None:
        with self._lock:
            job = self._jobs.get(session_id)
            row = self.store.get_session(session_id)
            if (
                job is None
                or job.thread is None
                or not job.thread.is_alive()
                or row is None
                or row["processing_status"] not in {"queued", "processing", "stopping"}
            ):
                raise TrafficProcessingError("Traffic session is not processing")
            job.stop_reason = reason
            self.store.set_processing_status(
                session_id,
                "stopping",
                event_type="processing_stopping",
                message="Processing stop requested",
            )
            job.stop_event.set()
            try:
                job.webcam_frames.put_nowait(None)
            except Full:
                try:
                    job.webcam_frames.get_nowait()
                except Empty:
                    pass
                job.webcam_frames.put_nowait(None)

    def submit_webcam_frame(self, session_id: str, jpeg: bytes) -> None:
        if len(jpeg) > 2 * 1024 * 1024:
            raise ValueError("Webcam frame exceeds the 2 MiB limit")
        with self._lock:
            job = self._jobs.get(session_id)
        if job is None or job.source_type != "browser_camera" or job.stop_event.is_set():
            raise TrafficProcessingError("Browser webcam session is not accepting frames")
        encoded = np.frombuffer(jpeg, dtype=np.uint8)
        frame = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
        if frame is None or frame.size == 0:
            raise ValueError("Webcam frame is not a decodable JPEG")
        height, width = frame.shape[:2]
        if width * height > 8_294_400:
            raise ValueError("Webcam frame exceeds the 4K pixel limit")
        try:
            job.webcam_frames.put_nowait(frame)
        except Full:
            try:
                job.webcam_frames.get_nowait()
            except Empty:
                pass
            job.webcam_frames.put_nowait(frame)

    def wait_for_frame(
        self,
        session_id: str,
        *,
        after_sequence: int,
        timeout: float = 5.0,
    ) -> tuple[int, bytes] | None:
        with self._lock:
            job = self._jobs.get(session_id)
        if job is None:
            return None
        with job.frame_condition:
            job.frame_condition.wait_for(
                lambda: job.frame_sequence > after_sequence
                or job.thread is None
                or not job.thread.is_alive(),
                timeout=timeout,
            )
            if job.frame_sequence <= after_sequence or job.latest_frame is None:
                return None
            return job.frame_sequence, job.latest_frame

    def recover_interrupted_sessions(self) -> None:
        for row in self.store.cleanup_candidates():
            session = self.store.get_session(row["session_id"])
            if session is None or session["processing_status"] not in {
                "queued",
                "processing",
                "stopping",
            }:
                continue
            self.store.set_processing_status(
                session["session_id"],
                "failed",
                error="Processing was interrupted by an application restart",
                event_type="processing_interrupted",
                message="Processing was interrupted by an application restart",
            )

    def shutdown(self) -> None:
        with self._lock:
            jobs = list(self._jobs.values())
            for job in jobs:
                if job.thread is None or not job.thread.is_alive():
                    continue
                row = self.store.get_session(job.session_id)
                if row is None or row["processing_status"] not in {"queued", "processing", "stopping"}:
                    continue
                job.stop_reason = "application_shutdown"
                self.store.set_processing_status(
                    job.session_id,
                    "stopping",
                    event_type="processing_stopping",
                    message="Application shutdown requested",
                )
                job.stop_event.set()
                try:
                    job.webcam_frames.put_nowait(None)
                except Full:
                    try:
                        job.webcam_frames.get_nowait()
                    except Empty:
                        pass
                    job.webcam_frames.put_nowait(None)
        for job in jobs:
            if job.thread is not None and job.thread.is_alive():
                job.thread.join(timeout=5)

    def _run(
        self,
        job: _ProcessingJob,
        session: dict[str, Any],
        confidence_threshold: float,
        image_size: int,
    ) -> None:
        try:
            self.store.set_processing_status(
                job.session_id,
                "processing",
                event_type="processing_started",
                message="YOLO detection and ByteTrack tracking started",
            )
            camera = TrafficCameraConfiguration.model_validate(
                session["camera_configuration"] or {"name": session["original_filename"]}
            )
            tracker = ByteTrackSession(confidence_threshold)
            analytics = TrafficAnalytics(
                session_id=job.session_id,
                source_type=job.source_type,
                model_name=self.detector.model_name,
                camera=camera,
                stopped_speed_threshold_px_s=self.settings.stopped_speed_threshold_px_s,
            )
            recent_recommendations: dict[str, float] = {}
            next_metrics_at = 0.0
            frame_count = 0
            final_metrics: TrafficMetricsResponse | None = None
            for frame, source_seconds in self._source_frames(job, session):
                if job.stop_event.is_set():
                    break
                detections, detection_count = self.detector.predict(
                    frame,
                    confidence_floor=min(0.1, confidence_threshold * 0.8),
                    image_size=image_size,
                )
                tracked_rows = tracker.update(detections, frame)
                metrics = analytics.process(
                    frame=frame,
                    detections=detections,
                    tracker_rows=tracked_rows,
                    source_seconds=source_seconds,
                    timestamp=datetime.now(timezone.utc),
                )
                metrics = metrics.model_copy(update={"detections_this_frame": detection_count})
                final_metrics = metrics
                self._publish_annotated_frame(job, frame, metrics, camera)
                frame_count += 1

                if source_seconds >= next_metrics_at:
                    self._persist_metrics(
                        metrics,
                        camera,
                        recent_recommendations,
                        history=list(analytics.recent_metrics),
                    )
                    next_metrics_at = source_seconds + self.settings.metrics_interval_seconds

            if frame_count == 0 and not job.stop_event.is_set():
                raise TrafficProcessingError("Video source produced no frames")
            if final_metrics is not None:
                samples = self.store.list_metrics(job.session_id, limit=1)
                if not samples or samples[-1]["timestamp"] != final_metrics.timestamp.isoformat():
                    self._persist_metrics(
                        final_metrics,
                        camera,
                        recent_recommendations,
                        history=list(analytics.recent_metrics),
                    )

            with self._lock:
                if job.stop_event.is_set():
                    final_status = "stopped"
                    event_type = "processing_stopped"
                    message = {
                        "operator": "Processing stopped by the operator",
                        "application_shutdown": "Processing stopped during application shutdown",
                        "webcam_disconnected": "Processing stopped after the browser webcam disconnected",
                    }.get(job.stop_reason, "Processing stopped")
                elif job.source_type == "uploaded_video":
                    final_status = "completed"
                    event_type = "processing_completed"
                    message = "Uploaded video processing completed"
                else:
                    raise TrafficProcessingError("Live video source ended unexpectedly")
                self.store.set_processing_status(
                    job.session_id,
                    final_status,
                    event_type=event_type,
                    message=message,
                )
            self.on_event(
                job.session_id,
                {"type": "processing_status", "data": {"status": final_status, "message": message}},
            )
        except Exception as exc:
            LOGGER.error(
                "Public Traffic processing failed for session %s (%s)",
                job.session_id,
                type(exc).__name__,
            )
            safe_error = f"Processing failed ({type(exc).__name__})"
            self.store.set_processing_status(
                job.session_id,
                "failed",
                error=safe_error,
                event_type="processing_failed",
                message=safe_error,
            )
            self.on_event(
                job.session_id,
                {"type": "processing_status", "data": {"status": "failed", "message": safe_error}},
            )
        finally:
            with job.frame_condition:
                job.frame_condition.notify_all()

    def _source_frames(
        self,
        job: _ProcessingJob,
        session: dict[str, Any],
    ) -> Iterator[tuple[np.ndarray, float]]:
        if job.source_type == "browser_camera":
            start = time.monotonic()
            last_frame_received = start
            while not job.stop_event.is_set():
                try:
                    frame = job.webcam_frames.get(timeout=0.5)
                except Empty:
                    if time.monotonic() - last_frame_received >= self.settings.webcam_idle_timeout_seconds:
                        raise TrafficProcessingError("Browser webcam stopped sending frames")
                    continue
                if frame is None:
                    return
                last_frame_received = time.monotonic()
                yield frame, time.monotonic() - start
            return

        if job.source_type == "uploaded_video":
            source: str | Path = video_path(self.settings.storage_dir, job.session_id)
        else:
            encrypted = session.get("source_config_encrypted")
            if not encrypted:
                raise TrafficProcessingError("Encrypted RTSP source configuration is missing")
            source = decrypt_rtsp_url(encrypted)

        if job.source_type == "rtsp":
            capture = cv2.VideoCapture(
                str(source),
                cv2.CAP_FFMPEG,
                [
                    cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
                    5000,
                    cv2.CAP_PROP_READ_TIMEOUT_MSEC,
                    2000,
                ],
            )
        else:
            capture = cv2.VideoCapture(str(source))
        if not capture.isOpened():
            capture.release()
            raise TrafficProcessingError("Video source could not be opened")

        fps = float(capture.get(cv2.CAP_PROP_FPS))
        if not math.isfinite(fps) or fps <= 0 or fps > 240:
            stored_metadata = session.get("video_metadata") or {}
            fps = float(stored_metadata.get("frame_rate", 0))
        if not math.isfinite(fps) or fps <= 0:
            capture.release()
            raise TrafficProcessingError("Video source reported an invalid frame rate")

        started = time.monotonic()
        frame_index = 0
        try:
            while not job.stop_event.is_set():
                decoded, frame = capture.read()
                if not decoded:
                    break
                frame_index += 1
                if job.source_type == "uploaded_video":
                    pos_ms = float(capture.get(cv2.CAP_PROP_POS_MSEC))
                    source_seconds = pos_ms / 1000 if math.isfinite(pos_ms) and pos_ms > 0 else frame_index / fps
                else:
                    source_seconds = time.monotonic() - started
                yield frame, source_seconds
        finally:
            capture.release()

    def _persist_metrics(
        self,
        metrics: TrafficMetricsResponse,
        camera: TrafficCameraConfiguration,
        recent_recommendations: dict[str, float],
        *,
        history: list[TrafficMetricsResponse] | None = None,
    ) -> None:
        payload = metrics.model_dump(mode="json")
        self.store.add_metric(metrics.session_id, metrics.timestamp, payload)
        self.on_event(metrics.session_id, {"type": "traffic_metrics", "data": payload})
        cooldown = self.settings.recommendation_cooldown_seconds
        for recommendation in build_recommendations(metrics, camera, history=history):
            prior_time = recent_recommendations.get(recommendation.rule_key)
            if prior_time is not None and metrics.timestamp.timestamp() - prior_time < cooldown:
                continue
            if self.store.recommendation_on_cooldown(
                metrics.session_id,
                recommendation.rule_key,
                now=metrics.timestamp,
                cooldown_seconds=cooldown,
            ):
                continue
            record = recommendation.model_dump(mode="json")
            self.store.add_recommendation(record)
            recent_recommendations[recommendation.rule_key] = metrics.timestamp.timestamp()
            self.on_event(
                metrics.session_id,
                {"type": "traffic_recommendation", "data": record},
            )

    @staticmethod
    def _publish_annotated_frame(
        job: _ProcessingJob,
        frame: np.ndarray,
        metrics: TrafficMetricsResponse,
        camera: TrafficCameraConfiguration | None = None,
    ) -> None:
        annotated = frame.copy()
        height, width = annotated.shape[:2]
        if camera is not None:
            for lane in camera.lanes:
                points = np.asarray(
                    [[int(pt.x * width), int(pt.y * height)] for pt in lane.polygon],
                    dtype=np.int32,
                )
                if len(points) >= 3:
                    cv2.polylines(annotated, [points], True, (255, 190, 60), 2, cv2.LINE_AA)
                    qlen = metrics.lane_queue_lengths.get(lane.lane_id, 0)
                    count = metrics.lane_counts.get(lane.lane_id, 0)
                    label_pt = (max(4, int(points[0][0])), max(20, int(points[0][1]) - 6))
                    cv2.putText(
                        annotated,
                        f"{lane.label}: {count} (Q:{qlen})",
                        label_pt,
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.52,
                        (255, 220, 120),
                        2,
                        cv2.LINE_AA,
                    )
            for line in camera.counting_lines:
                p1 = (int(line.start.x * width), int(line.start.y * height))
                p2 = (int(line.end.x * width), int(line.end.y * height))
                cv2.line(annotated, p1, p2, (0, 215, 255), 2, cv2.LINE_AA)
                mid = (int((p1[0] + p2[0]) / 2), max(20, int((p1[1] + p2[1]) / 2) - 6))
                line_counts = metrics.line_crossings_by_line.get(line.line_id, {})
                in_c = line_counts.get("inbound", 0)
                out_c = line_counts.get("outbound", 0)
                cv2.putText(
                    annotated,
                    f"{line.line_id} in:{in_c} out:{out_c}",
                    mid,
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    (0, 235, 255),
                    2,
                    cv2.LINE_AA,
                )
        for track in metrics.tracks:
            x1, y1, x2, y2 = (int(value) for value in track.bbox_xyxy)
            color = (40, 165, 255) if track.stopped else (50, 220, 80)
            cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
            label = f"{track.vehicle_class} #{track.track_id} {track.confidence:.2f}"
            if track.speed_kmh is not None:
                label += f" {track.speed_kmh:.0f}km/h"
            elif track.stopped:
                label += " STOP"
            cv2.putText(
                annotated,
                label,
                (max(0, x1), max(20, y1 - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                color,
                2,
                cv2.LINE_AA,
            )
        ok, encoded = cv2.imencode(".jpg", annotated)
        if not ok:
            raise TrafficProcessingError("Annotated frame could not be encoded")
        with job.frame_condition:
            job.latest_frame = encoded.tobytes()
            job.frame_sequence += 1
            job.frame_condition.notify_all()
