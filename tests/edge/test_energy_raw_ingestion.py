"""Tests for Energy raw-v1 MQTT routing and SQLite persistence."""

from datetime import datetime, timezone
import hashlib
import json
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from edge.buffer import LocalSQLiteBuffer
from edge.energy_raw import (
    ENERGY_RAW_V1_SCHEMA_VERSION,
    EnergyRawV1Error,
    decode_energy_raw_v1,
    energy_raw_v1_subscription_topic,
    energy_raw_v1_subscription_topic,
)
import edge.node as edge_node_module
from edge.node import EdgeNodeAgent
from sensors.config import load_platform_config
from sensors.schemas import SensorReading


NODE_ID = "NR"
DEVICE_ID = "ESP32-ENERGY-01"
TOPIC = f"urjasetu/energy/{NODE_ID}/{DEVICE_ID}/raw/v1"


def _raw_payload(
    *,
    sequence_number: int = 17,
    boot_id: str = "A1B2C3D4E5F60718",
    measurement_valid: bool = True,
) -> bytes:
    measurement_fields: dict[str, float | None] = (
        {
            "bus_voltage_v": 5.02,
            "shunt_voltage_mv": 10.0,
            "current_a": 0.1,
            "power_w": 0.502,
        }
        if measurement_valid
        else {
            "bus_voltage_v": None,
            "shunt_voltage_mv": None,
            "current_a": None,
            "power_w": None,
        }
    )
    payload = {
        "schema_version": ENERGY_RAW_V1_SCHEMA_VERSION,
        "node_id": NODE_ID,
        "device_id": DEVICE_ID,
        "boot_id": boot_id,
        "sequence_number": sequence_number,
        "capture_timestamp": "2027-01-01T12:00:00Z",
        **measurement_fields,
        "relay_1_state": True,
        "relay_2_state": False,
        "measurement_valid": measurement_valid,
        "is_simulated": False,
    }
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


class CountingEngine:
    model_version = "energy-test-model"
    backend_name = "test"

    def __init__(self) -> None:
        self.calls = 0

    def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
        assert features.shape == (30,)
        self.calls += 1
        return 0.1, 0.2


def _agent(database_path: Any, engine: CountingEngine | None = None) -> EdgeNodeAgent:
    return EdgeNodeAgent(
        NODE_ID,
        config=load_platform_config(),
        vertical_override="energy",
        engine=engine or CountingEngine(),
        buffer=LocalSQLiteBuffer(database_path),
    )


def test_energy_raw_v1_persists_valid_measurement_without_inference_or_fl(
    tmp_path,
) -> None:
    engine = CountingEngine()
    agent = _agent(tmp_path / "energy-hardware.db", engine)
    received_at = datetime(2027, 1, 1, 12, 0, 1, tzinfo=timezone.utc)
    try:
        receipt = agent.process_energy_raw_v1(
            TOPIC,
            _raw_payload(),
            received_at=received_at,
        )

        assert receipt.stored is True
        assert receipt.observation_id == hashlib.sha256(
            "\0".join((NODE_ID, DEVICE_ID, "A1B2C3D4E5F60718", "17")).encode()
        ).hexdigest()
        stored = agent.buffer.fetch_energy_raw_v1_observations()
        assert len(stored) == 1
        observation = stored[0]
        assert observation.observation_id == receipt.observation_id
        assert observation.node_id == NODE_ID
        assert observation.device_id == DEVICE_ID
        assert observation.boot_id == "A1B2C3D4E5F60718"
        assert observation.sequence_number == 17
        assert observation.capture_timestamp == "2027-01-01T12:00:00+00:00"
        assert observation.bus_voltage_v == pytest.approx(5.02)
        assert observation.shunt_voltage_mv == pytest.approx(10.0)
        assert observation.current_a == pytest.approx(0.1)
        assert observation.power_w == pytest.approx(0.502)
        assert observation.relay_1_state is True
        assert observation.relay_2_state is False
        assert observation.measurement_valid is True
        assert observation.is_simulated is False
        assert observation.received_at == received_at.isoformat()
        assert agent.buffer.energy_raw_v1_observation_count() == 1
        assert agent.buffer.pending_count() == 0
        assert agent.buffer.training_sample_count() == 0
        assert engine.calls == 0
    finally:
        agent.close()


