from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sqlite3
import sys
import time
from types import ModuleType

import cv2
import numpy as np
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest

from sensors.config import load_platform_config
from traffic.config import TrafficSettings
from traffic.security import decrypt_rtsp_url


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


def _make_mp4(path: Path) -> bytes:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (32, 24))
    if not writer.isOpened():
        pytest.skip("OpenCV MP4 encoding is unavailable in this environment")
    for _ in range(5):
        writer.write(np.zeros((24, 32, 3), dtype=np.uint8))
    writer.release()
    return path.read_bytes()


def _create_app(
    tmp_path: Path,
    *,
    max_duration_seconds: float = 10,
    rtsp_allowed_hosts: tuple[str, ...] = (),
):
    app_mod = _load_platform_app_mod()
    settings = TrafficSettings(
        storage_dir=tmp_path / "private-traffic",
        max_upload_bytes=2_000,
        max_duration_seconds=max_duration_seconds,
        video_retention_hours=24,
        metadata_retention_days=30,
        model_path=tmp_path / "model-not-installed.pt",
        rtsp_allowed_hosts=rtsp_allowed_hosts,
    )
    app = app_mod.create_control_plane_app(
        config=load_platform_config(),
        db_path=tmp_path / "control-plane.sqlite3",
        traffic_settings=settings,
        enable_mqtt=False,
    )
    return app, settings


def _login(client: TestClient, username: str, password: str) -> str:
    response = client.post("/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return str(response.json()["access_token"])


def _upload(client: TestClient, token: str, filename: str, payload: bytes):
    return client.post(
        f"/public-traffic/sessions?filename={filename}",
        content=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "video/mp4",
        },
    )


def test_upload_creates_session_metadata_and_authorized_preview(tmp_path: Path) -> None:
    app, settings = _create_app(tmp_path)
    clip = _make_mp4(tmp_path / "sample.mp4")
    with TestClient(app) as client:
        civic_token = _login(client, "civic_officer", "urjasetu-civic-auth")
        response = _upload(client, civic_token, "sample.mp4", clip)

        assert response.status_code == 201, response.text
        session = response.json()
        assert session["status"] == "ready"
        assert session["source_type"] == "uploaded_video"
        assert session["message"] == "Video validated. AI vehicle detection has not run."
        assert session["video_metadata"]["format"] == "mp4"
        assert session["video_metadata"]["decoded_frames"] == 5
        assert session["video_metadata"]["width"] == 32
        assert session["video_metadata"]["height"] == 24
        assert session["video_metadata"]["duration_seconds"] == pytest.approx(1.0, abs=0.2)

        session_id = session["session_id"]
        status_response = client.get(
            f"/public-traffic/sessions/{session_id}",
            headers={"Authorization": f"Bearer {civic_token}"},
        )
        assert status_response.status_code == 200
        assert status_response.json()["session_id"] == session_id

        metadata_response = client.get(
            f"/public-traffic/sessions/{session_id}/metadata",
            headers={"Authorization": f"Bearer {civic_token}"},
        )
        assert metadata_response.status_code == 200
        assert metadata_response.json()["video_metadata"] == session["video_metadata"]

        preview_response = client.get(
            f"/public-traffic/sessions/{session_id}/video",
            headers={"Authorization": f"Bearer {civic_token}"},
        )
        assert preview_response.status_code == 200
        assert preview_response.headers["content-type"].startswith("video/mp4")
        assert preview_response.content == clip
        assert (settings.storage_dir / f"{session_id}.mp4").is_file()


def test_invalid_extension_and_unauthorized_upload_are_rejected(tmp_path: Path) -> None:
    app, _ = _create_app(tmp_path)
    with TestClient(app) as client:
        assert client.post(
            "/public-traffic/sessions?filename=clip.avi",
            content=b"not a video",
            headers={"Authorization": f"Bearer {_login(client, 'civic_officer', 'urjasetu-civic-auth')}"},
        ).status_code == 415
        assert client.post(
            "/public-traffic/sessions?filename=clip.mp4",
            content=b"not a video",
        ).status_code == 401

        industrial_token = _login(client, "operator_tex", "urjasetu-tex-op")
        denied = _upload(client, industrial_token, "clip.mp4", b"not a video")
        assert denied.status_code == 403


