"""Unit tests for sensors/schemas.py and sensors/config.py."""

from datetime import datetime, timezone
import pytest
from pydantic import ValidationError

from sensors.config import load_platform_config
from sensors.schemas import (
    SCHEMA_VERSION,
    FaultInjectionRequest,
    SensorReading,
    build_telemetry_topic,
    parse_telemetry_topic,
)


def test_platform_config_loads() -> None:
    cfg = load_platform_config()
    assert cfg.platform.simulation_mode is True
    assert cfg.ports.mqtt == 1883
    assert len(cfg.verticals.energy.nodes) == 5
    assert len(cfg.verticals.industrial.factories) == 3
    assert len(cfg.verticals.civic.junctions) == 8


def test_sensor_reading_schema_and_topic() -> None:
    reading = SensorReading(
        node_id="NR",
        vertical="energy",
        device_id="MTR-NR-001",
        ts=datetime(2026, 1, 1, 12, 0, 0),
        metrics={"load_kw": 3.45},
        quality_flag="simulated",
    )
    assert reading.schema_version == SCHEMA_VERSION
    assert reading.is_simulated is True
    assert reading.ts.tzinfo == timezone.utc

    topic = build_telemetry_topic(reading.vertical, reading.node_id, reading.device_id)
    assert topic == "urjasetu/energy/NR/MTR-NR-001/telemetry"
    parsed = parse_telemetry_topic(topic)
    assert parsed["vertical"] == "energy"
    assert parsed["node_id"] == "NR"
    assert parsed["device_id"] == "MTR-NR-001"


def test_invalid_identifiers_and_topics_rejected() -> None:
    with pytest.raises(ValidationError):
        SensorReading(
            node_id="NR/+",
            vertical="energy",
            device_id="MTR-1",
            metrics={},
            quality_flag="simulated",
        )

    with pytest.raises(ValueError):
        parse_telemetry_topic("wrong/energy/NR/MTR-1/telemetry")

    with pytest.raises(ValidationError):
        FaultInjectionRequest(
            vertical="energy",
            node_id="NR",
            device_id="MTR-1",
            fault="bypass",
            duration=-5,
        )
