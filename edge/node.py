"""
UrjaSetu Edge Node Runtime (Phase 2).
Long-running autonomous edge agent configured by node_id from config/platform.yaml.
- Subscribes to local MQTT sensor topics
- Maintains per-device sliding windows and extracts domain features
- Runs local ONNX Runtime INT8 inference
- Enforces zero raw-telemetry leakage on outbound topics
- Buffers derived outputs & model updates in local SQLite during uplink partitions
- Enforces & logs soft Raspberry Pi 4 CPU/memory budgets outside Docker
"""

from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import signal
import threading
import time
from typing import Any, Callable, Literal, Protocol
import numpy as np
import paho.mqtt.client as mqtt
import psutil

from sensors.config import PlatformConfig, load_platform_config
from sensors.schemas import PartitionCommand, SensorReading, Vertical

from .buffer import LocalSQLiteBuffer
from .energy_raw import (
    DecodedEnergyRawV1,
    decode_energy_raw_v1,
    energy_raw_v1_subscription_topic,
    is_energy_raw_v1_topic,
)
from .features import (
    CIVIC_FEATURE_DIM,
    ENERGY_FEATURE_DIM,
    ExtractedFeatures,
    INDUSTRIAL_FEATURE_DIM,
    extract_civic_features,
    extract_energy_features,
    extract_industrial_features,
    extract_simulated_industrial_features,
)
from .industrial_raw import (
    DecodedIndustrialRawV2,
    INDUSTRIAL_RAW_METADATA_KEY,
    RAW_BLOCK_DEDUP_CACHE_SIZE,
    decode_industrial_raw_v2,
    industrial_raw_v2_subscription_topic,
    is_industrial_raw_v2_topic,
)
from .inference import (
    InferenceEngine,
    ModelNotFoundError,
    OnnxInferenceEngine,
    load_vertical_engine,
)
from .schemas import (
    EdgeOutput,
    ModelAvailableManifest,
    ModelUpdatePayload,
    NodeHeartbeat,
    assert_no_raw_fields,
    build_edge_output_topic,
    build_heartbeat_topic,
    build_model_update_topic,
)

logger = logging.getLogger("urjasetu.edge")

# Allow delayed MQTT blocks to fill sequence holes before counting dropout.
RAW_SEQUENCE_REORDER_GRACE_SECONDS = 2.5


def _monotonic_seconds() -> float:
    return time.monotonic()


@dataclass
class _IndustrialSequenceSession:
    session_epoch: int
    high_water_sequence: int
    capture_time_us: int
    pending_gaps: list[tuple[int, int, float]]
    closed_at: float | None = None


@dataclass(frozen=True)
class IndustrialIngestionReceipt:
    """Receipt for a validated observation stored without inference."""

    observation_id: str
    stored: bool
    inference_status: Literal["unavailable"] = "unavailable"


@dataclass(frozen=True)
class EnergyRawV1IngestionReceipt:
    """Receipt for a validated Energy hardware observation stored locally."""

    observation_id: str
    stored: bool


class UplinkTransport(Protocol):
    """Abstraction for uplink publishing to control plane / broker."""

    def is_available(self) -> bool: ...

    def send(self, topic: str, payload_json: str) -> bool: ...


class MqttUplinkTransport:
    """MQTT-backed uplink transport that respects simulated network partition state."""

    def __init__(self, client: mqtt.Client, qos: int = 1) -> None:
        self._client = client
        self._qos = qos
        self._connected = True
        self._partitioned = False

    def set_connected(self, connected: bool) -> None:
        self._connected = connected

    def set_partitioned(self, partitioned: bool) -> None:
        self._partitioned = partitioned

    def is_available(self) -> bool:
        return self._connected and not self._partitioned

    def send(self, topic: str, payload_json: str) -> bool:
        if not self.is_available():
            return False
        info = self._client.publish(topic, payload_json, qos=self._qos)
        return info.rc == mqtt.MQTT_ERR_SUCCESS


def resolve_node_subscription(
    node_id: str,
    config: PlatformConfig,
    vertical_override: Vertical | None = None,
) -> tuple[Vertical, str]:
    """Resolve vertical and inbound MQTT telemetry topic for any configured node_id."""
    prefix = config.mqtt.topic_prefix

    if vertical_override == "energy" or node_id in config.verticals.energy.nodes:
        return "energy", config.edge.subscribe_topic_template.format(
            prefix=prefix, vertical="energy", node_id=node_id
        )

    if vertical_override == "industrial" or node_id in config.verticals.industrial.factories:
        return "industrial", config.edge.subscribe_topic_template.format(
            prefix=prefix, vertical="industrial", node_id=node_id
        )

    civic_cfg = config.verticals.civic
    if node_id == civic_cfg.node_id or vertical_override == "civic" and not node_id.startswith(("JNC-", "STR-", "WTR-")):
        return "civic", config.edge.subscribe_topic_template.format(
            prefix=prefix, vertical="civic", node_id=civic_cfg.node_id
        )

    civic_devices = {
        d.device_id for d in (civic_cfg.junctions + civic_cfg.streetlights + civic_cfg.water_tanks)
    }
    if node_id in civic_devices or vertical_override == "civic":
        return "civic", f"{prefix}/civic/{civic_cfg.node_id}/{node_id}/telemetry"

    raise ValueError(f"Unknown edge node_id '{node_id}' in config/platform.yaml")


