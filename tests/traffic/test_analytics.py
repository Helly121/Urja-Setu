from __future__ import annotations

from datetime import datetime, timezone

import numpy as np

from traffic.analytics import TrafficAnalytics
from traffic.schemas import (
    NormalizedPoint,
    TrafficCameraConfiguration,
    TrafficCountingLine,
    TrafficLane,
)


def _point(x: float, y: float) -> NormalizedPoint:
    return NormalizedPoint(x=x, y=y)


def _tracker_row(x: float, y: float = 40.0, track_id: int = 1) -> np.ndarray:
    return np.asarray([[x - 10, y - 10, x + 10, y + 10, track_id, 0.9, 2, 0]], dtype=np.float32)


def _line(line_id: str, x: float, *, start_y: float = 0, end_y: float = 1) -> TrafficCountingLine:
    return TrafficCountingLine(
        line_id=line_id,
        start=_point(x, start_y),
        end=_point(x, end_y),
        positive_direction="outbound",
    )


def _analytics(camera: TrafficCameraConfiguration) -> TrafficAnalytics:
    return TrafficAnalytics(
        session_id="a" * 32,
        source_type="uploaded_video",
        model_name="yolo11n",
        camera=camera,
    )


def test_flow_counts_a_track_once_across_multiple_counting_lines() -> None:
    camera = TrafficCameraConfiguration(
        name="operator camera",
        counting_lines=[_line("first", 0.3), _line("second", 0.7)],
    )
    analytics = _analytics(camera)
    frame = np.zeros((100, 100, 3), dtype=np.uint8)

    for frame_index, x in enumerate((20.0, 40.0, 60.0, 80.0)):
        metrics = analytics.process(
            frame=frame,
            detections=[object()],
            tracker_rows=_tracker_row(x),
            source_seconds=float(frame_index),
            timestamp=datetime.now(timezone.utc),
        )

    assert metrics.inbound_flow_per_minute == 20
    assert metrics.outbound_flow_per_minute == 0
    assert metrics.average_speed_kmh is None


def test_flow_is_unavailable_until_counting_geometry_is_configured() -> None:
    camera = TrafficCameraConfiguration(name="operator camera")
    analytics = _analytics(camera)
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    metrics = analytics.process(
        frame=frame,
        detections=[object()],
        tracker_rows=_tracker_row(50),
        source_seconds=1.0,
    )

    assert metrics.inbound_flow_per_minute is None
    assert metrics.outbound_flow_per_minute is None


def test_counting_line_does_not_count_crossing_its_infinite_extension() -> None:
    camera = TrafficCameraConfiguration(
        name="operator camera",
        counting_lines=[_line("finite", 0.5, start_y=0.2, end_y=0.8)],
    )
    analytics = _analytics(camera)
    frame = np.zeros((100, 100, 3), dtype=np.uint8)

    analytics.process(
        frame=frame,
        detections=[object()],
        tracker_rows=_tracker_row(20, y=90),
        source_seconds=0.0,
    )
    metrics = analytics.process(
        frame=frame,
        detections=[object()],
        tracker_rows=_tracker_row(80, y=90),
        source_seconds=1.0,
    )

    assert metrics.inbound_flow_per_minute == 0
    assert metrics.outbound_flow_per_minute == 0


def test_lane_occupancy_and_queue_require_operator_geometry() -> None:
    camera = TrafficCameraConfiguration(
        name="operator camera",
        lanes=[
            TrafficLane(
                lane_id="lane-a",
                label="Lane A",
                polygon=[_point(0, 0), _point(1, 0), _point(1, 1), _point(0, 1)],
            )
        ],
    )
    analytics = _analytics(camera)
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    analytics.process(frame=frame, detections=[object()], tracker_rows=_tracker_row(50), source_seconds=0)
    metrics = analytics.process(
        frame=frame,
        detections=[object()],
        tracker_rows=_tracker_row(50),
        source_seconds=1,
    )

    assert metrics.queue_length_vehicles == 1
    assert metrics.lane_occupancy_percent["lane-a"] > 0
    assert metrics.average_speed_kmh is None
