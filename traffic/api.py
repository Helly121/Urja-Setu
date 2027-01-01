from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import uuid
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, StreamingResponse
from fastapi import WebSocket, WebSocketDisconnect

from traffic.cleanup import cleanup_expired_sessions, video_path
from traffic.config import TrafficSettings
from traffic.forecast import forecast_visible_tracks
from traffic.processing import TrafficProcessingError, TrafficProcessingManager
from traffic.realtime import TrafficMetricsHub
from traffic.schemas import (
    TrafficCameraConfiguration,
    TrafficMetadataResponse,
    TrafficMetricsResponse,
    TrafficRecommendationDecision,
    TrafficRecommendationResponse,
    TrafficSessionResponse,
    TrafficSourceCreate,
    TrafficStartRequest,
)
from traffic.security import TrafficCredentialError, encrypt_rtsp_url
from traffic.store import TrafficSessionStore
from traffic.detection import TrafficModelUnavailable
from traffic.video import TrafficVideoValidationError, inspect_mp4

_PAYLOAD_TOO_LARGE = 413


def _response_for(row: dict[str, Any]) -> TrafficSessionResponse:
    if row["status"] == "expired":
        message = "Temporary video storage has expired; session metadata is retained."
    elif row["status"] == "failed":
        message = row.get("error_message") or "The upload could not be validated."
    elif row.get("processing_status") == "processing":
        message = "YOLO vehicle detection and ByteTrack tracking are running."
    elif row.get("processing_status") == "completed":
        message = "Video processing completed using the configured detector and tracker."
    elif row.get("processing_status") == "failed":
        message = row.get("processing_error") or "Traffic processing failed."
    elif row["status"] == "validating":
        message = "The uploaded video is being validated."
    elif row.get("processing_status") == "not_started":
        message = (
            "Video validated. AI vehicle detection has not run."
            if row.get("source_type", "uploaded_video") == "uploaded_video"
            else "Source is ready. AI vehicle detection has not run."
        )
    else:
        message = f"Traffic processing status: {row.get('processing_status', 'not_started')}."
    return TrafficSessionResponse(
        session_id=row["session_id"],
        source_type=row.get("source_type", "uploaded_video"),
        status=row["status"],
        processing_status=row.get("processing_status", "not_started"),
        original_filename=row["original_filename"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=(
            datetime.fromisoformat(row["updated_at"])
            if row.get("updated_at")
            else None
        ),
        video_expires_at=datetime.fromisoformat(row["video_expires_at"]),
        metadata_expires_at=datetime.fromisoformat(row["metadata_expires_at"]),
        file_size_bytes=row["file_size_bytes"],
        video_metadata=row["video_metadata"],
        error_message=row["error_message"],
        processing_error=row.get("processing_error"),
        camera_configuration=row.get("camera_configuration"),
        message=message,
    )


def create_public_traffic_router(
    *,
    store: TrafficSessionStore,
    settings: TrafficSettings,
    processing: TrafficProcessingManager,
    metrics_hub: TrafficMetricsHub,
    current_user_dependency: Callable[..., Any],
    websocket_verifier: Callable[..., Any],
    platform_config: Any,
) -> APIRouter:
    router = APIRouter(prefix="/public-traffic", tags=["Public Traffic"])

    def require_civic_access(claims: Any) -> None:
        if not claims.can_view_operational() or not claims.can_access_vertical("civic"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Public Traffic access denied")

    def get_owned_session(session_id: str, claims: Any) -> dict[str, Any]:
        require_civic_access(claims)
        row = store.get_session(session_id)
        if row is None or (not claims.is_admin() and row["owner_username"] != claims.username):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Traffic session not found")
        return row

    def require_websocket_owner(websocket: WebSocket, session_id: str) -> dict[str, Any] | None:
        try:
            claims = websocket_verifier(websocket, platform_config)
            return get_owned_session(session_id, claims)
        except (HTTPException, ValueError):
            return None

    @router.post("/sessions", response_model=TrafficSessionResponse, status_code=status.HTTP_201_CREATED)
    async def upload_video(
        request: Request,
        filename: str = Query(min_length=1, max_length=255),
        claims: Any = Depends(current_user_dependency),
    ) -> TrafficSessionResponse:
        require_civic_access(claims)
        filename = filename.strip()
        if (
            not filename
            or "/" in filename
            or "\\" in filename
            or any(ord(character) < 32 for character in filename)
        ):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid video filename")
        if Path(filename).suffix.lower() != ".mp4":
            raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Only MP4 uploads are supported")
        content_type = request.headers.get("content-type", "application/octet-stream").split(";", 1)[0].strip().lower()
        if content_type not in {"application/octet-stream", "video/mp4"}:
            raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Only MP4 uploads are supported")

        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                declared_size = int(content_length)
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid Content-Length") from exc
            if declared_size < 0:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid Content-Length")
            if declared_size > settings.max_upload_bytes:
                raise HTTPException(status_code=_PAYLOAD_TOO_LARGE, detail="Video exceeds the configured upload limit")

        cleanup_expired_sessions(store, settings)
        settings.ensure_storage_dir()
        session_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc)
        store.create_session(
            session_id=session_id,
            owner_username=claims.username,
            original_filename=filename,
            created_at=now,
            video_expires_at=now + timedelta(hours=settings.video_retention_hours),
            metadata_expires_at=now + timedelta(days=settings.metadata_retention_days),
        )
        partial_path = settings.storage_dir / f"{session_id}.part"
        stored_path = video_path(settings.storage_dir, session_id)
        received_size = 0
        ready = False
        failure_message = "Upload was interrupted"

        try:
            with partial_path.open("wb") as destination:
                async for chunk in request.stream():
                    if not chunk:
                        continue
                    received_size += len(chunk)
                    if received_size > settings.max_upload_bytes:
                        failure_message = "Video exceeds the configured upload limit"
                        raise TrafficVideoValidationError(
                            failure_message,
                            status_code=_PAYLOAD_TOO_LARGE,
                        )
                    destination.write(chunk)
            if received_size == 0:
                failure_message = "The uploaded video is empty"
                raise TrafficVideoValidationError(failure_message)

            metadata = await asyncio.to_thread(
                inspect_mp4,
                partial_path,
                max_duration_seconds=settings.max_duration_seconds,
            )
            os.replace(partial_path, stored_path)
            store.mark_ready(
                session_id,
                file_size_bytes=received_size,
                video_metadata=metadata.model_dump(mode="json"),
            )
            ready = True
            row = store.get_session(session_id)
            if row is None:
                raise RuntimeError("Validated traffic session disappeared from its store")
            return _response_for(row)
        except TrafficVideoValidationError as exc:
            failure_message = exc.message
            raise HTTPException(
                status_code=exc.status_code,
                detail={"message": exc.message, "session_id": session_id},
            ) from exc
        finally:
            if not ready:
                if partial_path.exists():
                    partial_path.unlink()
                if stored_path.exists():
                    stored_path.unlink()
                store.mark_failed(session_id, failure_message)

    @router.post("/sources", response_model=TrafficSessionResponse, status_code=status.HTTP_201_CREATED)
    def create_live_source(
        source: TrafficSourceCreate,
        claims: Any = Depends(current_user_dependency),
    ) -> TrafficSessionResponse:
        require_civic_access(claims)
        cleanup_expired_sessions(store, settings)
        encrypted_source = None
        if source.source_type == "rtsp":
            if not settings.allows_rtsp_url(source.rtsp_url or ""):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="RTSP host is not in the server's authorized-host allowlist.",
                )
            try:
                encrypted_source = encrypt_rtsp_url(source.rtsp_url or "")
            except TrafficCredentialError as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=str(exc),
                ) from exc
        now = datetime.now(timezone.utc)
        session_id = uuid.uuid4().hex
        store.create_source_session(
            session_id=session_id,
            owner_username=claims.username,
            source_type=source.source_type,
            name=source.name,
            encrypted_source=encrypted_source,
            created_at=now,
            video_expires_at=now + timedelta(hours=settings.video_retention_hours),
            metadata_expires_at=now + timedelta(days=settings.metadata_retention_days),
        )
        row = store.get_session(session_id)
        if row is None:
            raise RuntimeError("Configured traffic source disappeared from its store")
        return _response_for(row)

    @router.get("/model-status")
    def get_model_status(claims: Any = Depends(current_user_dependency)) -> dict[str, Any]:
        require_civic_access(claims)
        return processing.model_status()

    @router.get("/sessions", response_model=list[TrafficSessionResponse])
    def list_sessions(claims: Any = Depends(current_user_dependency)) -> list[TrafficSessionResponse]:
        require_civic_access(claims)
        cleanup_expired_sessions(store, settings)
        owner = None if claims.is_admin() else claims.username
        return [_response_for(row) for row in store.list_sessions(owner_username=owner)]

    @router.get("/sessions/{session_id}", response_model=TrafficSessionResponse)
    def get_session(
        session_id: str,
        claims: Any = Depends(current_user_dependency),
    ) -> TrafficSessionResponse:
        require_civic_access(claims)
        cleanup_expired_sessions(store, settings)
        row = get_owned_session(session_id, claims)
        return _response_for(row)

    @router.post("/sessions/{session_id}/start", response_model=TrafficSessionResponse)
    def start_processing(
        session_id: str,
        options: TrafficStartRequest = TrafficStartRequest(),
        claims: Any = Depends(current_user_dependency),
    ) -> TrafficSessionResponse:
        require_civic_access(claims)
        cleanup_expired_sessions(store, settings)
        row = get_owned_session(session_id, claims)
        try:
            processing.start(
                session_id,
                confidence_threshold=options.confidence_threshold,
                image_size=options.image_size,
            )
        except TrafficCredentialError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Stored RTSP credentials cannot be decrypted with the current configuration.",
            ) from exc
        except TrafficModelUnavailable as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
        except TrafficProcessingError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        updated = store.get_session(session_id)
        return _response_for(updated or row)

    @router.post("/sessions/{session_id}/stop", response_model=TrafficSessionResponse)
    def stop_processing(
        session_id: str,
        claims: Any = Depends(current_user_dependency),
    ) -> TrafficSessionResponse:
        row = get_owned_session(session_id, claims)
        try:
            processing.stop(session_id)
        except TrafficProcessingError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        updated = store.get_session(session_id)
        return _response_for(updated or row)

    @router.post("/sessions/{session_id}/retry", response_model=TrafficSessionResponse)
    def retry_processing(
        session_id: str,
        options: TrafficStartRequest = TrafficStartRequest(),
        claims: Any = Depends(current_user_dependency),
    ) -> TrafficSessionResponse:
        require_civic_access(claims)
        cleanup_expired_sessions(store, settings)
        row = get_owned_session(session_id, claims)
        if row["processing_status"] not in {"failed", "stopped", "completed", "not_started"}:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Session cannot be retried in its current state")
        try:
            processing.start(
                session_id,
                confidence_threshold=options.confidence_threshold,
                image_size=options.image_size,
            )
        except TrafficCredentialError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Stored RTSP credentials cannot be decrypted with the current configuration.",
            ) from exc
        except TrafficModelUnavailable as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
        except TrafficProcessingError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        updated = store.get_session(session_id)
        return _response_for(updated or row)

    @router.put("/sessions/{session_id}/camera-configuration", response_model=TrafficSessionResponse)
    def save_camera_configuration(
        session_id: str,
        configuration: TrafficCameraConfiguration,
        claims: Any = Depends(current_user_dependency),
    ) -> TrafficSessionResponse:
        row = get_owned_session(session_id, claims)
        if row["processing_status"] in {"queued", "processing", "stopping"}:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Stop processing before changing camera geometry")
        store.set_camera_configuration(session_id, configuration.model_dump(mode="json"))
        updated = store.get_session(session_id)
        return _response_for(updated or row)

    @router.get("/sessions/{session_id}/metrics", response_model=list[TrafficMetricsResponse])
    def get_session_metrics(
        session_id: str,
        after: str | None = Query(default=None),
        limit: int = Query(default=1000, ge=1, le=5000),
        claims: Any = Depends(current_user_dependency),
    ) -> list[TrafficMetricsResponse]:
        get_owned_session(session_id, claims)
        return [TrafficMetricsResponse.model_validate(item) for item in store.list_metrics(session_id, after=after, limit=limit)]

    @router.get(
        "/sessions/{session_id}/recommendations",
        response_model=list[TrafficRecommendationResponse],
    )
    def get_session_recommendations(
        session_id: str,
        claims: Any = Depends(current_user_dependency),
    ) -> list[TrafficRecommendationResponse]:
        get_owned_session(session_id, claims)
        return [
            TrafficRecommendationResponse.model_validate(item)
            for item in store.list_recommendations(session_id)
        ]

    @router.post("/recommendations/{recommendation_id}/acknowledge")
    def acknowledge_recommendation(
        recommendation_id: str,
        claims: Any = Depends(current_user_dependency),
    ) -> dict[str, Any]:
        recommendation = store.get_recommendation(recommendation_id)
        if recommendation is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recommendation not found")
        get_owned_session(recommendation["session_id"], claims)
        if not store.acknowledge_recommendation(
            recommendation_id,
            acknowledged_by=claims.username,
        ):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Recommendation is already acknowledged")
        return {"recommendation_id": recommendation_id, "status": "acknowledged"}

    @router.post("/recommendations/{recommendation_id}/decision")
    def decide_recommendation(
        recommendation_id: str,
        body: TrafficRecommendationDecision,
        claims: Any = Depends(current_user_dependency),
    ) -> dict[str, Any]:
        recommendation = store.get_recommendation(recommendation_id)
        if recommendation is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recommendation not found")
        get_owned_session(recommendation["session_id"], claims)
        if not store.decide_recommendation(
            recommendation_id,
            decision=body.decision,
            actor=claims.username,
            note=body.note,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Recommendation cannot transition to that status",
            )
        return {
            "recommendation_id": recommendation_id,
            "status": body.decision,
            "decision_by": claims.username,
        }

    @router.get("/history")
    def get_history(
        start: str | None = Query(default=None),
        end: str | None = Query(default=None),
        limit: int = Query(default=500, ge=1, le=2000),
        claims: Any = Depends(current_user_dependency),
    ) -> list[dict[str, Any]]:
        require_civic_access(claims)
        import json as _json

        owner = None if claims.is_admin() else claims.username
        rows = store.list_history(owner_username=owner, start=start, end=end, limit=limit)
        results: list[dict[str, Any]] = []
        for row in rows:
            raw_metrics = row.get("metrics_json")
            raw_camera = row.get("camera_configuration_json")
            parsed_camera = _json.loads(raw_camera) if raw_camera else None
            parsed_metrics = _json.loads(raw_metrics) if raw_metrics else None
            results.append(
                {
                    "session_id": row["session_id"],
                    "source_type": row["source_type"],
                    "original_filename": row["original_filename"],
                    "camera_name": parsed_camera.get("name") if isinstance(parsed_camera, dict) else row["original_filename"],
                    "processing_status": row["processing_status"],
                    "created_at": row["created_at"],
                    "sample_timestamp": row["sample_timestamp"],
                    "visible_tracks": parsed_metrics.get("visible_tracks") if isinstance(parsed_metrics, dict) else None,
                    "unique_tracked_vehicles": parsed_metrics.get("unique_tracked_vehicles") if isinstance(parsed_metrics, dict) else None,
                    "queue_length_vehicles": parsed_metrics.get("queue_length_vehicles") if isinstance(parsed_metrics, dict) else None,
                    "stopped_vehicles": parsed_metrics.get("stopped_vehicles") if isinstance(parsed_metrics, dict) else None,
                    "inbound_flow_per_minute": parsed_metrics.get("inbound_flow_per_minute") if isinstance(parsed_metrics, dict) else None,
                    "outbound_flow_per_minute": parsed_metrics.get("outbound_flow_per_minute") if isinstance(parsed_metrics, dict) else None,
                    "congestion": parsed_metrics.get("congestion") if isinstance(parsed_metrics, dict) else None,
                }
            )
        return results

    @router.get("/sessions/{session_id}/forecast")
    def get_forecast(
        session_id: str,
        claims: Any = Depends(current_user_dependency),
    ) -> dict[str, Any]:
        row = get_owned_session(session_id, claims)
        samples = store.list_metrics(session_id, limit=5000)
        points: list[tuple[datetime, float]] = []
        for item in samples:
            raw_ts = item.get("timestamp")
            raw_tracks = item.get("visible_tracks")
            if raw_ts is None or raw_tracks is None:
                continue
            try:
                ts = datetime.fromisoformat(str(raw_ts))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                points.append((ts, float(raw_tracks)))
            except (ValueError, TypeError):
                continue
        result = forecast_visible_tracks(points)
        if result.get("available"):
            camera_cfg = row.get("camera_configuration") or {}
            camera_name = str(camera_cfg.get("name") or row["original_filename"])
            store.record_forecast_evaluation(
                owner_username=row["owner_username"],
                camera_name=camera_name,
                model_version=str(result["model_version"]),
                observation_count=int(result["observations"]),
                span_seconds=float(result["span_seconds"]),
                mae=float(result["mae"]),
                rmse=float(result["rmse"]),
                horizon_seconds=float(result["horizon_seconds"]),
            )
        return result

    @router.get("/sessions/{session_id}/annotated.mjpeg")
    def get_annotated_video(
        session_id: str,
        claims: Any = Depends(current_user_dependency),
    ) -> StreamingResponse:
        row = get_owned_session(session_id, claims)
        if row["processing_status"] not in {"queued", "processing", "stopping", "completed"}:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Annotated video is not available")

        def frames():
            sequence = 0
            while True:
                next_frame = processing.wait_for_frame(session_id, after_sequence=sequence)
                if next_frame is None:
                    current = store.get_session(session_id)
                    if current is None or current["processing_status"] not in {
                        "queued",
                        "processing",
                        "stopping",
                    }:
                        return
                    continue
                sequence, jpeg = next_frame
                yield (
                    b"--frame\r\nContent-Type: image/jpeg\r\n"
                    + f"Content-Length: {len(jpeg)}\r\n\r\n".encode("ascii")
                    + jpeg
                    + b"\r\n"
                )

        return StreamingResponse(
            frames(),
            media_type="multipart/x-mixed-replace; boundary=frame",
            headers={"Cache-Control": "no-store"},
        )

    @router.websocket("/sessions/{session_id}/annotated")
    async def annotated_video_websocket(websocket: WebSocket, session_id: str) -> None:
        row = require_websocket_owner(websocket, session_id)
        if row is None or row["processing_status"] not in {
            "queued",
            "processing",
            "stopping",
            "completed",
        }:
            await websocket.close(code=1008, reason="Unauthorized or unavailable traffic session")
            return
        await websocket.accept()
        sequence = 0
        try:
            while True:
                next_frame = await asyncio.to_thread(
                    processing.wait_for_frame,
                    session_id,
                    after_sequence=sequence,
                    timeout=2.0,
                )
                if next_frame is None:
                    current = store.get_session(session_id)
                    if current is None or current["processing_status"] not in {
                        "queued",
                        "processing",
                        "stopping",
                    }:
                        return
                    continue
                sequence, jpeg = next_frame
                await websocket.send_bytes(jpeg)
        except WebSocketDisconnect:
            return

    @router.websocket("/sessions/{session_id}/metrics")
    async def metrics_websocket(websocket: WebSocket, session_id: str) -> None:
        row = require_websocket_owner(websocket, session_id)
        if row is None:
            await websocket.close(code=1008, reason="Unauthorized traffic session")
            return
        await websocket.accept()
        metrics_hub.register(session_id, websocket, asyncio.get_running_loop())
        recent = store.list_metrics(session_id, limit=1)
        try:
            if recent:
                await websocket.send_json({"type": "traffic_metrics", "data": recent[-1]})
            while True:
                text = await websocket.receive_text()
                if text.strip().lower() == "ping":
                    await websocket.send_json({"type": "pong"})
        except WebSocketDisconnect:
            pass
        finally:
            metrics_hub.unregister(session_id, websocket)

    @router.websocket("/sessions/{session_id}/webcam")
    async def webcam_websocket(websocket: WebSocket, session_id: str) -> None:
        row = require_websocket_owner(websocket, session_id)
        if row is None or row["source_type"] != "browser_camera":
            await websocket.close(code=1008, reason="Unauthorized or invalid webcam session")
            return
        if row["processing_status"] not in {"queued", "processing"}:
            await websocket.close(code=1008, reason="Start processing before sending webcam frames")
            return
        await websocket.accept()
        try:
            while True:
                message = await websocket.receive()
                if message.get("type") == "websocket.disconnect":
                    break
                jpeg = message.get("bytes")
                if not isinstance(jpeg, bytes):
                    await websocket.send_json(
                        {"type": "frame_rejected", "message": "Webcam frames must be binary JPEG data."}
                    )
                    continue
                try:
                    await asyncio.to_thread(processing.submit_webcam_frame, session_id, jpeg)
                except (ValueError, TrafficProcessingError) as exc:
                    await websocket.send_json({"type": "frame_rejected", "message": str(exc)})
        except WebSocketDisconnect:
            pass
        finally:
            try:
                processing.stop(session_id, reason="webcam_disconnected")
            except TrafficProcessingError:
                pass

    @router.get("/sessions/{session_id}/metadata", response_model=TrafficMetadataResponse)
    def get_session_metadata(
        session_id: str,
        claims: Any = Depends(current_user_dependency),
    ) -> TrafficMetadataResponse:
        require_civic_access(claims)
        cleanup_expired_sessions(store, settings)
        row = get_owned_session(session_id, claims)
        if row["video_metadata"] is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Video metadata is not available")
        return TrafficMetadataResponse(
            session_id=session_id,
            video_metadata=row["video_metadata"],
        )

    @router.get("/sessions/{session_id}/video", response_class=FileResponse)
    def get_session_video(
        session_id: str,
        claims: Any = Depends(current_user_dependency),
    ) -> FileResponse:
        require_civic_access(claims)
        cleanup_expired_sessions(store, settings)
        row = get_owned_session(session_id, claims)
        if row["status"] != "ready" or row["source_type"] != "uploaded_video":
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="Video is not available for preview")
        path = video_path(settings.storage_dir, session_id)
        if not path.is_file():
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="Video is no longer available")
        return FileResponse(path, media_type="video/mp4")

    return router