def test_corrupt_mp4_and_unsupported_container_are_rejected(tmp_path: Path) -> None:
    app, _ = _create_app(tmp_path)
    with TestClient(app) as client:
        token = _login(client, "civic_officer", "urjasetu-civic-auth")
        corrupt = _upload(client, token, "corrupt.mp4", b"\x00\x00\x00\x18ftypisom" + b"corrupt data")
        assert corrupt.status_code == 422
        session_id = corrupt.json()["detail"]["session_id"]
        failed_session = client.get(
            f"/public-traffic/sessions/{session_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert failed_session.status_code == 200
        assert failed_session.json()["status"] == "failed"
        assert failed_session.json()["video_metadata"] is None

        unsupported = _upload(client, token, "renamed.mp4", b"RIFF\x20\x00\x00\x00AVI ")
        assert unsupported.status_code == 422
        assert "MP4 container" in unsupported.json()["detail"]["message"]


def test_upload_size_limit_is_enforced(tmp_path: Path) -> None:
    app, _ = _create_app(tmp_path)
    with TestClient(app) as client:
        token = _login(client, "civic_officer", "urjasetu-civic-auth")
        response = _upload(client, token, "large.mp4", b"x" * 2_001)
        assert response.status_code == 413


def test_video_duration_limit_is_enforced(tmp_path: Path) -> None:
    app, _ = _create_app(tmp_path, max_duration_seconds=0.5)
    clip = _make_mp4(tmp_path / "too-long.mp4")
    with TestClient(app) as client:
        token = _login(client, "civic_officer", "urjasetu-civic-auth")
        response = _upload(client, token, "too-long.mp4", clip)
        assert response.status_code == 413
        session_id = response.json()["detail"]["session_id"]
        session = client.get(
            f"/public-traffic/sessions/{session_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert session.json()["status"] == "failed"


def test_upload_session_and_video_survive_app_restart(tmp_path: Path) -> None:
    clip = _make_mp4(tmp_path / "restart.mp4")
    first_app, settings = _create_app(tmp_path)
    with TestClient(first_app) as first_client:
        token = _login(first_client, "civic_officer", "urjasetu-civic-auth")
        uploaded = _upload(first_client, token, "restart.mp4", clip)
        assert uploaded.status_code == 201, uploaded.text
        session_id = uploaded.json()["session_id"]

    second_app, second_settings = _create_app(tmp_path)
    assert second_settings.database_path == settings.database_path
    with TestClient(second_app) as second_client:
        token = _login(second_client, "civic_officer", "urjasetu-civic-auth")
        persisted = second_client.get(
            f"/public-traffic/sessions/{session_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert persisted.status_code == 200
        assert persisted.json()["status"] == "ready"
        preview = second_client.get(
            f"/public-traffic/sessions/{session_id}/video",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert preview.status_code == 200
        assert preview.content == clip


def test_expired_video_is_removed_while_session_metadata_remains(tmp_path: Path) -> None:
    app, settings = _create_app(tmp_path)
    clip = _make_mp4(tmp_path / "expire.mp4")
    with TestClient(app) as client:
        token = _login(client, "civic_officer", "urjasetu-civic-auth")
        uploaded = _upload(client, token, "expire.mp4", clip)
        assert uploaded.status_code == 201, uploaded.text
        session_id = uploaded.json()["session_id"]
        with sqlite3.connect(settings.database_path) as connection:
            connection.execute(
                "UPDATE traffic_video_sessions SET video_expires_at = ? WHERE session_id = ?",
                ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), session_id),
            )

        session = client.get(
            f"/public-traffic/sessions/{session_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert session.status_code == 200
        assert session.json()["status"] == "expired"
        assert session.json()["video_metadata"] is not None
        assert not (settings.storage_dir / f"{session_id}.mp4").exists()


def test_session_is_not_visible_to_unauthorized_role(tmp_path: Path) -> None:
    app, _ = _create_app(tmp_path)
    clip = _make_mp4(tmp_path / "private.mp4")
    with TestClient(app) as client:
        civic_token = _login(client, "civic_officer", "urjasetu-civic-auth")
        uploaded = _upload(client, civic_token, "private.mp4", clip)
        assert uploaded.status_code == 201
        session_id = uploaded.json()["session_id"]
        auditor_token = _login(client, "auditor", "urjasetu-auditor")
        response = client.get(
            f"/public-traffic/sessions/{session_id}",
            headers={"Authorization": f"Bearer {auditor_token}"},
        )
        assert response.status_code == 403


def test_missing_model_keeps_upload_available_but_blocks_inference(tmp_path: Path) -> None:
    app, _ = _create_app(tmp_path)
    clip = _make_mp4(tmp_path / "without-model.mp4")
    with TestClient(app) as client:
        token = _login(client, "civic_officer", "urjasetu-civic-auth")
        uploaded = _upload(client, token, "without-model.mp4", clip)
        assert uploaded.status_code == 201, uploaded.text
        session_id = uploaded.json()["session_id"]

        model_status = client.get(
            "/public-traffic/model-status",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert model_status.status_code == 200
        assert model_status.json()["file_present"] is False

        start = client.post(
            f"/public-traffic/sessions/{session_id}/start",
            json={},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert start.status_code == 503
        current = client.get(
            f"/public-traffic/sessions/{session_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert current.json()["processing_status"] == "not_started"


def test_invalid_present_model_is_fatal_to_processing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, settings = _create_app(tmp_path)
    clip = _make_mp4(tmp_path / "corrupt-model-input.mp4")
    settings.model_path.write_bytes(b"corrupt checkpoint")
    torch = ModuleType("torch")
    torch.cuda = type("Cuda", (), {"is_available": staticmethod(lambda: False)})()  # type: ignore[attr-defined]
    ultralytics = ModuleType("ultralytics")

    def reject_checkpoint(*args: object, **kwargs: object) -> None:
        raise RuntimeError("invalid checkpoint")

    ultralytics.YOLO = reject_checkpoint  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "ultralytics", ultralytics)
    with TestClient(app) as client:
        token = _login(client, "civic_officer", "urjasetu-civic-auth")
        uploaded = _upload(client, token, "corrupt-model-input.mp4", clip)
        assert uploaded.status_code == 201, uploaded.text
        session_id = uploaded.json()["session_id"]
        start = client.post(
            f"/public-traffic/sessions/{session_id}/start",
            json={},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert start.status_code == 503
        assert "RuntimeError" in start.json()["detail"]


def test_rtsp_source_credentials_are_encrypted_and_not_returned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("URJASETU_TRAFFIC_CREDENTIAL_KEY", key)
    app, settings = _create_app(tmp_path, rtsp_allowed_hosts=("192.0.2.10",))
    rtsp_url = "rtsp://camera-user:camera-secret@192.0.2.10:554/stream"
    with TestClient(app) as client:
        token = _login(client, "civic_officer", "urjasetu-civic-auth")
        response = client.post(
            "/public-traffic/sources",
            json={"source_type": "rtsp", "name": "Authorized test camera", "rtsp_url": rtsp_url},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 201, response.text
        assert rtsp_url not in response.text
        session_id = response.json()["session_id"]

    with sqlite3.connect(settings.database_path) as connection:
        encrypted = connection.execute(
            "SELECT source_config_encrypted FROM traffic_video_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()[0]
    assert rtsp_url not in encrypted
    assert decrypt_rtsp_url(encrypted) == rtsp_url


def test_unallowlisted_rtsp_host_is_rejected(tmp_path: Path) -> None:
    app, settings = _create_app(tmp_path, rtsp_allowed_hosts=("camera.example",))
    with TestClient(app) as client:
        token = _login(client, "civic_officer", "urjasetu-civic-auth")
        response = client.post(
            "/public-traffic/sources",
            json={
                "source_type": "rtsp",
                "name": "Unapproved camera",
                "rtsp_url": "rtsp://192.0.2.10/stream",
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 403
        assert response.json()["detail"].startswith("RTSP host is not")

    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM traffic_video_sessions").fetchone()[0] == 0


def test_browser_webcam_websocket_persists_real_pipeline_metrics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, _ = _create_app(tmp_path)

    class StubDetector:
        model_name = "test-detector"
        device = "cpu"

        def load(self) -> None:
            return

        def predict(self, frame, *, confidence_floor, image_size=None):
            return [], 0

    class EmptyTracker:
        def __init__(self, confidence_threshold: float) -> None:
            del confidence_threshold

        def update(self, detections, frame):
            return np.empty((0, 8), dtype=np.float32)

    monkeypatch.setattr("traffic.processing.ByteTrackSession", EmptyTracker)
    with TestClient(app) as client:
        token = _login(client, "civic_officer", "urjasetu-civic-auth")
        source = client.post(
            "/public-traffic/sources",
            json={"source_type": "browser_camera", "name": "Local test webcam"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert source.status_code == 201, source.text
        session_id = source.json()["session_id"]
        app.state.traffic_processing.detector = StubDetector()
        started = client.post(
            f"/public-traffic/sessions/{session_id}/start",
            json={},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert started.status_code == 200, started.text

        ok, jpeg = cv2.imencode(".jpg", np.zeros((24, 32, 3), dtype=np.uint8))
        assert ok
        with client.websocket_connect(
            f"/public-traffic/sessions/{session_id}/webcam?token={token}"
        ) as websocket:
            for _ in range(4):
                websocket.send_bytes(jpeg.tobytes())
                time.sleep(0.1)
            deadline = time.monotonic() + 5
            samples = []
            while time.monotonic() < deadline:
                response = client.get(
                    f"/public-traffic/sessions/{session_id}/metrics",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert response.status_code == 200
                samples = response.json()
                if samples:
                    break
                time.sleep(0.05)
            assert samples
            assert samples[-1]["source_type"] == "browser_camera"
            assert samples[-1]["is_simulated"] is False
            assert samples[-1]["visible_tracks"] == 0

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            status_response = client.get(
                f"/public-traffic/sessions/{session_id}",
                headers={"Authorization": f"Bearer {token}"},
            )
            if status_response.json()["processing_status"] == "stopped":
                break
            time.sleep(0.05)
        assert status_response.json()["processing_status"] == "stopped"


def test_session_list_is_scoped_to_owner(tmp_path: Path) -> None:
    app, _ = _create_app(tmp_path)
    clip = _make_mp4(tmp_path / "owner.mp4")
    with TestClient(app) as client:
        civic_token = _login(client, "civic_officer", "urjasetu-civic-auth")
        uploaded = _upload(client, civic_token, "owner.mp4", clip)
        assert uploaded.status_code == 201
        session_id = uploaded.json()["session_id"]
        listed = client.get(
            "/public-traffic/sessions",
            headers={"Authorization": f"Bearer {civic_token}"},
        )
        assert listed.status_code == 200
        assert [item["session_id"] for item in listed.json()] == [session_id]