def apply_soft_resource_budget(config: PlatformConfig) -> dict[str, Any]:
    """Enforce and report soft Raspberry Pi 4 CPU/memory budget for non-Docker runs."""
    budget = config.edge.resource_budget
    threads = str(budget.soft_cpu_threads)
    os.environ.setdefault("OMP_NUM_THREADS", threads)
    os.environ.setdefault("OPENBLAS_NUM_THREADS", threads)
    os.environ.setdefault("MKL_NUM_THREADS", threads)

    proc = psutil.Process()
    rss_mb = proc.memory_info().rss / (1024.0 * 1024.0)
    within_budget = rss_mb <= float(budget.mem_limit_mb)
    status = {
        "profile": budget.profile_name,
        "cpus_budget": budget.cpus,
        "mem_limit_mb": budget.mem_limit_mb,
        "current_rss_mb": round(rss_mb, 2),
        "soft_cpu_threads": budget.soft_cpu_threads,
        "within_budget": within_budget,
    }
    logger.info(
        "[RESOURCE-BUDGET] profile=%s cpus=%.1f mem=%.1f/%dMB threads=%d ok=%s",
        budget.profile_name,
        budget.cpus,
        rss_mb,
        budget.mem_limit_mb,
        budget.soft_cpu_threads,
        within_budget,
    )
    return status


