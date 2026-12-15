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
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import signal
import threading
import time
from typing import Any, Callable, Protocol
import numpy as np
import paho.mqtt.client as mqtt
import psutil

from sensors.config import PlatformConfig, load_platform_config
from sensors.schemas import PartitionCommand, SensorReading, Vertical

from .buffer import LocalSQLiteBuffer
from .features import (
    ExtractedFeatures,
    extract_civic_features,
    extract_energy_features,
    extract_industrial_features,
)
from .inference import InferenceEngine, OnnxInferenceEngine, load_vertical_engine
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
        self.engine = engine or load_vertical_engine(self.vertical, config=self.config)

        db_path = Path(self.config.edge.sqlite_dir) / f"{self.node_id}.db"
        self.buffer = buffer or LocalSQLiteBuffer(db_path)
        self.uplink = uplink
        self._on_local_alert = on_local_alert

        self._windows: dict[str, deque[SensorReading]] = {}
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
        self._seq_counter += 1
        win = self._windows.setdefault(reading.device_id, deque(maxlen=self._window_size()))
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
            is_simulated=True,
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

    def queue_model_update(
        self,
        *,
        fl_round: int,
        sample_count: int,
        weight_delta_l2_norm: float,
        clipped: bool,
    ) -> ModelUpdatePayload:
        """Buffer a privacy-preserving FL model update for resilient uplink delivery."""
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
            model_version=self.engine.model_version,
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
        )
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