def test_energy_raw_v1_persists_invalid_measurements_as_null(tmp_path) -> None:
    agent = _agent(tmp_path / "energy-invalid-reading.db")
    try:
        receipt = agent.process_energy_raw_v1(
            TOPIC,
            _raw_payload(sequence_number=18, measurement_valid=False),
        )
        observation = agent.buffer.fetch_energy_raw_v1_observations()[0]
        assert receipt.stored is True
        assert observation.measurement_valid is False
        assert observation.bus_voltage_v is None
        assert observation.shunt_voltage_mv is None
        assert observation.current_a is None
        assert observation.power_w is None
    finally:
        agent.close()


def test_energy_raw_v1_duplicate_delivery_is_suppressed_by_sqlite(tmp_path) -> None:
    agent = _agent(tmp_path / "energy-duplicates.db")
    try:
        first = agent.process_energy_raw_v1(TOPIC, _raw_payload())
        duplicate = agent.process_energy_raw_v1(TOPIC, _raw_payload())

        assert first.stored is True
        assert duplicate.stored is False
        assert duplicate.observation_id == first.observation_id
        assert agent.buffer.energy_raw_v1_observation_count() == 1
    finally:
        agent.close()


def test_energy_raw_v1_observations_survive_agent_restart(tmp_path) -> None:
    database_path = tmp_path / "energy-restart.db"
    first_agent = _agent(database_path)
    try:
        first = first_agent.process_energy_raw_v1(TOPIC, _raw_payload())
        assert first.stored is True
    finally:
        first_agent.close()

    restarted = _agent(database_path)
    try:
        duplicate = restarted.process_energy_raw_v1(TOPIC, _raw_payload())
        stored = restarted.buffer.fetch_energy_raw_v1_observations()
        assert duplicate.stored is False
        assert len(stored) == 1
        assert stored[0].observation_id == first.observation_id
        assert restarted.buffer.energy_raw_v1_observation_count() == 1
    finally:
        restarted.close()


def test_energy_raw_v1_invalid_payload_is_not_persisted(tmp_path) -> None:
    agent = _agent(tmp_path / "energy-invalid-payload.db")
    invalid_payload = json.loads(_raw_payload())
    invalid_payload["bus_voltage_v"] = "not-a-number"
    try:
        with pytest.raises(EnergyRawV1Error):
            agent.process_energy_raw_v1(
                TOPIC,
                json.dumps(invalid_payload).encode("utf-8"),
            )
        assert agent.buffer.energy_raw_v1_observation_count() == 0
        assert agent.buffer.training_sample_count() == 0
    finally:
        agent.close()


def test_energy_simulator_telemetry_still_uses_existing_inference_path(
    tmp_path,
) -> None:
    engine = CountingEngine()
    agent = _agent(tmp_path / "energy-simulator.db", engine)
    reading = SensorReading(
        node_id=NODE_ID,
        vertical="energy",
        device_id="MTR-NR-001",
        metrics={"load_kw": 1.25},
        quality_flag="simulated",
        is_simulated=True,
    )
    try:
        output = agent.process_reading(reading)
        assert output.vertical == "energy"
        assert output.is_simulated is True
        assert engine.calls == 1
        assert agent.buffer.training_sample_count() == 1
        assert agent.buffer.pending_count() == 1
        assert agent.buffer.energy_raw_v1_observation_count() == 0
    finally:
        agent.close()


