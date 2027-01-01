from __future__ import annotations

from datetime import datetime
import math
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

from traffic.geometry import polygon_area, polygon_self_intersects


class TrafficVideoMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["mp4"] = "mp4"
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    frame_rate: float = Field(gt=0, allow_inf_nan=False)
    decoded_frames: int = Field(gt=0)
    duration_seconds: float = Field(gt=0, allow_inf_nan=False)


class TrafficSourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: Literal["browser_camera", "rtsp"]
    name: str = Field(min_length=1, max_length=100)
    rtsp_url: str | None = Field(default=None, max_length=2048)

    @model_validator(mode="after")
    def validate_source(self) -> TrafficSourceCreate:
        if self.source_type == "rtsp":
            if self.rtsp_url is None:
                raise ValueError("An RTSP URL is required for an RTSP source")
            parsed = urlsplit(self.rtsp_url)
            if parsed.scheme not in {"rtsp", "rtsps"} or not parsed.hostname:
                raise ValueError("RTSP source must use a valid rtsp:// or rtsps:// URL")
        elif self.rtsp_url is not None:
            raise ValueError("A browser camera source cannot include an RTSP URL")
        return self


class TrafficStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confidence_threshold: float = Field(default=0.25, gt=0, le=1, allow_inf_nan=False)
    image_size: int = Field(default=640, ge=320, le=1280)


class NormalizedPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)


class TrafficLane(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lane_id: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=100)
    polygon: list[NormalizedPoint] = Field(min_length=3, max_length=64)

    @model_validator(mode="after")
    def validate_polygon(self) -> TrafficLane:
        if polygon_area(self.polygon) <= 1e-6:
            raise ValueError(f"Lane {self.lane_id} polygon area is too small")
        if polygon_self_intersects(self.polygon):
            raise ValueError(f"Lane {self.lane_id} polygon must not self-intersect")
        return self


class TrafficCountingLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: str = Field(min_length=1, max_length=64)
    start: NormalizedPoint
    end: NormalizedPoint
    positive_direction: Literal["inbound", "outbound"]

    @model_validator(mode="after")
    def validate_line(self) -> TrafficCountingLine:
        length = math.hypot(self.end.x - self.start.x, self.end.y - self.start.y)
        if length <= 1e-4:
            raise ValueError(f"Counting line {self.line_id} must have a non-zero length")
        return self


class TrafficCameraConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    junction_name: str = Field(default="", max_length=120)
    lanes: list[TrafficLane] = Field(default_factory=list, max_length=16)
    counting_lines: list[TrafficCountingLine] = Field(default_factory=list, max_length=16)
    meters_per_pixel: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    low_max_vehicles: int = Field(default=5, ge=0)
    moderate_max_vehicles: int = Field(default=12, ge=1)
    high_max_vehicles: int = Field(default=24, ge=2)
    low_occupancy_percent: float = Field(default=20, ge=0, le=100, allow_inf_nan=False)
    moderate_occupancy_percent: float = Field(default=40, gt=0, le=100, allow_inf_nan=False)
    high_occupancy_percent: float = Field(default=60, gt=0, le=100, allow_inf_nan=False)
    latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    location_verified: bool = False

    @model_validator(mode="after")
    def validate_configuration(self) -> TrafficCameraConfiguration:
        lane_ids = [lane.lane_id for lane in self.lanes]
        line_ids = [line.line_id for line in self.counting_lines]
        if len(lane_ids) != len(set(lane_ids)):
            raise ValueError("Lane IDs must be unique")
        if len(line_ids) != len(set(line_ids)):
            raise ValueError("Counting-line IDs must be unique")
        if not self.low_max_vehicles < self.moderate_max_vehicles < self.high_max_vehicles:
            raise ValueError("Congestion thresholds must increase from low to severe")
        if not (
            self.low_occupancy_percent
            < self.moderate_occupancy_percent
            < self.high_occupancy_percent
        ):
            raise ValueError("Occupancy thresholds must increase from low to severe")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Both latitude and longitude must be configured together")
        if self.location_verified and self.latitude is None:
            raise ValueError("A location cannot be verified without coordinates")
        return self


class TrafficVehicleTrack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track_id: int = Field(ge=1)
    vehicle_class: Literal["car", "motorcycle", "bus", "truck"]
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    bbox_xyxy: tuple[float, float, float, float]
    direction: Literal["left", "right", "up", "down", "unknown"]
    lane_id: str | None = None
    stopped: bool
    speed_kmh: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class TrafficMetricsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    timestamp: datetime
    source_type: Literal["uploaded_video", "browser_camera", "rtsp"]
    detections_this_frame: int = Field(ge=0)
    visible_tracks: int = Field(ge=0)
    active_tracked_vehicles: int = Field(default=0, ge=0)
    unique_tracked_vehicles: int = Field(ge=0)
    vehicle_counts_by_class: dict[str, int]
    visible_counts_by_class: dict[str, int] = Field(default_factory=dict)
    lane_counts: dict[str, int]
    lane_direction_counts: dict[str, dict[str, int]] = Field(default_factory=dict)
    lane_occupancy_percent: dict[str, float]
    lane_queue_lengths: dict[str, int] = Field(default_factory=dict)
    lane_congestion: dict[str, str] = Field(default_factory=dict)
    line_crossing_counts: dict[str, int] = Field(default_factory=dict)
    line_crossings_by_class: dict[str, int] = Field(default_factory=dict)
    line_crossings_by_line: dict[str, dict[str, int]] = Field(default_factory=dict)
    inbound_flow_per_minute: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    outbound_flow_per_minute: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    stopped_vehicles: int = Field(ge=0)
    queue_length_vehicles: int | None = Field(default=None, ge=0)
    average_speed_kmh: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    congestion: Literal["low", "moderate", "high", "severe", "unavailable", "insufficient_data"]
    congestion_provisional: bool = False
    congestion_basis: str
    congestion_indicators: dict[str, int | float | str] = Field(default_factory=dict)
    tracks: list[TrafficVehicleTrack]
    model_name: str
    is_simulated: Literal[False] = False


class TrafficRecommendationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommendation_id: str
    session_id: str
    rule_key: str
    timestamp: datetime
    reason: str
    supporting_metric: dict[str, int | float | str]
    severity: Literal["low", "medium", "moderate", "high", "severe", "critical"]
    suggested_action: str
    evidence_level: Literal["low", "medium", "high"]
    status: Literal["open", "acknowledged", "pending", "approved", "rejected", "resolved"] = "pending"
    camera_name: str = ""
    junction_name: str = ""
    lane_id: str | None = None
    acknowledged_by: str | None = None
    decision_by: str | None = None
    decision_at: datetime | None = None
    decision_note: str | None = None


class TrafficRecommendationDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected", "resolved"]
    note: str | None = Field(default=None, max_length=500)


class TrafficSessionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=32, max_length=32)
    source_type: Literal["uploaded_video", "browser_camera", "rtsp"] = "uploaded_video"
    status: Literal["validating", "ready", "failed", "expired"]
    processing_status: Literal[
        "not_started", "queued", "processing", "stopping", "completed", "stopped", "failed"
    ] = "not_started"
    original_filename: str
    created_at: datetime
    updated_at: datetime | None = None
    video_expires_at: datetime
    metadata_expires_at: datetime
    file_size_bytes: int = Field(ge=0)
    video_metadata: TrafficVideoMetadata | None = None
    error_message: str | None = None
    processing_error: str | None = None
    camera_configuration: TrafficCameraConfiguration | None = None
    message: str


class TrafficMetadataResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    video_metadata: TrafficVideoMetadata