class EdgeNodeAgent:
    """Autonomous edge inference and resilient buffering agent for one node_id."""

    def __init__(
        self,
        node_id: str,
        *,
        config: PlatformConfig | None = None,
        vertical_override: Vertical | None = None,
        engine: InferenceEngine | None = None,
        buffer: LocalSQLiteBuffer | None = None,
        uplink: UplinkTransport | None = None,
        on_local_alert: Callable[[EdgeOutput], None] | None = None,
    ) -> None:
        self.config = config or load_platform_config()
        self.node_id = node_id
        self.vertical, self.subscribe_topic = resolve_node_subscription(
            node_id, self.config, vertical_override=vertical_override
        )
        self.resource_status = apply_soft_resource_budget(self.config)
        db_path = Path(self.config.edge.sqlite_dir) / f"{self.node_id}.db"
        self.buffer = buffer if buffer is not None else LocalSQLiteBuffer(db_path)
        self._owns_buffer = buffer is None
        startup_completed = False
        try:
            try:
                self.engine = (
                    engine
                    if engine is not None
                    else load_vertical_engine(self.vertical, config=self.config)
                )
            except ModelNotFoundError:
                if self.vertical != "industrial":
                    raise
                self.engine = None
                logger.warning(
                    "Industrial model is missing for node=%s; starting in ingestion-only mode",
                    self.node_id,
                )
            startup_completed = True
        finally:
            if not startup_completed and self._owns_buffer:
                self.buffer.close()

        self.uplink = uplink
        self._on_local_alert = on_local_alert

        self._windows: dict[str, deque[SensorReading]] = {}
        self._seen_raw_block_ids: set[tuple[str, str, int, int, bytes]] = set()
        self._seen_raw_block_order: deque[tuple[str, str, int, int, bytes]] = deque()
        self._raw_sequence_lock = threading.RLock()
        self._raw_sequence_sessions: dict[
            tuple[str, str], _IndustrialSequenceSession
        ] = {}
        self._industrial_gap_windows: dict[
            tuple[str, str], deque[SensorReading]
        ] = {}
        self._raw_active_boot_ids: dict[str, str] = {}
        self._raw_session_epochs: dict[str, int] = {}
        self._latencies_ms: deque[float] = deque(maxlen=200)
        self._seq_counter = 0
        self._last_fl_round = 0
        self._partitioned = False
        self._engine_lock = threading.Lock()
        self.local_alerts: list[EdgeOutput] = []

        self._proc = psutil.Process()
        self._proc.cpu_percent(interval=None)  # prime cpu_percent

    def _window_size(self) -> int:
        ecfg = self.config.edge
        if self.vertical == "energy":
            return ecfg.energy_window_size
        if self.vertical == "industrial":
            return ecfg.industrial_window_size
        return ecfg.civic_window_size

    def _threshold(self) -> float:
        th = self.config.edge.thresholds
        if self.vertical == "energy":
            return th.energy_anomaly_score
        if self.vertical == "industrial":
            return th.industrial_anomaly_score
        return th.civic_anomaly_score

    def _extract(self, window: deque[SensorReading]) -> ExtractedFeatures:
        if self.vertical == "energy":
            return extract_energy_features(window, window_size=self._window_size())
        if self.vertical == "industrial":
            if window and all(reading.is_simulated for reading in window):
                return extract_simulated_industrial_features(window)
            return extract_industrial_features(window)
        tp = self.config.verticals.civic.traffic_params
        sp = self.config.verticals.civic.streetlight_params
        wp = self.config.verticals.civic.water_params
        return extract_civic_features(
            window,
            free_flow_speed_kmph=tp.free_flow_speed_kmph,
            nominal_power_kw=sp.nominal_power_kw,
            nominal_pressure_bar=wp.nominal_pressure_bar,
        )

    def set_partitioned(self, partitioned: bool) -> None:
        self._partitioned = partitioned
        if isinstance(self.uplink, MqttUplinkTransport):
            self.uplink.set_partitioned(partitioned)
        logger.warning(
            "[PARTITION] node=%s partitioned=%s pending_buffer=%d",
            self.node_id,
            partitioned,
            self.buffer.pending_count(),
        )

    def is_uplink_online(self) -> bool:
        if self._partitioned:
            return False
        if self.uplink is None:
            return False
        return self.uplink.is_available()

    def _make_idempotency_key(self, kind: str, device_id: str, ts_iso: str, seq: int) -> str:
        raw = f"{self.node_id}:{kind}:{device_id}:{ts_iso}:{seq}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def process_reading(self, reading: SensorReading) -> EdgeOutput:
        """
        Ingest raw SensorReading locally, run window feature extraction + ONNX inference,
        fire local alert if threshold breached, and store-and-forward ONLY derived EdgeOutput.
        """
        if self.engine is None:
            raise RuntimeError(
                "Inference is unavailable; only validated Industrial raw-v2 observations "
                "can be ingested"
            )
        self._seq_counter += 1
        window_key = reading.device_id
        raw_metadata = reading.metadata.get(INDUSTRIAL_RAW_METADATA_KEY)
        if self.vertical == "industrial" and isinstance(raw_metadata, dict):
            session_epoch = raw_metadata.get(
                "session_epoch",
                raw_metadata.get("boot_id", "unknown"),
            )
            window_key = (
                f"{reading.device_id}:industrial.raw.v2:{session_epoch}"
            )
        win = self._windows.setdefault(window_key, deque(maxlen=self._window_size()))
        win.append(reading)

        feats = self._extract(win)
        with self._engine_lock:
            score, latency_ms = self.engine.predict_proba(feats.vector)
            active_model_version = self.engine.model_version
        self._latencies_ms.append(latency_ms)

        is_dropout = reading.quality_flag == "sensor_dropout" or feats.dropout_fraction > 0.25
        threshold = self._threshold()
        alert_triggered = bool(score >= threshold or is_dropout)

        # Persist extracted local feature vector + self-labeled sample in SQLite for Flower FL
        local_label = 1.0 if (reading.fault_active is not None or is_dropout) else 0.0
        self.buffer.record_training_sample(feats.vector, local_label)

        if score >= 0.80 or is_dropout:
            severity = "critical"
        elif alert_triggered:
            severity = "warning"
        else:
            severity = "normal"

        health_score = float(np.clip((1.0 - score) * 100.0, 0.0, 100.0))
        idem_key = self._make_idempotency_key(
            "edge_output", reading.device_id, reading.ts.isoformat(), self._seq_counter
        )

        output = EdgeOutput(
            schema_version=self.config.platform.schema_version,
            idempotency_key=idem_key,
            node_id=self.node_id,
            vertical=self.vertical,
            device_id=reading.device_id,
            ts=reading.ts,
            anomaly_score=round(score, 5),
            alert_triggered=alert_triggered,
            severity=severity,  # type: ignore[arg-type]
            health_score=round(health_score, 2),
            inference_latency_ms=round(latency_ms, 4),
            model_version=active_model_version,
            window_samples=feats.window_samples,
            quality_status=reading.quality_flag,
            alert_reason=feats.diagnostic_hint or ("threshold_exceeded" if alert_triggered else None),
            is_simulated=reading.is_simulated,
        )

        # Privacy enforcement: verify zero raw-reading fields exist in outbound JSON
        payload_dict = output.model_dump(mode="json")
        assert_no_raw_fields(payload_dict)

        if alert_triggered:
            self.local_alerts.append(output)
            if self._on_local_alert is not None:
                self._on_local_alert(output)
            logger.info(
                "[LOCAL-ALERT] node=%s device=%s score=%.3f severity=%s reason=%s",
                self.node_id,
                reading.device_id,
                output.anomaly_score,
                output.severity,
                output.alert_reason,
            )

        out_topic = build_edge_output_topic(
            self.vertical, self.node_id, prefix=self.config.mqtt.topic_prefix
        )
        self.buffer.enqueue(
            idempotency_key=output.idempotency_key,
            event_type="edge_output",
            topic=out_topic,
            payload_json=json.dumps(payload_dict),
        )
        self.flush_uplink()
        return output

    def process_industrial_raw_v2(
        self,
        topic: str,
        payload: bytes | bytearray,
        *,
        received_at: datetime | None = None,
    ) -> EdgeOutput | IndustrialIngestionReceipt | None:
        """Decode, deduplicate, and infer or store one Industrial ESP32 raw-v2 block."""
        if self.vertical != "industrial":
            raise ValueError("Industrial raw-v2 messages require an Industrial edge node")

        decoded = decode_industrial_raw_v2(
            topic,
            payload,
            topic_prefix=self.config.mqtt.topic_prefix,
            expected_node_id=self.node_id,
            received_at=received_at,
        )
        with self._raw_sequence_lock:
            return self._process_decoded_industrial_raw_v2(decoded, payload)

    def process_energy_raw_v1(
        self,
        topic: str,
        payload: bytes | bytearray,
        *,
        received_at: datetime | None = None,
    ) -> EnergyRawV1IngestionReceipt:
        """Validate and persist an Energy INA219 observation without inference."""
        if self.vertical != "energy":
            raise ValueError("Energy raw-v1 messages require an Energy edge node")
        decoded: DecodedEnergyRawV1 = decode_energy_raw_v1(
            topic,
            payload,
            topic_prefix=self.config.mqtt.topic_prefix,
            expected_node_id=self.node_id,
        )
        observation_id, stored = self.buffer.record_energy_raw_v1_observation(
            decoded,
            received_at=received_at,
        )
        return EnergyRawV1IngestionReceipt(
            observation_id=observation_id,
            stored=stored,
        )

    def _process_decoded_industrial_raw_v2(
        self,
        decoded: DecodedIndustrialRawV2,
        payload: bytes | bytearray,
    ) -> EdgeOutput | IndustrialIngestionReceipt | None:
        raw_metadata = decoded.reading.metadata[INDUSTRIAL_RAW_METADATA_KEY]
        capture_time_us = int(raw_metadata["capture_start_mono_us_est"])
        payload_digest = hashlib.sha256(bytes(payload)).digest()
        key = (
            decoded.reading.device_id,
            decoded.boot_id,
            decoded.block_seq,
            capture_time_us,
            payload_digest,
        )
        if key in self._seen_raw_block_ids:
            logger.info(
                "Ignoring identical retransmission of Industrial raw-v2 block node=%s device=%s "
                "boot=%s sequence=%d",
                self.node_id,
                decoded.reading.device_id,
                decoded.boot_id,
                decoded.block_seq,
            )
            return None

        device_id = decoded.reading.device_id
        if self.buffer.has_industrial_observation(
            self.node_id, device_id, decoded.boot_id, decoded.block_seq
        ):
            self._remember_raw_block_id(key)
            if self.engine is None:
                return IndustrialIngestionReceipt(
                    observation_id=self.buffer.industrial_observation_id(
                        self.node_id, device_id, decoded.boot_id, decoded.block_seq
                    ),
                    stored=False,
                )
            logger.info(
                "Skipping previously buffered Industrial observation without replay "
                "node=%s device=%s boot=%s sequence=%d",
                self.node_id,
                device_id,
                decoded.boot_id,
                decoded.block_seq,
            )
            return None

        session_key = (device_id, decoded.boot_id)
        arrival_monotonic = _monotonic_seconds()
        boot_status, persisted_active_boot = (
            self.buffer.classify_industrial_boot_id(device_id, decoded.boot_id)
        )
        sequence_reset = False
        active_boot_id = self._raw_active_boot_ids.get(device_id)
        session = self._raw_sequence_sessions.get(session_key)

        if boot_status == "retired":
            if session is None or session.closed_at is None:
                self._remember_raw_block_id(key)
                return None
        elif active_boot_id is None:
            sequence_reset = (
                boot_status == "new" and persisted_active_boot is not None
            )
            session_epoch = 0
            self._raw_active_boot_ids[device_id] = decoded.boot_id
            self._raw_session_epochs[device_id] = session_epoch
            if session is None:
                session = _IndustrialSequenceSession(
                    session_epoch,
                    decoded.block_seq - 1,
                    capture_time_us,
                    [],
                )
                self._raw_sequence_sessions[session_key] = session
        elif active_boot_id != decoded.boot_id:
            previous_session = self._raw_sequence_sessions.get(
                (device_id, active_boot_id)
            )
            if previous_session is not None:
                previous_session.closed_at = arrival_monotonic
            session_epoch = self._raw_session_epochs.get(device_id, 0) + 1
            sequence_reset = True
            self._raw_active_boot_ids[device_id] = decoded.boot_id
            self._raw_session_epochs[device_id] = session_epoch
            session = _IndustrialSequenceSession(
                session_epoch,
                decoded.block_seq - 1,
                capture_time_us,
                [],
            )
            self._raw_sequence_sessions[session_key] = session
        else:
            if session is None:
                session = _IndustrialSequenceSession(
                    self._raw_session_epochs.get(device_id, 0),
                    decoded.block_seq - 1,
                    capture_time_us,
                    [],
                )
                self._raw_sequence_sessions[session_key] = session

        finalized_gaps = self._flush_expired_industrial_sequence_gaps_locked(
            arrival_monotonic
        )
        session = self._raw_sequence_sessions.get(session_key)
        if session is None:
            self._remember_raw_block_id(key)
            return None
        if boot_status == "retired" and (
            session.closed_at is None
            or arrival_monotonic
            >= session.closed_at + RAW_SEQUENCE_REORDER_GRACE_SECONDS
        ):
            self._remember_raw_block_id(key)
            return None

        if decoded.block_seq <= session.high_water_sequence:
            if not self._consume_pending_sequence_gap(
                session.pending_gaps, decoded.block_seq
            ):
                logger.info(
                    "Ignoring already-seen/out-of-window Industrial block "
                    "node=%s device=%s boot=%s sequence=%d",
                    self.node_id,
                    device_id,
                    decoded.boot_id,
                    decoded.block_seq,
                )
                self._remember_raw_block_id(key)
                return None
        else:
            if decoded.block_seq > session.high_water_sequence + 1:
                session.pending_gaps.append(
                    (
                        session.high_water_sequence + 1,
                        decoded.block_seq - 1,
                        arrival_monotonic,
                    )
                )
            session.high_water_sequence = decoded.block_seq
            session.capture_time_us = capture_time_us

        raw_metadata["sequence_gap_before"] = 0
        raw_metadata["sequence_reset_detected"] = sequence_reset
        raw_metadata["session_epoch"] = session.session_epoch
        if finalized_gaps.get(session_key, 0):
            decoded.reading.quality_flag = "sensor_dropout"

        if self.engine is None:
            window_key = f"{device_id}:industrial.raw.v2:{session.session_epoch}"
            window = self._windows.setdefault(
                window_key, deque(maxlen=self._window_size())
            )
            window.append(decoded.reading)
            features = self._extract(window)
            quality_metadata: dict[str, object] = {
                "quality_flag": decoded.reading.quality_flag,
                "temperature_valid": raw_metadata["temperature_valid"],
                "temperature_age_ms": raw_metadata["temperature_age_ms"],
                "rpm_valid": raw_metadata["rpm_valid"],
                "rpm_age_ms": raw_metadata["rpm_age_ms"],
                "sequence_gap_before": raw_metadata["sequence_gap_before"],
                "sequence_reset_detected": raw_metadata["sequence_reset_detected"],
                "accel_calibration_valid": raw_metadata["accel_calibration_valid"],
                "sample_rate_hz": raw_metadata["sample_rate_hz"],
                "sample_count": raw_metadata["sample_count"],
                "fifo_overflow_total": raw_metadata["fifo_overflow_total"],
                "fifo_read_failures_total": raw_metadata["fifo_read_failures_total"],
                "dropped_samples_total": raw_metadata["dropped_samples_total"],
                "dropped_blocks_total": raw_metadata["dropped_blocks_total"],
                "publish_failures_total": raw_metadata["publish_failures_total"],
            }
            observation_id, stored = self.buffer.record_industrial_observation(
                node_id=self.node_id,
                device_id=device_id,
                boot_id=decoded.boot_id,
                block_seq=decoded.block_seq,
                received_at=decoded.reading.ts.isoformat(),
                capture_start_mono_us_est=capture_time_us,
                features=features.vector,
                quality_metadata=quality_metadata,
            )
            self._remember_raw_block_id(key)
            return IndustrialIngestionReceipt(
                observation_id=observation_id,
                stored=stored,
            )

        output = self.process_reading(decoded.reading)
        self._remember_raw_block_id(key)
        return output

    def flush_expired_industrial_sequence_gaps(
        self, *, now_monotonic: float | None = None
    ) -> int:
        """Finalize expired sequence holes, including when no telemetry arrives."""
        with self._raw_sequence_lock:
            now = (
                _monotonic_seconds()
                if now_monotonic is None
                else now_monotonic
            )
            finalized = self._flush_expired_industrial_sequence_gaps_locked(now)
            return sum(finalized.values())

    def _flush_expired_industrial_sequence_gaps_locked(
        self, now_monotonic: float
    ) -> dict[tuple[str, str], int]:
        finalized: dict[tuple[str, str], int] = {}
        for session_key, session in list(self._raw_sequence_sessions.items()):
            expired_count = 0
            retained: list[tuple[int, int, float]] = []
            deadline = (
                session.closed_at + RAW_SEQUENCE_REORDER_GRACE_SECONDS
                if session.closed_at is not None
                else None
            )
            for first, last, detected_at in session.pending_gaps:
                gap_deadline = (
                    deadline
                    if deadline is not None
                    else detected_at + RAW_SEQUENCE_REORDER_GRACE_SECONDS
                )
                if now_monotonic >= gap_deadline:
                    expired_count += last - first + 1
                else:
                    retained.append((first, last, detected_at))
            session.pending_gaps[:] = retained
            if expired_count:
                finalized[session_key] = expired_count
                window_key = (
                    f"{session_key[0]}:industrial.raw.v2:{session.session_epoch}"
                )
                window = self._windows.get(window_key)
                if window is None:
                    window = self._industrial_gap_windows.get(session_key)
                if window:
                    last_reading = window[-1]
                    last_metadata = last_reading.metadata.get(
                        INDUSTRIAL_RAW_METADATA_KEY
                    )
                    if isinstance(last_metadata, dict):
                        current_gap_count = last_metadata.get(
                            "sequence_gap_before", 0
                        )
                        if type(current_gap_count) is not int or current_gap_count < 0:
                            current_gap_count = 0
                        last_metadata["sequence_gap_before"] = (
                            current_gap_count + expired_count
                        )
                        last_reading.quality_flag = "sensor_dropout"
                        block_seq = last_metadata.get("block_seq")
                        persist_quality = (
                            self.engine is None
                            or session_key in self._industrial_gap_windows
                        )
                        if (
                            persist_quality
                            and isinstance(block_seq, int)
                            and not isinstance(block_seq, bool)
                        ):
                            self.buffer.add_industrial_sequence_gap(
                                node_id=self.node_id,
                                device_id=session_key[0],
                                boot_id=session_key[1],
                                block_seq=block_seq,
                                missing_blocks=expired_count,
                                features=self._extract(window).vector,
                            )
                logger.warning(
                    "Finalized Industrial sequence gaps node=%s device=%s "
                    "boot=%s missing_blocks=%d",
                    self.node_id,
                    session_key[0],
                    session_key[1],
                    expired_count,
                )

            if not session.pending_gaps:
                self._industrial_gap_windows.pop(session_key, None)

            if (
                session.closed_at is not None
                and now_monotonic
                >= session.closed_at + RAW_SEQUENCE_REORDER_GRACE_SECONDS
                and not session.pending_gaps
            ):
                self._raw_sequence_sessions.pop(session_key, None)
        return finalized

    @staticmethod
    def _consume_pending_sequence_gap(
        pending_gaps: list[tuple[int, int, float]], sequence: int
    ) -> bool:
        for index, (first, last, detected_at) in enumerate(pending_gaps):
            if first <= sequence <= last:
                replacement: list[tuple[int, int, float]] = []
                if first < sequence:
                    replacement.append((first, sequence - 1, detected_at))
                if sequence < last:
                    replacement.append((sequence + 1, last, detected_at))
                pending_gaps[index : index + 1] = replacement
                return True
        return False

    def _remember_raw_block_id(
        self, key: tuple[str, str, int, int, bytes]
    ) -> None:
        if len(self._seen_raw_block_order) >= RAW_BLOCK_DEDUP_CACHE_SIZE:
            expired_key = self._seen_raw_block_order.popleft()
            self._seen_raw_block_ids.discard(expired_key)
        self._seen_raw_block_order.append(key)
        self._seen_raw_block_ids.add(key)

    def queue_model_update(
        self,
        *,
        fl_round: int,
        sample_count: int,
        weight_delta_l2_norm: float,
        clipped: bool,
    ) -> ModelUpdatePayload:
        """Buffer a privacy-preserving FL model update for resilient uplink delivery."""
        if self.engine is None:
            raise RuntimeError("Cannot queue a model update while inference is unavailable")
        self._seq_counter += 1
        self._last_fl_round = max(self._last_fl_round, fl_round)
        ts_now = datetime.now(timezone.utc)
        idem_key = self._make_idempotency_key(
            "model_update", self.node_id, ts_now.isoformat(), self._seq_counter
        )
        update = ModelUpdatePayload(
            schema_version=self.config.platform.schema_version,
            idempotency_key=idem_key,
            node_id=self.node_id,
            vertical=self.vertical,
            fl_round=fl_round,
            sample_count=sample_count,
            weight_delta_l2_norm=round(weight_delta_l2_norm, 6),
            clipped=clipped,
            model_version=self.engine.model_version,
            ts=ts_now,
            is_simulated=True,
        )
        payload_dict = update.model_dump(mode="json")
        assert_no_raw_fields(payload_dict)

        topic = build_model_update_topic(
            self.vertical, self.node_id, prefix=self.config.mqtt.topic_prefix
        )
        self.buffer.enqueue(
            idempotency_key=update.idempotency_key,
            event_type="model_update",
            topic=topic,
            payload_json=json.dumps(payload_dict),
        )
        self.flush_uplink()
        return update

    def flush_uplink(self, batch_size: int | None = None) -> int:
        """Replay buffered events in FIFO order when uplink is online."""
        if not self.is_uplink_online() or self.uplink is None:
            return 0
        limit = batch_size or self.config.edge.replay_batch_size
        delivered_total = 0

        while True:
            pending = self.buffer.fetch_pending(limit=limit)
            if not pending:
                break
            delivered_ids: list[int] = []
            for item in pending:
                ok = self.uplink.send(item.topic, item.payload_json)
                if not ok:
                    break
                delivered_ids.append(item.row_id)
            if delivered_ids:
                delivered_total += self.buffer.mark_delivered(delivered_ids)
            if len(delivered_ids) < len(pending):
                break
        return delivered_total

    def build_heartbeat(self) -> NodeHeartbeat:
        """Collect CPU%, memory, p50/p95 inference latency, queue depth, and online state."""
        rss_mb = self._proc.memory_info().rss / (1024.0 * 1024.0)
        cpu_pct = self._proc.cpu_percent(interval=None)
        if self._latencies_ms:
            lat_arr = np.asarray(self._latencies_ms, dtype=np.float64)
            p50 = float(np.percentile(lat_arr, 50))
            p95 = float(np.percentile(lat_arr, 95))
        else:
            p50 = 0.0
            p95 = 0.0

        budget = self.config.edge.resource_budget
        inference_available = self.engine is not None
        return NodeHeartbeat(
            schema_version=self.config.platform.schema_version,
            node_id=self.node_id,
            vertical=self.vertical,
            cpu_percent=round(float(cpu_pct), 2),
            memory_mb=round(float(rss_mb), 2),
            memory_budget_mb=budget.mem_limit_mb,
            cpus_budget=budget.cpus,
            resource_profile=budget.profile_name,
            inference_latency_p50_ms=round(p50, 4),
            inference_latency_p95_ms=round(p95, 4),
            queue_depth=self.buffer.pending_count(),
            industrial_observation_count=(
                self.buffer.pending_industrial_observation_count()
                if self.vertical == "industrial"
                else 0
            ),
            model_version=(
                self.engine.model_version if self.engine is not None else "unavailable"
            ),
            inference_status="available" if inference_available else "unavailable",
            last_fl_round=self._last_fl_round,
            status="online" if self.is_uplink_online() else "offline_buffered",
            local_alerts_count=len(self.local_alerts),
            is_simulated=True,
        )

    def hot_swap_model(
        self,
        *,
        onnx_path: str | Path,
        expected_sha256: str,
        fl_round: int,
        model_version: str,
    ) -> bool:
        """
        Verify SHA-256 checksum of a newly pushed quantized ONNX model and
        atomically hot-swap the active inference engine.
        """
        path = Path(onnx_path)
        if not path.exists():
            raise FileNotFoundError(f"Hot-swap ONNX model missing: {path}")
        actual_sha = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual_sha.lower() != expected_sha256.lower():
            raise ValueError(
                f"Checksum mismatch for {path}: expected {expected_sha256}, got {actual_sha}"
            )
        new_engine = OnnxInferenceEngine(
            model_path=path,
            model_version=model_version,
            intra_op_threads=self.config.edge.resource_budget.soft_cpu_threads,
            expected_input_dim={
                "energy": ENERGY_FEATURE_DIM,
                "industrial": INDUSTRIAL_FEATURE_DIM,
                "civic": CIVIC_FEATURE_DIM,
            }[self.vertical],
        )
        with self._raw_sequence_lock:
            was_inference_unavailable = self.engine is None
            if was_inference_unavailable and self.vertical == "industrial":
                self._flush_expired_industrial_sequence_gaps_locked(
                    _monotonic_seconds()
                )
                for session_key, session in self._raw_sequence_sessions.items():
                    if not session.pending_gaps:
                        continue
                    window_key = (
                        f"{session_key[0]}:industrial.raw.v2:{session.session_epoch}"
                    )
                    window = self._windows.get(window_key)
                    if window is not None:
                        self._industrial_gap_windows[session_key] = window
                self._windows.clear()
            with self._engine_lock:
                self.engine = new_engine
                self._last_fl_round = max(self._last_fl_round, fl_round)
        logger.info(
            "[HOT-SWAP] node=%s vertical=%s round=%d model=%s sha256=%s",
            self.node_id,
            self.vertical,
            fl_round,
            model_version,
            actual_sha[:12],
        )
        return True

    def emit_heartbeat(self) -> NodeHeartbeat:
        """Build and publish NodeHeartbeat if uplink is online."""
        hb = self.build_heartbeat()
        if self.is_uplink_online() and self.uplink is not None:
            hb_topic = build_heartbeat_topic(
                self.vertical, self.node_id, prefix=self.config.mqtt.topic_prefix
            )
            self.uplink.send(hb_topic, hb.model_dump_json())
        return hb

    def close(self) -> None:
        self.buffer.close()