class _RuntimeAgent:
    instances: list[Any] = []

    def __init__(
        self,
        node_id: str,
        *,
        config: Any,
        vertical_override: str | None,
        uplink: Any,
    ) -> None:
        del uplink
        self.node_id = node_id
        self.config = config
        self.vertical = vertical_override or "energy"
        self.subscribe_topic = (
            f"{config.mqtt.topic_prefix}/{self.vertical}/{node_id}/+/telemetry"
        )
        self.raw_observations: list[object] = []
        self.telemetry_readings: list[SensorReading] = []
        self.closed = False
        self.instances.append(self)

    def process_energy_raw_v1(
        self,
        topic: str,
        payload: bytes,
        *,
        received_at: datetime | None = None,
    ) -> None:
        del received_at
        self.raw_observations.append(
            decode_energy_raw_v1(
                topic,
                payload,
                topic_prefix=self.config.mqtt.topic_prefix,
                expected_node_id=self.node_id,
            )
        )

    def process_reading(self, reading: SensorReading) -> None:
        self.telemetry_readings.append(reading)

    def set_partitioned(self, partitioned: bool) -> None:
        del partitioned

    def hot_swap_model(self, **kwargs: Any) -> None:
        del kwargs

    def flush_expired_industrial_sequence_gaps(self, **kwargs: Any) -> int:
        del kwargs
        return 0

    def flush_uplink(self) -> int:
        return 0

    def emit_heartbeat(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


class _RuntimeMqttClient:
    messages: list[tuple[str, bytes]] = []
    instance: Any = None

    def __init__(self, **kwargs: Any) -> None:
        del kwargs
        self.subscriptions: list[tuple[str, int]] = []
        self.on_connect = None
        self.on_disconnect = None
        self.on_message = None
        _RuntimeMqttClient.instance = self

    def username_pw_set(self, username: str, password: str) -> None:
        del username, password

    def subscribe(self, topic: str, qos: int) -> None:
        self.subscriptions.append((topic, qos))

    def connect(self, *args: Any, **kwargs: Any) -> None:
        del args, kwargs

    def loop_start(self) -> None:
        self.on_connect(self, None, None, None, None)
        for topic, payload in self.messages:
            self.on_message(self, None, SimpleNamespace(topic=topic, payload=payload))

    def loop_stop(self) -> None:
        pass

    def disconnect(self) -> None:
        pass

    def publish(self, *args: Any, **kwargs: Any) -> Any:
        del args, kwargs
        return SimpleNamespace(rc=0)


def test_energy_raw_v1_mqtt_subscription_and_routing(
    monkeypatch,
) -> None:
    config = load_platform_config()
    monkeypatch.setattr(edge_node_module, "load_platform_config", lambda: config)
    monkeypatch.setattr(edge_node_module, "EdgeNodeAgent", _RuntimeAgent)
    monkeypatch.setattr(edge_node_module.mqtt, "Client", _RuntimeMqttClient)
    monkeypatch.setattr(edge_node_module.signal, "signal", lambda *args: None)
    telemetry = SensorReading(
        node_id=NODE_ID,
        vertical="energy",
        device_id="MTR-NR-001",
        metrics={"load_kw": 0.7},
        quality_flag="simulated",
    )
    _RuntimeMqttClient.messages = [
        (TOPIC, _raw_payload()),
        (
            f"urjasetu/energy/{NODE_ID}/MTR-NR-001/telemetry",
            telemetry.model_dump_json().encode("utf-8"),
        ),
    ]
    _RuntimeMqttClient.instance = None
    _RuntimeAgent.instances.clear()

    edge_node_module.run_edge_node(
        NODE_ID,
        vertical="energy",
        duration_s=0,
    )

    client = _RuntimeMqttClient.instance
    assert client is not None
    assert (
        energy_raw_v1_subscription_topic("urjasetu", NODE_ID),
        config.mqtt.qos,
    ) in client.subscriptions
    runtime_agent = _RuntimeAgent.instances[-1]
    assert len(runtime_agent.raw_observations) == 1
    assert runtime_agent.raw_observations[0].observation_id
    assert len(runtime_agent.telemetry_readings) == 1
    assert runtime_agent.telemetry_readings[0].device_id == "MTR-NR-001"
    assert runtime_agent.closed is True


@pytest.mark.parametrize(
    ("node_id", "vertical"),
    [("IND-AMR-TEX01", "industrial"), ("CIV-AMR-CITY01", "civic")],
)
def test_non_energy_verticals_do_not_subscribe_to_energy_raw_v1(
    monkeypatch, node_id: str, vertical: str
) -> None:
    config = load_platform_config()
    monkeypatch.setattr(edge_node_module, "load_platform_config", lambda: config)
    monkeypatch.setattr(edge_node_module, "EdgeNodeAgent", _RuntimeAgent)
    monkeypatch.setattr(edge_node_module.mqtt, "Client", _RuntimeMqttClient)
    monkeypatch.setattr(edge_node_module.signal, "signal", lambda *args: None)
    _RuntimeMqttClient.messages = [(TOPIC, _raw_payload())]
    _RuntimeMqttClient.instance = None
    _RuntimeAgent.instances.clear()

    edge_node_module.run_edge_node(node_id, vertical=vertical, duration_s=0)

    client = _RuntimeMqttClient.instance
    assert client is not None
    assert not any(
        topic.endswith("/raw/v1") and "/energy/" in topic
        for topic, _ in client.subscriptions
    )
    assert _RuntimeAgent.instances[-1].raw_observations == []
    assert _RuntimeAgent.instances[-1].telemetry_readings == []
