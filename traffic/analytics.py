from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
import uuid

import cv2
import numpy as np

from traffic.detection import VEHICLE_CLASS_NAMES
from traffic.schemas import (
    TrafficCameraConfiguration,
    TrafficMetricsResponse,
    TrafficRecommendationResponse,
    TrafficVehicleTrack,
)

CONGESTION_LEVELS = ("low", "moderate", "high", "severe")
MIN_CLASSIFICATION_SAMPLES = 3
MIN_CLASSIFICATION_SECONDS = 2.0
SPEED_SMOOTH_WINDOW_SECONDS = 0.5
MAX_PLAUSIBLE_SPEED_KMH = 180.0

# Counting policy:
# - detections_this_frame: vehicle-class boxes returned by YOLO for this frame.
# - visible_tracks / active_tracked_vehicles: ByteTrack rows present on this frame.
# - unique_tracked_vehicles: distinct track IDs observed in the session. A vehicle
#   that stays visible for many frames increments this once.
# - line_crossing_counts: distinct track IDs that crossed a configured counting line.
#   Each track is counted once per line. These values are not interchangeable.


@dataclass
class _TrackMemory:
    track_id: int
    vehicle_class: str
    history: deque[tuple[float, float, float]] = field(default_factory=lambda: deque(maxlen=20))
    crossed_lines: set[str] = field(default_factory=set)
    last_seen: float = 0.0