def run_edge_node(
    node_id: str,
    *,
    vertical: Vertical | None = None,
    host: str | None = None,
    port: int | None = None,
    duration_s: float | None = None,
) -> None:
    """Run a live long-lived edge node subscribed to MQTT until SIGINT/SIGTERM."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s %(message)s",
    )
    cfg = load_platform_config()
    mqtt_host = host or cfg.mqtt.host
    mqtt_port = port or cfg.mqtt.port

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"urjasetu-edge-{node_id}",
    )
    client.username_pw_set(cfg.mqtt.username, cfg.mqtt.password)
    uplink = MqttUplinkTransport(client, qos=cfg.mqtt.qos)
    agent = EdgeNodeAgent(
        node_id=node_id,
        config=cfg,
        vertical_override=vertical,
        uplink=uplink,
    )

    model_topic = cfg.phase4.model_available_topic_template.format(
        prefix=cfg.mqtt.topic_prefix, vertical=agent.vertical
    )
    industrial_raw_topic_filter = (
        industrial_raw_v2_subscription_topic(cfg.mqtt.topic_prefix, agent.node_id)
        if agent.vertical == "industrial"
        else None
    )
    energy_raw_topic_filter = _energy_raw_v1_topic_filter(agent)

    def _on_connect(
        c: mqtt.Client,
        userdata: object,
        flags: mqtt.ConnectFlags,
        reason_code: mqtt.ReasonCode,
        properties: mqtt.Properties | None,
    ) -> None:
        del userdata, flags, reason_code, properties
        uplink.set_connected(True)
        c.subscribe(agent.subscribe_topic, qos=cfg.mqtt.qos)
        if industrial_raw_topic_filter is not None:
            c.subscribe(industrial_raw_topic_filter, qos=cfg.mqtt.qos)
        if energy_raw_topic_filter is not None:
            c.subscribe(energy_raw_topic_filter, qos=cfg.mqtt.qos)
        c.subscribe(cfg.mqtt.partition_topic, qos=cfg.mqtt.qos)
        c.subscribe(model_topic, qos=cfg.mqtt.qos)
        logger.info(
            "[EDGE-ONLINE] node=%s vertical=%s subscribed=%s",
            agent.node_id,
            agent.vertical,
            agent.subscribe_topic,
        )

    def _on_disconnect(
        c: mqtt.Client,
        userdata: object,
        disconnect_flags: mqtt.DisconnectFlags,
        reason_code: mqtt.ReasonCode,
        properties: mqtt.Properties | None,
    ) -> None:
        del c, userdata, disconnect_flags, reason_code, properties
        uplink.set_connected(False)

    def _on_message(c: mqtt.Client, userdata: object, msg: mqtt.MQTTMessage) -> None:
        del c, userdata
        try:
            if _route_energy_raw_v1_message(
                agent,
                msg.topic,
                msg.payload,
                received_at=datetime.now(timezone.utc),
            ):
                return
            payload_str = msg.payload.decode("utf-8")
            if msg.topic == cfg.mqtt.partition_topic:
                cmd = PartitionCommand.model_validate_json(payload_str)
                if cmd.node_id in ("*", agent.node_id):
                    agent.set_partitioned(cmd.partitioned)
                return
            if msg.topic == model_topic:
                manifest = ModelAvailableManifest.model_validate_json(payload_str)
                agent.hot_swap_model(
                    onnx_path=manifest.onnx_path,
                    expected_sha256=manifest.sha256,
                    fl_round=manifest.fl_round,
                    model_version=manifest.model_version,
                )
                return
            if industrial_raw_topic_filter is not None and is_industrial_raw_v2_topic(
                msg.topic, cfg.mqtt.topic_prefix
            ):
                agent.process_industrial_raw_v2(
                    msg.topic,
                    msg.payload,
                    received_at=datetime.now(timezone.utc),
                )
                return
            reading = SensorReading.model_validate_json(payload_str)
            agent.process_reading(reading)
        except Exception as exc:
            logger.warning("Edge node %s failed processing message: %s", node_id, exc)

    client.on_connect = _on_connect
    client.on_disconnect = _on_disconnect
    client.on_message = _on_message
    client.connect(mqtt_host, mqtt_port, keepalive=cfg.mqtt.keepalive_s)
    client.loop_start()

    running = True

    def _stop(signum: int, frame: object) -> None:
        nonlocal running
        del signum, frame
        running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    start_mono = time.monotonic()
    last_hb = 0.0
    last_replay = 0.0

    try:
        while running:
            now = time.monotonic()
            agent.flush_expired_industrial_sequence_gaps(now_monotonic=now)
            if now - last_replay >= cfg.edge.replay_interval_s:
                agent.flush_uplink()
                last_replay = now
            if now - last_hb >= cfg.edge.heartbeat_interval_s:
                agent.emit_heartbeat()
                last_hb = now
            if duration_s is not None and (now - start_mono) >= duration_s:
                break
            time.sleep(0.2)
    finally:
        client.loop_stop()
        client.disconnect()
        agent.close()


def _energy_raw_v1_topic_filter(agent: EdgeNodeAgent) -> str | None:
    if agent.vertical != "energy":
        return None
    return energy_raw_v1_subscription_topic(
        agent.config.mqtt.topic_prefix,
        agent.node_id,
    )


def _route_energy_raw_v1_message(
    agent: EdgeNodeAgent,
    topic: str,
    payload: bytes | bytearray,
    *,
    received_at: datetime | None = None,
) -> bool:
    """Route raw-v1 only to Energy agents; return whether the topic was handled."""
    if agent.vertical != "energy" or not is_energy_raw_v1_topic(
        topic, agent.config.mqtt.topic_prefix
    ):
        return False
    agent.process_energy_raw_v1(topic, payload, received_at=received_at)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="UrjaSetu Edge Node Runtime")
    parser.add_argument("--node-id", required=True, help="Configured node_id from platform.yaml")
    parser.add_argument("--vertical", choices=["energy", "industrial", "civic"], default=None)
    parser.add_argument("--mqtt-host", default=None)
    parser.add_argument("--mqtt-port", type=int, default=None)
    parser.add_argument("--duration", type=float, default=None)
    args = parser.parse_args(argv)

    run_edge_node(
        args.node_id,
        vertical=args.vertical,
        host=args.mqtt_host,
        port=args.mqtt_port,
        duration_s=args.duration,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
