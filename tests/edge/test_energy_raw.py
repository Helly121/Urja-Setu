"""Tests for the Energy INA219 raw-v1 MQTT contract."""

from datetime import datetime, timezone
import json
from typing import Any

import pytest

from edge.energy_raw import (
    ENERGY_RAW_V1_SCHEMA_VERSION,
    DecodedEnergyRawV1,
    EnergyRawV1Error,
    decode_energy_raw_v1,
    energy_raw_v1_subscription_topic,
    is_energy_raw_v1_topic,
)


NODE_ID = "NR"
DEVICE_ID = "ESP32-ENERGY-01"
TOPIC = f"urjasetu/energy/{NODE_ID}/{DEVICE_ID}/raw/v1"


def _payload(**overrides: Any) -> bytes:
    payload = {
        "schema_version": ENERGY_RAW_V1_SCHEMA_VERSION,
        "node_id": NODE_ID,
        "device_id": DEVICE_ID,
        "boot_id": "A1B2C3D4E5F60718",
        "sequence_number": 17,
        "capture_timestamp": "2027-01-01T12:00:00Z",
        "bus_voltage_v": 5.02,
        "shunt_voltage_mv": 10.0,
        "current_a": 0.1,
        "power_w": 0.502,
        "relay_1_state": True,
        "relay_2_state": False,
        "measurement_valid": True,
        "is_simulated": False,
    }
    payload.update(overrides)
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def _decode(payload: bytes | None = None, **kwargs: Any) -> DecodedEnergyRawV1:
    return decode_energy_raw_v1(
        TOPIC,
        _payload() if payload is None else payload,
        expected_node_id=NODE_ID,
        **kwargs,
    )


def test_raw_v1_decodes_valid_measurements_and_hardware_provenance() -> None:
    decoded = _decode()

    assert decoded.schema_version == ENERGY_RAW_V1_SCHEMA_VERSION
    assert decoded.node_id == NODE_ID
    assert decoded.device_id == DEVICE_ID
    assert decoded.boot_id == "A1B2C3D4E5F60718"
    assert decoded.sequence_number == 17
    assert decoded.capture_timestamp == datetime(
        2027, 1, 1, 12, 0, tzinfo=timezone.utc
    )
    assert decoded.bus_voltage_v == pytest.approx(5.02)
    assert decoded.shunt_voltage_mv == pytest.approx(10.0)
    assert decoded.current_a == pytest.approx(0.1)
    assert decoded.power_w == pytest.approx(0.502)
    assert decoded.relay_1_state is True
    assert decoded.relay_2_state is False
    assert decoded.measurement_valid is True
    assert decoded.is_simulated is False


def test_raw_v1_invalid_sensor_measurements_are_explicitly_null() -> None:
    payload = _payload(
        bus_voltage_v=None,
        shunt_voltage_mv=None,
        current_a=None,
        power_w=None,
        measurement_valid=False,
    )

    decoded = _decode(payload)

    assert decoded.measurement_valid is False
    assert decoded.bus_voltage_v is None
    assert decoded.shunt_voltage_mv is None
    assert decoded.current_a is None
    assert decoded.power_w is None


@pytest.mark.parametrize(
    "payload",
    [
        b"{not-json",
        b"[]",
        _payload(extra_field=1),
        _payload(schema_version="energy.raw.v2"),
        _payload(sequence_number=True),
        _payload(capture_timestamp="2027-01-01T12:00:00"),
        _payload(relay_1_state=1),
        _payload(is_simulated=0),
    ],
)
def test_raw_v1_rejects_malformed_or_wrongly_typed_payloads(
    payload: bytes,
) -> None:
    with pytest.raises(EnergyRawV1Error):
        _decode(payload)


@pytest.mark.parametrize(
    "overrides",
    [
        {"bus_voltage_v": float("nan")},
        {"current_a": float("inf")},
        {"bus_voltage_v": 6.01},
        {"shunt_voltage_mv": 321.0},
        {"current_a": 3.21},
        {"power_w": 30.0},
        {"bus_voltage_v": "5.02"},
    ],
)
def test_raw_v1_rejects_invalid_or_implausible_measurements(
    overrides: dict[str, Any],
) -> None:
    with pytest.raises(EnergyRawV1Error):
        _decode(_payload(**overrides))


def test_raw_v1_rejects_missing_required_measurement_field() -> None:
    payload = json.loads(_payload())
    del payload["power_w"]

    with pytest.raises(EnergyRawV1Error, match="Missing required fields"):
        _decode(json.dumps(payload).encode("utf-8"))


def test_raw_v1_rejects_missing_measurements_marked_valid() -> None:
    with pytest.raises(EnergyRawV1Error, match="must provide every measurement"):
        _decode(
            _payload(
                bus_voltage_v=None,
                shunt_voltage_mv=None,
                current_a=None,
                power_w=None,
                measurement_valid=True,
            )
        )


def test_raw_v1_rejects_values_for_invalid_measurements() -> None:
    with pytest.raises(EnergyRawV1Error, match="must be null"):
        _decode(
            _payload(
                bus_voltage_v=0.0,
                shunt_voltage_mv=0.0,
                current_a=0.0,
                power_w=0.0,
                measurement_valid=False,
            )
        )


@pytest.mark.parametrize(
    "topic",
    [
        "urjasetu/industrial/NR/ESP32-ENERGY-01/raw/v1",
        "urjasetu/energy/NR/ESP32-ENERGY-01/telemetry",
        "urjasetu/energy/NR/+/raw/v1",
    ],
)
def test_raw_v1_rejects_noncanonical_topic(topic: str) -> None:
    with pytest.raises(EnergyRawV1Error, match="topic"):
        decode_energy_raw_v1(topic, _payload())


@pytest.mark.parametrize(
    ("field", "value"),
    [("node_id", "WR"), ("device_id", "ESP32-OTHER")],
)
def test_raw_v1_rejects_topic_payload_identity_mismatch(
    field: str, value: str
) -> None:
    with pytest.raises(EnergyRawV1Error, match="identifiers do not match"):
        _decode(_payload(**{field: value}))


def test_raw_v1_checks_expected_device_and_subscription_topic() -> None:
    assert energy_raw_v1_subscription_topic("urjasetu", NODE_ID) == (
        f"urjasetu/energy/{NODE_ID}/+/raw/v1"
    )
    assert is_energy_raw_v1_topic(TOPIC)
    with pytest.raises(EnergyRawV1Error, match="device ID"):
        decode_energy_raw_v1(
            TOPIC,
            _payload(),
            expected_device_id="ESP32-OTHER",
        )


def test_raw_v1_rejects_unexpected_edge_node_identity() -> None:
    with pytest.raises(EnergyRawV1Error, match="node ID does not match"):
        decode_energy_raw_v1(
            TOPIC,
            _payload(),
            expected_node_id="WR",
        )


def test_raw_v1_duplicate_delivery_has_stable_sequence_identity() -> None:
    first = _decode(_payload())
    duplicate = _decode(
        _payload(capture_timestamp="2027-01-01T12:00:01Z", power_w=0.503)
    )

    assert first.identity == (NODE_ID, DEVICE_ID, "A1B2C3D4E5F60718", 17)
    assert duplicate.identity == first.identity
    assert duplicate.observation_id == first.observation_id

    restarted = _decode(
        _payload(boot_id="1122334455667788", sequence_number=17)
    )
    assert restarted.observation_id != first.observation_id