class TrafficAnalytics:
    def __init__(
        self,
        *,
        session_id: str,
        source_type: str,
        model_name: str,
        camera: TrafficCameraConfiguration | None = None,
        stopped_speed_threshold_px_s: float = 4.0,
        track_ttl_seconds: float = 2.0,
    ) -> None:
        self.session_id = session_id
        self.source_type = source_type
        self.model_name = model_name
        self.camera = camera or TrafficCameraConfiguration(name="Unconfigured camera")
        self.stopped_speed_threshold_px_s = stopped_speed_threshold_px_s
        self.track_ttl_seconds = track_ttl_seconds
        self.tracks: dict[int, _TrackMemory] = {}
        self.seen_track_ids: set[int] = set()
        self.unique_classes: dict[int, str] = {}
        self.crossings: dict[str, deque[tuple[float, int]]] = defaultdict(deque)
        self.session_crossings: dict[str, set[int]] = defaultdict(set)
        self.session_crossing_classes: dict[str, set[int]] = defaultdict(set)
        self.session_crossings_by_line: dict[str, dict[str, set[int]]] = {
            line.line_id: {"inbound": set(), "outbound": set()}
            for line in self.camera.counting_lines
        }
        self.retired_crossed_lines: dict[int, set[str]] = {}
        self._latest_positions: dict[int, tuple[float, float]] = {}
        self._last_line_side: dict[tuple[int, str], tuple[float, float, float]] = {}
        self._sample_count = 0
        self.recent_metrics: deque[TrafficMetricsResponse] = deque(maxlen=12)

    def process(
        self,
        *,
        frame: np.ndarray,
        detections: Any,
        tracker_rows: np.ndarray,
        source_seconds: float,
        timestamp: datetime | None = None,
    ) -> TrafficMetricsResponse:
        self._expire_tracks(source_seconds)
        height, width = frame.shape[:2]
        now = timestamp or datetime.now(timezone.utc)
        active_tracks: list[dict[str, Any]] = []
        visible_counts: dict[str, int] = defaultdict(int)
        lane_counts: dict[str, int] = defaultdict(int)
        lane_queue_lengths: dict[str, int] = defaultdict(int)
        lane_direction_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        stopped_tracks: list[dict[str, Any]] = []
        speeds_kmh: list[float] = []
        seen_this_frame: set[int] = set()
        for row in tracker_rows:
            x1, y1, x2, y2 = (float(value) for value in row[:4])
            track_id = int(row[4])
            if track_id in seen_this_frame:
                continue
            seen_this_frame.add(track_id)
            confidence = float(row[5])
            class_id = int(row[6])
            vehicle_class = VEHICLE_CLASS_NAMES.get(class_id)
            if vehicle_class is None:
                continue
            center_x = (x1 + x2) / 2
            center_y = (y1 + y2) / 2
            memory = self.tracks.get(track_id)
            if memory is None:
                memory = _TrackMemory(track_id=track_id, vehicle_class=vehicle_class)
                retired = self.retired_crossed_lines.pop(track_id, None)
                if retired:
                    memory.crossed_lines = retired
                self.tracks[track_id] = memory
                self.seen_track_ids.add(track_id)
                self.unique_classes.setdefault(track_id, vehicle_class)
            memory.last_seen = source_seconds
            memory.history.append((source_seconds, center_x, center_y))
            speed_px_s = self._speed_px_s(memory)
            speed_kmh = None
            if speed_px_s is not None and self.camera.meters_per_pixel is not None:
                candidate_kmh = speed_px_s * self.camera.meters_per_pixel * 3.6
                if candidate_kmh <= MAX_PLAUSIBLE_SPEED_KMH:
                    speed_kmh = candidate_kmh
                    speeds_kmh.append(speed_kmh)
            lane_id = self._lane_for(center_x, center_y, width, height)
            direction = self._direction(memory)
            stopped = speed_px_s is not None and speed_px_s <= self.stopped_speed_threshold_px_s
            if lane_id is not None:
                lane_counts[lane_id] += 1
                lane_direction_counts[lane_id][direction] += 1
                if stopped:
                    lane_queue_lengths[lane_id] += 1
            self._record_line_crossings(memory, center_x, center_y, width, height, source_seconds)
            track = {
                "track_id": track_id,
                "vehicle_class": memory.vehicle_class,
                "confidence": min(max(confidence, 0.0), 1.0),
                "bbox_xyxy": (x1, y1, x2, y2),
                "direction": direction,
                "lane_id": lane_id,
                "stopped": stopped,
                "speed_kmh": speed_kmh,
            }
            active_tracks.append(track)
            visible_counts[memory.vehicle_class] += 1
            if stopped:
                stopped_tracks.append(track)

        if self.camera.lanes:
            for lane in self.camera.lanes:
                lane_counts.setdefault(lane.lane_id, 0)
                lane_queue_lengths.setdefault(lane.lane_id, 0)

        occupancy = self._lane_occupancy(frame, active_tracks)
        queue_length = (
            sum(lane_queue_lengths.values())
            if self.camera.lanes
            else None
        )
        lane_congestion = self._classify_lanes(
            source_seconds=source_seconds,
            occupancy=occupancy,
            lane_queue_lengths=lane_queue_lengths,
        )
        congestion, provisional, basis, indicators = self._classify(
            source_seconds=source_seconds,
            visible_tracks=len(active_tracks),
            occupancy=occupancy,
            queue_length=queue_length,
        )

        cutoff = source_seconds - 60.0
        for events in self.crossings.values():
            while events and events[0][0] < cutoff:
                events.popleft()
        flow_window_seconds = min(60.0, max(0.0, source_seconds))
        if self.camera.counting_lines and flow_window_seconds > 0:
            inbound = (
                len({track_id for _, track_id in self.crossings["inbound"]})
                * 60.0
                / flow_window_seconds
            )
            outbound = (
                len({track_id for _, track_id in self.crossings["outbound"]})
                * 60.0
                / flow_window_seconds
            )
        else:
            inbound = None
            outbound = None

        response = TrafficMetricsResponse(
            session_id=self.session_id,
            timestamp=now,
            source_type=self.source_type,
            detections_this_frame=len(detections),
            visible_tracks=len(active_tracks),
            active_tracked_vehicles=len(active_tracks),
            unique_tracked_vehicles=len(self.seen_track_ids),
            vehicle_counts_by_class=dict(self._unique_class_counts()),
            visible_counts_by_class=dict(visible_counts),
            lane_counts=dict(lane_counts) if self.camera.lanes else {},
            lane_direction_counts={
                lane_id: dict(directions) for lane_id, directions in lane_direction_counts.items()
            },
            lane_occupancy_percent=occupancy,
            lane_queue_lengths=dict(lane_queue_lengths) if self.camera.lanes else {},
            lane_congestion=lane_congestion,
            line_crossing_counts={
                direction: len(track_ids) for direction, track_ids in self.session_crossings.items()
            },
            line_crossings_by_class={
                vehicle_class: len(track_ids)
                for vehicle_class, track_ids in self.session_crossing_classes.items()
            },
            line_crossings_by_line={
                line_id: {
                    "inbound": len(dirs["inbound"]),
                    "outbound": len(dirs["outbound"]),
                }
                for line_id, dirs in self.session_crossings_by_line.items()
            },
            inbound_flow_per_minute=inbound,
            outbound_flow_per_minute=outbound,
            stopped_vehicles=len(stopped_tracks),
            queue_length_vehicles=queue_length,
            average_speed_kmh=float(np.mean(speeds_kmh)) if speeds_kmh else None,
            congestion=congestion,
            congestion_provisional=provisional,
            congestion_basis=basis,
            congestion_indicators=indicators,
            tracks=[TrafficVehicleTrack(**track) for track in active_tracks],
            model_name=self.model_name,
        )
        self._sample_count += 1
        self.recent_metrics.append(response)
        return response

    def _expire_tracks(self, source_seconds: float) -> None:
        expired = [
            track_id
            for track_id, memory in self.tracks.items()
            if source_seconds - memory.last_seen > self.track_ttl_seconds
        ]
        for track_id in expired:
            self.retired_crossed_lines[track_id] = set(self.tracks[track_id].crossed_lines)
            del self.tracks[track_id]
            self._latest_positions.pop(track_id, None)
            for key in [k for k in self._last_line_side if k[0] == track_id]:
                self._last_line_side.pop(key, None)

    def _unique_class_counts(self) -> dict[str, int]:
        counts: dict[str, int] = defaultdict(int)
        for vehicle_class in self.unique_classes.values():
            counts[vehicle_class] += 1
        return counts

    def _classify(
        self,
        *,
        source_seconds: float,
        visible_tracks: int,
        occupancy: dict[str, float],
        queue_length: int | None,
    ) -> tuple[str, bool, str, dict[str, int | float | str]]:
        peak_occupancy = max(occupancy.values()) if occupancy else None
        indicators: dict[str, int | float | str] = {
            "visible_tracks": visible_tracks,
            "samples": self._sample_count + 1,
            "source_seconds": round(source_seconds, 3),
        }
        if peak_occupancy is not None:
            indicators["peak_lane_occupancy_percent"] = round(peak_occupancy, 2)
        if queue_length is not None:
            indicators["queue_length_vehicles"] = queue_length
        if self._sample_count + 1 < MIN_CLASSIFICATION_SAMPLES or source_seconds < MIN_CLASSIFICATION_SECONDS:
            return (
                "insufficient_data",
                False,
                "Fewer than 3 analytics samples or 2 seconds of tracked video. Congestion classification is withheld.",
                indicators,
            )
        if self.camera.lanes and peak_occupancy is not None and queue_length is not None:
            occupancy_level = _band(
                peak_occupancy,
                self.camera.low_occupancy_percent,
                self.camera.moderate_occupancy_percent,
                self.camera.high_occupancy_percent,
            )
            queue_level = _band(
                float(queue_length),
                float(self.camera.low_max_vehicles),
                float(self.camera.moderate_max_vehicles),
                float(self.camera.high_max_vehicles),
            )
            level = _worse(occupancy_level, queue_level)
            indicators["occupancy_level"] = occupancy_level
            indicators["queue_level"] = queue_level
            basis = (
                "Heuristic classification from peak configured-lane occupancy "
                f"({peak_occupancy:.1f}%) and stopped vehicles inside those lanes ({queue_length}). "
                "Thresholds are operator-configured and are not a validated traffic standard."
            )
            return level, False, basis, indicators
        level = _band(
            float(visible_tracks),
            float(self.camera.low_max_vehicles),
            float(self.camera.moderate_max_vehicles),
            float(self.camera.high_max_vehicles),
        )
        indicators["provisional_visible_level"] = level
        basis = (
            "Provisional classification from currently visible tracked vehicles only. "
            "Lane occupancy and queue length are unavailable because lane geometry is not configured. "
            "A vehicle count by itself is not a congestion measurement."
        )
        return level, True, basis, indicators

    def _classify_lanes(
        self,
        *,
        source_seconds: float,
        occupancy: dict[str, float],
        lane_queue_lengths: dict[str, int],
    ) -> dict[str, str]:
        if not self.camera.lanes:
            return {}
        if self._sample_count + 1 < MIN_CLASSIFICATION_SAMPLES or source_seconds < MIN_CLASSIFICATION_SECONDS:
            return {lane.lane_id: "insufficient_data" for lane in self.camera.lanes}
        result: dict[str, str] = {}
        for lane in self.camera.lanes:
            occ = occupancy.get(lane.lane_id, 0.0)
            qlen = lane_queue_lengths.get(lane.lane_id, 0)
            occ_level = _band(
                occ,
                self.camera.low_occupancy_percent,
                self.camera.moderate_occupancy_percent,
                self.camera.high_occupancy_percent,
            )
            queue_level = _band(
                float(qlen),
                float(self.camera.low_max_vehicles),
                float(self.camera.moderate_max_vehicles),
                float(self.camera.high_max_vehicles),
            )
            result[lane.lane_id] = _worse(occ_level, queue_level)
        return result

    def _speed_px_s(self, memory: _TrackMemory) -> float | None:
        if len(memory.history) < 2:
            return None
        latest = memory.history[-1]
        anchor = memory.history[-2]
        if len(memory.history) >= 3:
            for candidate in memory.history:
                dt = latest[0] - candidate[0]
                if 0.0 < dt <= SPEED_SMOOTH_WINDOW_SECONDS:
                    anchor = candidate
                    break
        delta = latest[0] - anchor[0]
        if delta <= 0 or delta > self.track_ttl_seconds:
            return None
        return float(np.hypot(latest[1] - anchor[1], latest[2] - anchor[2]) / delta)

    @staticmethod
    def _direction(memory: _TrackMemory) -> str:
        if len(memory.history) < 2:
            return "unknown"
        previous = memory.history[-2]
        current = memory.history[-1]
        dx = current[1] - previous[1]
        dy = current[2] - previous[2]
        if abs(dx) < 1 and abs(dy) < 1:
            return "unknown"
        if abs(dx) >= abs(dy):
            return "right" if dx > 0 else "left"
        return "down" if dy > 0 else "up"

    def _lane_for(self, x: float, y: float, width: int, height: int) -> str | None:
        point = (float(x), float(y))
        for lane in self.camera.lanes:
            polygon = np.asarray(
                [[int(item.x * width), int(item.y * height)] for item in lane.polygon],
                dtype=np.int32,
            )
            if cv2.pointPolygonTest(polygon, point, False) >= 0:
                return lane.lane_id
        return None

    def _record_line_crossings(
        self,
        memory: _TrackMemory,
        x: float,
        y: float,
        width: int,
        height: int,
        source_seconds: float,
    ) -> None:
        prior = self._latest_positions.get(memory.track_id)
        self._latest_positions[memory.track_id] = (x, y)
        epsilon = 1e-9
        for line in self.camera.counting_lines:
            if line.line_id in memory.crossed_lines:
                continue
            start = (line.start.x * width, line.start.y * height)
            end = (line.end.x * width, line.end.y * height)
            after = self._side(start, end, (x, y))
            key = (memory.track_id, line.line_id)
            prev_nonzero = self._last_line_side.get(key)
            if prior is None:
                if abs(after) > epsilon:
                    self._last_line_side[key] = (x, y, after)
                continue
            if abs(after) <= epsilon:
                continue
            before_point = prior
            before_side = self._side(start, end, prior)
            if abs(before_side) <= epsilon and prev_nonzero is not None:
                before_point = (prev_nonzero[0], prev_nonzero[1])
                before_side = prev_nonzero[2]
            if before_side * after < 0 and self._segments_intersect(before_point, (x, y), start, end):
                positive = before_side < 0 < after
                direction = line.positive_direction if positive else (
                    "outbound" if line.positive_direction == "inbound" else "inbound"
                )
                self.crossings[direction].append((source_seconds, memory.track_id))
                self.session_crossings[direction].add(memory.track_id)
                self.session_crossing_classes[memory.vehicle_class].add(memory.track_id)
                self.session_crossings_by_line.setdefault(
                    line.line_id, {"inbound": set(), "outbound": set()}
                )[direction].add(memory.track_id)
                memory.crossed_lines.add(line.line_id)
            self._last_line_side[key] = (x, y, after)

    @staticmethod
    def _side(
        start: tuple[float, float],
        end: tuple[float, float],
        point: tuple[float, float],
    ) -> float:
        return (end[0] - start[0]) * (point[1] - start[1]) - (end[1] - start[1]) * (point[0] - start[0])

    @classmethod
    def _segments_intersect(
        cls,
        first_start: tuple[float, float],
        first_end: tuple[float, float],
        second_start: tuple[float, float],
        second_end: tuple[float, float],
    ) -> bool:
        epsilon = 1e-9
        first_side = cls._side(first_start, first_end, second_start)
        second_side = cls._side(first_start, first_end, second_end)
        third_side = cls._side(second_start, second_end, first_start)
        fourth_side = cls._side(second_start, second_end, first_end)
        return (
            first_side * second_side <= epsilon
            and third_side * fourth_side <= epsilon
            and max(min(first_start[0], first_end[0]), min(second_start[0], second_end[0]))
            <= min(max(first_start[0], first_end[0]), max(second_start[0], second_end[0]))
            and max(min(first_start[1], first_end[1]), min(second_start[1], second_end[1]))
            <= min(max(first_start[1], first_end[1]), max(second_start[1], second_end[1]))
        )

    def _lane_occupancy(
        self,
        frame: np.ndarray,
        tracks: list[dict[str, Any]],
    ) -> dict[str, float]:
        if not self.camera.lanes:
            return {}
        height, width = frame.shape[:2]
        vehicle_mask = np.zeros((height, width), dtype=np.uint8)
        for track in tracks:
            x1, y1, x2, y2 = (int(value) for value in track["bbox_xyxy"])
            cv2.rectangle(
                vehicle_mask,
                (max(0, x1), max(0, y1)),
                (min(width - 1, x2), min(height - 1, y2)),
                255,
                thickness=-1,
            )
        occupancy: dict[str, float] = {}
        for lane in self.camera.lanes:
            polygon = np.asarray(
                [[int(item.x * width), int(item.y * height)] for item in lane.polygon],
                dtype=np.int32,
            )
            lane_mask = np.zeros((height, width), dtype=np.uint8)
            cv2.fillPoly(lane_mask, [polygon], 255)
            lane_area = int(cv2.countNonZero(lane_mask))
            if lane_area == 0:
                occupancy[lane.lane_id] = 0.0
                continue
            occupied = cv2.countNonZero(cv2.bitwise_and(vehicle_mask, lane_mask))
            occupancy[lane.lane_id] = round(occupied / lane_area * 100.0, 2)
        return occupancy


