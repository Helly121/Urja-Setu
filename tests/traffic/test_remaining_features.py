from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys

import numpy as np
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from sensors.config import load_platform_config
from traffic.analytics import TrafficAnalytics, build_recommendations
from traffic.config import TrafficSettings
from traffic.schemas import (
    NormalizedPoint,
    TrafficCameraConfiguration,
    TrafficCountingLine,
    TrafficLane,
)
from traffic.store import TrafficSessionStore


def _pt(x: float, y: float) -> NormalizedPoint:
    return NormalizedPoint(x=x, y=y)


def _row(x: float, y: float = 50.0, track_id: int = 1, class_id: int = 2) -> np.ndarray:
    return np.asarray([[x - 10, y - 10, x + 10, y + 10, track_id, 0.9, class_id, 0]], dtype=np.float32)


def _load_platform_app_mod():
    key = "urjasetu_platform_app"
    if key in sys.modules:
        return sys.modules[key]
    app_path = Path(__file__).resolve().parents[2] / "platform" / "app.py"
    spec = importlib.util.spec_from_file_location(key, app_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[key] = module
    spec.loader.exec_module(module)
    return module


def _create_app(tmp_path: Path):
    app_mod = _load_platform_app_mod()
    settings = TrafficSettings(
        storage_dir=tmp_path / "private-traffic",
        max_upload_bytes=10_000,
        max_duration_seconds=60,
        video_retention_hours=24,
        metadata_retention_days=30,
        model_path=tmp_path / "missing.pt",
    )
    app = app_mod.create_control_plane_app(
        config=load_platform_config(),
        db_path=tmp_path / "control-plane.sqlite3",
        traffic_settings=settings,
        enable_mqtt=False,
    )
    return app, settings


def _login(client: TestClient, username: str, password: str) -> str:
    res = client.post("/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200
    return str(res.json()["access_token"])


def test_geometry_schema_validation_rejects_invalid_shapes() -> None:
    with pytest.raises(ValidationError):
        NormalizedPoint(x=1.2, y=0.5)
    with pytest.raises(ValidationError):
        TrafficLane(lane_id="bad", label="Degenerate", polygon=[_pt(0.1, 0.1), _pt(0.2, 0.1), _pt(0.3, 0.1)])
    with pytest.raises(ValidationError):
        TrafficLane(
            lane_id="bowtie",
            label="Self intersecting",
            polygon=[_pt(0.1, 0.1), _pt(0.5, 0.5), _pt(0.5, 0.1), _pt(0.1, 0.5)],
        )
    with pytest.raises(ValidationError):
        TrafficCountingLine(line_id="zero", start=_pt(0.5, 0.5), end=_pt(0.5, 0.5), positive_direction="inbound")
    with pytest.raises(ValidationError):
        TrafficCameraConfiguration(
            name="dup lanes",
            lanes=[
                TrafficLane(lane_id="l1", label="A", polygon=[_pt(0, 0), _pt(0.4, 0), _pt(0.4, 0.4)]),
                TrafficLane(lane_id="l1", label="B", polygon=[_pt(0.5, 0.5), _pt(0.9, 0.5), _pt(0.9, 0.9)]),
            ],
        )
    with pytest.raises(ValidationError):
        TrafficCameraConfiguration(name="bad thresholds", low_max_vehicles=10, moderate_max_vehicles=8, high_max_vehicles=20)


def test_directional_counting_handles_both_directions_exact_line_and_expiry() -> None:
    camera = TrafficCameraConfiguration(
        name="junction",
        counting_lines=[
            TrafficCountingLine(line_id="north", start=_pt(0.5, 0.0), end=_pt(0.5, 1.0), positive_direction="inbound"),
            TrafficCountingLine(line_id="south", start=_pt(0.8, 0.0), end=_pt(0.8, 1.0), positive_direction="outbound"),
        ],
    )
    analytics = TrafficAnalytics(
        session_id="d" * 32,
        source_type="uploaded_video",
        model_name="yolo11n",
        camera=camera,
        track_ttl_seconds=1.0,
    )
    frame = np.zeros((100, 100, 3), dtype=np.uint8)

    # Track 1 crosses north line right->left (positive=False -> outbound) via exact x=50 point.
    for t, x in ((0.0, 60.0), (0.5, 50.0), (1.0, 40.0)):
        m = analytics.process(frame=frame, detections=[object()], tracker_rows=_row(x, track_id=1, class_id=2), source_seconds=t)
    # Track 2 crosses north line left->right (positive=True -> inbound).
    for t, x in ((1.0, 40.0), (1.5, 60.0)):
        m = analytics.process(frame=frame, detections=[object()], tracker_rows=_row(x, track_id=2, class_id=3), source_seconds=t)
    # Track 3 moves near line without crossing.
    for t, x in ((1.5, 20.0), (2.0, 45.0)):
        m = analytics.process(frame=frame, detections=[object()], tracker_rows=_row(x, track_id=3, class_id=5), source_seconds=t)

    assert m.line_crossings_by_line["north"]["inbound"] == 1
    assert m.line_crossings_by_line["north"]["outbound"] == 1
    assert m.line_crossings_by_line["south"]["inbound"] == 0
    assert m.line_crossing_counts == {"outbound": 1, "inbound": 1}
    assert m.line_crossings_by_class == {"car": 1, "motorcycle": 1}

    # Expire track 1 and bring it back crossing again; retired_crossed_lines prevents duplicate count.
    analytics.process(frame=frame, detections=[], tracker_rows=np.empty((0, 8), dtype=np.float32), source_seconds=4.0)
    for t, x in ((4.5, 60.0), (5.0, 40.0)):
        m = analytics.process(frame=frame, detections=[object()], tracker_rows=_row(x, track_id=1, class_id=2), source_seconds=t)
    assert m.line_crossings_by_line["north"]["outbound"] == 1


def test_queue_estimation_separates_moving_and_stopped_vehicles_per_lane() -> None:
    camera = TrafficCameraConfiguration(
        name="two lanes",
        lanes=[
            TrafficLane(lane_id="west", label="West", polygon=[_pt(0.0, 0.0), _pt(0.5, 0.0), _pt(0.5, 1.0), _pt(0.0, 1.0)]),
            TrafficLane(lane_id="east", label="East", polygon=[_pt(0.5, 0.0), _pt(1.0, 0.0), _pt(1.0, 1.0), _pt(0.5, 1.0)]),
        ],
    )
    analytics = TrafficAnalytics(
        session_id="e" * 32,
        source_type="uploaded_video",
        model_name="yolo11n",
        camera=camera,
    )
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    # Track 1 stopped in west; Track 2 moving fast in east; duplicate track_id 1 in same frame ignored.
    for t, east_x in ((0.0, 60.0), (1.0, 85.0), (2.0, 90.0)):
        rows = np.vstack([_row(25.0, track_id=1), _row(25.0, track_id=1), _row(east_x, track_id=2)])
        m = analytics.process(frame=frame, detections=[object(), object()], tracker_rows=rows, source_seconds=t)

    assert m.lane_counts == {"west": 1, "east": 1}
    assert m.lane_queue_lengths == {"west": 1, "east": 0}
    assert m.queue_length_vehicles == 1
    assert m.stopped_vehicles == 1
    assert m.lane_congestion["west"] in {"low", "moderate", "high", "severe"}
    assert m.congestion_provisional is False


def test_speed_calibration_and_outlier_rejection() -> None:
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    uncal = TrafficAnalytics(
        session_id="f" * 32,
        source_type="uploaded_video",
        model_name="yolo11n",
        camera=TrafficCameraConfiguration(name="uncalibrated"),
    )
    uncal.process(frame=frame, detections=[object()], tracker_rows=_row(10.0), source_seconds=0.0)
    m_uncal = uncal.process(frame=frame, detections=[object()], tracker_rows=_row(20.0), source_seconds=1.0)
    assert m_uncal.average_speed_kmh is None

    cal = TrafficAnalytics(
        session_id="f" * 32,
        source_type="uploaded_video",
        model_name="yolo11n",
        camera=TrafficCameraConfiguration(name="calibrated", meters_per_pixel=0.1),
    )
    # 10 px / s * 0.1 m/px * 3.6 = 3.6 km/h
    cal.process(frame=frame, detections=[object()], tracker_rows=_row(10.0), source_seconds=0.0)
    m_cal = cal.process(frame=frame, detections=[object()], tracker_rows=_row(20.0), source_seconds=1.0)
    assert m_cal.average_speed_kmh == pytest.approx(3.6, rel=0.01)

    # Impossible jump (500 px in 0.1s at 0.5 m/px = 9000 km/h) must be rejected.
    cal_spike = TrafficAnalytics(
        session_id="f" * 32,
        source_type="uploaded_video",
        model_name="yolo11n",
        camera=TrafficCameraConfiguration(name="spike", meters_per_pixel=0.5),
    )
    cal_spike.process(frame=frame, detections=[object()], tracker_rows=_row(10.0), source_seconds=0.0)
    m_spike = cal_spike.process(frame=frame, detections=[object()], tracker_rows=_row(510.0), source_seconds=0.1)
    assert m_spike.average_speed_kmh is None


def test_congestion_thresholds_and_insufficient_data() -> None:
    analytics = TrafficAnalytics(
        session_id="1" * 32,
        source_type="uploaded_video",
        model_name="yolo11n",
        camera=TrafficCameraConfiguration(name="defaults"),
    )
    assert analytics.camera.low_max_vehicles == 5
    assert analytics.camera.moderate_max_vehicles == 12
    assert analytics.camera.high_max_vehicles == 24
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    m1 = analytics.process(frame=frame, detections=[], tracker_rows=_row(20.0), source_seconds=0.0)
    assert m1.congestion == "insufficient_data"

    # 3 samples over >= 2.0s with 10 tracks -> provisional moderate (<= 12)
    rows_10 = np.vstack([_row(10 + i * 5, track_id=i + 1) for i in range(10)])
    analytics.process(frame=frame, detections=[object()] * 10, tracker_rows=rows_10, source_seconds=1.0)
    m3 = analytics.process(frame=frame, detections=[object()] * 10, tracker_rows=rows_10, source_seconds=2.5)
    assert m3.congestion == "moderate"
    assert m3.congestion_provisional is True


def test_recommendations_cover_persistent_stopped_and_high_inbound_flow() -> None:
    camera = TrafficCameraConfiguration(
        name="rec cam",
        lanes=[TrafficLane(lane_id="l1", label="L1", polygon=[_pt(0, 0), _pt(1, 0), _pt(1, 1), _pt(0, 1)])],
        counting_lines=[TrafficCountingLine(line_id="c1", start=_pt(0.5, 0), end=_pt(0.5, 1), positive_direction="inbound")],
    )
    analytics = TrafficAnalytics(
        session_id="2" * 32,
        source_type="uploaded_video",
        model_name="yolo11n",
        camera=camera,
    )
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    history = []
    # 6 stopped vehicles crossing from right to left (positive side for downward line -> inbound).
    for t, x in ((0.0, 55.0), (1.0, 55.0), (2.0, 55.0), (3.0, 48.0)):
        rows = np.vstack([_row(x, y=15 + i * 12, track_id=i + 1) for i in range(6)])
        history.append(analytics.process(frame=frame, detections=[object()] * 6, tracker_rows=rows, source_seconds=t))
    # One more sample so high_inbound_flow has 2 sustained samples.
    rows_stay = np.vstack([_row(48.0, y=15 + i * 12, track_id=i + 1) for i in range(6)])
    history.append(analytics.process(frame=frame, detections=[object()] * 6, tracker_rows=rows_stay, source_seconds=4.0))

    recs = build_recommendations(history[-1], camera, history=history)
    keys = {r.rule_key for r in recs}
    assert "persistent_stopped_vehicles" in keys
    assert "high_inbound_flow" in keys


def test_api_geometry_persistence_recommendation_decision_history_and_forecast(tmp_path: Path) -> None:
    app, settings = _create_app(tmp_path)
    with TestClient(app) as client:
        token = _login(client, "civic_officer", "urjasetu-civic-auth")
        created = client.post(
            "/public-traffic/sources",
            json={"source_type": "browser_camera", "name": "API test cam"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert created.status_code == 201
        sid = created.json()["session_id"]

        cfg = {
            "name": "API test cam",
            "junction_name": "Test Junction",
            "lanes": [{"lane_id": "l1", "label": "Zone 1", "polygon": [{"x": 0, "y": 0.4}, {"x": 1, "y": 0.4}, {"x": 1, "y": 1}, {"x": 0, "y": 1}]}],
            "counting_lines": [{"line_id": "c1", "start": {"x": 0.5, "y": 0.4}, "end": {"x": 0.5, "y": 1}, "positive_direction": "inbound"}],
            "meters_per_pixel": 0.05,
            "low_max_vehicles": 5,
            "moderate_max_vehicles": 12,
            "high_max_vehicles": 24,
            "low_occupancy_percent": 15,
            "moderate_occupancy_percent": 35,
            "high_occupancy_percent": 55,
            "latitude": None,
            "longitude": None,
            "location_verified": False,
        }
        saved = client.put(
            f"/public-traffic/sessions/{sid}/camera-configuration",
            json=cfg,
            headers={"Authorization": f"Bearer {token}"},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["camera_configuration"]["junction_name"] == "Test Junction"
        assert saved.json()["camera_configuration"]["low_occupancy_percent"] == 15

        # Insufficient history -> forecast must honestly return available=False.
        thin_forecast = client.get(
            f"/public-traffic/sessions/{sid}/forecast",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert thin_forecast.status_code == 200
        assert thin_forecast.json()["available"] is False
        assert thin_forecast.json()["minimum_observations"] == 48

        # Seed 50 timestamped metric samples spanning > 1 hour directly in store to verify real forecast path.
        store = TrafficSessionStore(settings.database_path)
        start_ts = datetime(2027, 1, 1, 10, 0, tzinfo=timezone.utc)
        for i in range(50):
            ts = start_ts + timedelta(minutes=2 * i)
            store.add_metric(
                sid,
                ts,
                {
                    "session_id": sid,
                    "timestamp": ts.isoformat(),
                    "source_type": "browser_camera",
                    "detections_this_frame": i % 10,
                    "visible_tracks": 2 + (i // 5),
                    "unique_tracked_vehicles": 10 + i,
                    "vehicle_counts_by_class": {"car": 10 + i},
                    "lane_counts": {"l1": 2},
                    "lane_occupancy_percent": {"l1": 10.0},
                    "inbound_flow_per_minute": 4.0,
                    "outbound_flow_per_minute": 3.0,
                    "stopped_vehicles": 0,
                    "queue_length_vehicles": 0,
                    "average_speed_kmh": 20.0,
                    "congestion": "low",
                    "congestion_basis": "test",
                    "tracks": [],
                    "model_name": "test",
                    "is_simulated": False,
                },
            )
        rec_id = "r" * 32
        store.add_recommendation(
            {
                "recommendation_id": rec_id,
                "session_id": sid,
                "rule_key": "increasing_queue",
                "timestamp": start_ts.isoformat(),
                "reason": "Queue rising",
                "supporting_metric": {"queue_latest": 6},
                "severity": "high",
                "suggested_action": "Review junction",
                "evidence_level": "medium",
                "status": "pending",
            }
        )
        assert store.recommendation_on_cooldown(sid, "increasing_queue", now=start_ts + timedelta(seconds=10), cooldown_seconds=300) is True

        full_forecast = client.get(
            f"/public-traffic/sessions/{sid}/forecast",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert full_forecast.status_code == 200
        body = full_forecast.json()
        assert body["available"] is True
        assert body["observations"] == 50
        assert len(body["forecast"]) == 6
        assert body["mae"] >= 0

        history = client.get("/public-traffic/history", headers={"Authorization": f"Bearer {token}"})
        assert history.status_code == 200
        assert len(history.json()) == 50

        decision = client.post(
            f"/public-traffic/recommendations/{rec_id}/decision",
            json={"decision": "approved", "note": "Verified on camera"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert decision.status_code == 200
        assert decision.json()["status"] == "approved"

        invalid = client.post(
            f"/public-traffic/recommendations/{rec_id}/decision",
            json={"decision": "rejected"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert invalid.status_code == 409

        resolved = client.post(
            f"/public-traffic/recommendations/{rec_id}/decision",
            json={"decision": "resolved"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resolved.status_code == 200
        assert resolved.json()["status"] == "resolved"