def _band(value: float, low: float, moderate: float, high: float) -> str:
    if value <= low:
        return "low"
    if value <= moderate:
        return "moderate"
    if value <= high:
        return "high"
    return "severe"


def _worse(left: str, right: str) -> str:
    return left if CONGESTION_LEVELS.index(left) >= CONGESTION_LEVELS.index(right) else right


def _recommendation(
    metrics: TrafficMetricsResponse,
    camera: TrafficCameraConfiguration,
    *,
    rule_key: str,
    reason: str,
    action: str,
    severity: str,
    evidence_level: str,
    supporting: dict[str, int | float | str],
    lane_id: str | None = None,
) -> TrafficRecommendationResponse:
    return TrafficRecommendationResponse(
        recommendation_id=uuid.uuid4().hex,
        session_id=metrics.session_id,
        rule_key=rule_key,
        timestamp=metrics.timestamp,
        reason=reason,
        supporting_metric=supporting,
        severity=severity,  # type: ignore[arg-type]
        suggested_action=action,
        evidence_level=evidence_level,  # type: ignore[arg-type]
        status="pending",
        camera_name=camera.name,
        junction_name=camera.junction_name,
        lane_id=lane_id,
    )


def build_recommendations(
    metrics: TrafficMetricsResponse,
    camera: TrafficCameraConfiguration,
    history: list[TrafficMetricsResponse] | None = None,
) -> list[TrafficRecommendationResponse]:
    """Advisory rules. They never actuate signals. Missing measurements produce no recommendation."""
    samples = history or [metrics]
    recommendations: list[TrafficRecommendationResponse] = []
    peak_occupancy = max(metrics.lane_occupancy_percent.values()) if metrics.lane_occupancy_percent else None
    context = {
        "camera": camera.name,
        "junction": camera.junction_name or "unspecified",
        "congestion": metrics.congestion,
    }

    if camera.lanes and peak_occupancy is not None and peak_occupancy >= camera.high_occupancy_percent:
        sustained = 0
        for item in samples:
            if item.lane_occupancy_percent and max(item.lane_occupancy_percent.values()) >= camera.high_occupancy_percent:
                sustained += 1
        if sustained >= 2:
            recommendations.append(
                _recommendation(
                    metrics,
                    camera,
                    rule_key="high_concentration",
                    reason="High traffic concentration detected. Monitor this junction and consider deploying traffic personnel.",
                    action="Review the junction. This recommendation does not change any signal.",
                    severity="high",
                    evidence_level="high" if sustained >= 3 else "medium",
                    supporting={
                        **context,
                        "peak_lane_occupancy_percent": round(peak_occupancy, 2),
                        "sustained_samples": sustained,
                        "threshold_percent": camera.high_occupancy_percent,
                    },
                )
            )

    if len(camera.lanes) >= 2 and metrics.lane_counts:
        ranked = sorted(metrics.lane_counts.items(), key=lambda item: item[1], reverse=True)
        busiest_lane, busiest = ranked[0]
        second = ranked[1][1]
        if busiest >= camera.moderate_max_vehicles and busiest > second and busiest >= max(1, second) * 2:
            recommendations.append(
                _recommendation(
                    metrics,
                    camera,
                    rule_key="uneven_lanes",
                    reason="Uneven lane distribution detected. Review lane management at this junction.",
                    action="Compare the configured lanes. This recommendation does not reassign traffic.",
                    severity="medium",
                    evidence_level="medium",
                    supporting={
                        **context,
                        "busiest_lane": busiest_lane,
                        "busiest_count": busiest,
                        "comparison_count": second,
                    },
                    lane_id=busiest_lane,
                )
            )

    queues = [item.queue_length_vehicles for item in samples if item.queue_length_vehicles is not None]
    if len(queues) >= 3 and queues[-1] is not None and queues[-1] > queues[-2] > queues[-3] and queues[-1] >= camera.low_max_vehicles:
        recommendations.append(
            _recommendation(
                metrics,
                camera,
                rule_key="increasing_queue",
                reason="Queue length is increasing. Consider manual traffic management.",
                action="Check the junction in person or on the authorized camera. No signal is changed automatically.",
                severity="high",
                evidence_level="medium",
                supporting={
                    **context,
                    "queue_previous": int(queues[-3]),
                    "queue_middle": int(queues[-2]),
                    "queue_latest": int(queues[-1]),
                },
            )
        )

    flows: list[float] = []
    for item in samples:
        if item.inbound_flow_per_minute is None or item.outbound_flow_per_minute is None:
            continue
        flows.append(item.inbound_flow_per_minute + item.outbound_flow_per_minute)
    occupancy_remains_high = peak_occupancy is not None and peak_occupancy >= camera.moderate_occupancy_percent
    queue_remains_high = (
        metrics.queue_length_vehicles is not None
        and metrics.queue_length_vehicles >= camera.moderate_max_vehicles
    )
    flow_dropped = len(flows) >= 3 and flows[-1] < flows[-2] < flows[-3]
    if flow_dropped and (occupancy_remains_high or queue_remains_high):
        recommendations.append(
            _recommendation(
                metrics,
                camera,
                rule_key="reduced_flow",
                reason="Possible traffic blockage detected. Verify the road conditions.",
                action="Verify the roadway. This recommendation does not close or open a lane.",
                severity="high",
                evidence_level="high",
                supporting={
                    **context,
                    "flow_previous": round(flows[-3], 2),
                    "flow_middle": round(flows[-2], 2),
                    "flow_latest": round(flows[-1], 2),
                    "peak_lane_occupancy_percent": round(peak_occupancy or 0, 2),
                    "queue_length_vehicles": int(metrics.queue_length_vehicles or 0),
                },
            )
        )

    severe_indicators: list[str] = []
    if peak_occupancy is not None and peak_occupancy >= camera.high_occupancy_percent:
        severe_indicators.append("occupancy")
    if metrics.queue_length_vehicles is not None and metrics.queue_length_vehicles >= camera.high_max_vehicles:
        severe_indicators.append("queue")
    if flow_dropped and (occupancy_remains_high or queue_remains_high):
        severe_indicators.append("flow")
    if metrics.congestion == "severe" and not metrics.congestion_provisional and len(severe_indicators) >= 2:
        recommendations.append(
            _recommendation(
                metrics,
                camera,
                rule_key="severe_congestion",
                reason="Severe congestion indicators detected. Escalate to the traffic operator for review.",
                action="Escalate for operator review. Signals are not controlled by this system.",
                severity="critical",
                evidence_level="high",
                supporting={**context, "indicators": ",".join(severe_indicators)},
            )
        )

    stopped_threshold = max(1, camera.low_max_vehicles)
    sustained_stopped = sum(
        1
        for item in samples
        if (
            item.queue_length_vehicles is not None
            and item.queue_length_vehicles >= stopped_threshold
        )
        or (item.queue_length_vehicles is None and item.stopped_vehicles >= stopped_threshold)
    )
    if (
        len(samples) >= 3
        and sustained_stopped >= 3
        and metrics.stopped_vehicles >= stopped_threshold
    ):
        recommendations.append(
            _recommendation(
                metrics,
                camera,
                rule_key="persistent_stopped_vehicles",
                reason="Persistent stopped vehicles detected. Investigate possible obstruction or idling.",
                action="Inspect the monitored area visually. This recommendation does not dispatch or control signals.",
                severity="medium",
                evidence_level="medium",
                supporting={
                    **context,
                    "stopped_vehicles": metrics.stopped_vehicles,
                    "sustained_samples": sustained_stopped,
                    "threshold_vehicles": stopped_threshold,
                },
            )
        )

    if camera.counting_lines and metrics.inbound_flow_per_minute is not None:
        inbound_threshold = max(1.0, float(camera.high_max_vehicles))
        sustained_inbound = sum(
            1
            for item in samples
            if item.inbound_flow_per_minute is not None
            and item.inbound_flow_per_minute >= inbound_threshold
        )
        out_flow = metrics.outbound_flow_per_minute
        imbalanced = out_flow is None or metrics.inbound_flow_per_minute > out_flow * 1.25
        if sustained_inbound >= 2 and imbalanced and metrics.inbound_flow_per_minute >= inbound_threshold:
            recommendations.append(
                _recommendation(
                    metrics,
                    camera,
                    rule_key="high_inbound_flow",
                    reason="Sustained high inbound traffic flow detected. Consider operator review for diversion.",
                    action="Review upstream approach flow. No signal or route is modified automatically.",
                    severity="medium",
                    evidence_level="medium",
                    supporting={
                        **context,
                        "inbound_flow_per_minute": round(metrics.inbound_flow_per_minute, 2),
                        "outbound_flow_per_minute": round(out_flow, 2) if out_flow is not None else "unavailable",
                        "sustained_samples": sustained_inbound,
                        "threshold_per_minute": inbound_threshold,
                    },
                )
            )
    return recommendations
