"""Strict decoder for Energy INA219 raw-v1 MQTT telemetry."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import re
from typing import Any


ENERGY_RAW_V1_SCHEMA_VERSION = "energy.raw.v1"
ENERGY_RAW_V1_MAX_PAYLOAD_BYTES = 4096
ENERGY_RAW_V1_MAX_SEQUENCE_NUMBER = (1 << 32) - 1

# Assumes a nominal 5 V supply and the common 0.1-ohm GY-219 shunt.
ENERGY_RAW_V1_MAX_BUS_VOLTAGE_V = 6.0
ENERGY_RAW_V1_MAX_SHUNT_VOLTAGE_MV = 320.0
ENERGY_RAW_V1_MAX_CURRENT_A = 3.2
ENERGY_RAW_V1_POWER_CONSISTENCY_TOLERANCE_W = 0.05

_SEGMENT_PATTERN = re.compile(r"[A-Za-z0-9_-]+\Z")
_BOOT_ID_PATTERN = re.compile(r"[0-9A-Fa-f]{16}\Z")
_MEASUREMENT_FIELDS = (
    "bus_voltage_v",
    "shunt_voltage_mv",
    "current_a",
    "power_w",
)
_REQUIRED_FIELDS = frozenset(
    {
        "schema_version",
        "node_id",
        "device_id",
        "boot_id",
        "sequence_number",
        "capture_timestamp",
        *_MEASUREMENT_FIELDS,
        "relay_1_state",
        "relay_2_state",
        "measurement_valid",
        "is_simulated",
    }
)


class EnergyRawV1Error(ValueError):
    """An Energy raw-v1 topic or payload violates its telemetry contract."""


@dataclass(frozen=True)
class DecodedEnergyRawV1:
    """Validated measurements and identity from one Energy raw-v1 message."""

    schema_version: str
    node_id: str
    device_id: str
    boot_id: str
    sequence_number: int
    capture_timestamp: datetime
    bus_voltage_v: float | None
    shunt_voltage_mv: float | None
    current_a: float | None
    power_w: float | None
    relay_1_state: bool
    relay_2_state: bool
    measurement_valid: bool
    is_simulated: bool

    @property
    def identity(self) -> tuple[str, str, str, int]:
        """Return the restart-safe identity tuple for downstream deduplication."""
        return (self.node_id, self.device_id, self.boot_id, self.sequence_number)

    @property
    def observation_id(self) -> str:
        """Return a stable ID for repeated delivery of the same boot/sequence."""
        identity = "\0".join(
            (self.node_id, self.device_id, self.boot_id, str(self.sequence_number))
        )
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def energy_raw_v1_subscription_topic(prefix: str, node_id: str) -> str:
    """Return the per-node Energy hardware subscription filter."""
    if not prefix or "/" in prefix:
        raise ValueError("MQTT topic prefix must be a single non-empty segment")
    if not _SEGMENT_PATTERN.fullmatch(node_id):
        raise ValueError("Energy node ID is not a valid MQTT topic segment")
    return f"{prefix}/energy/{node_id}/+/raw/v1"


def is_energy_raw_v1_topic(topic: str, prefix: str = "urjasetu") -> bool:
    """Return whether a topic has the Energy raw-v1 topic shape."""
    parts = topic.split("/")
    return (
        len(parts) == 6
        and parts[0] == prefix
        and parts[1] == "energy"
        and _SEGMENT_PATTERN.fullmatch(parts[2]) is not None
        and _SEGMENT_PATTERN.fullmatch(parts[3]) is not None
        and parts[4:] == ["raw", "v1"]
    )


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise EnergyRawV1Error(f"Duplicate JSON field '{key}'")
        result[key] = value
    return result


def _required(payload: dict[str, Any], key: str) -> Any:
    if key not in payload:
        raise EnergyRawV1Error(f"Missing required field '{key}'")
    return payload[key]


def _text(payload: dict[str, Any], key: str) -> str:
    value = _required(payload, key)
    if not isinstance(value, str) or not value:
        raise EnergyRawV1Error(f"Field '{key}' must be a non-empty string")
    return value


def _boolean(payload: dict[str, Any], key: str) -> bool:
    value = _required(payload, key)
    if type(value) is not bool:
        raise EnergyRawV1Error(f"Field '{key}' must be a boolean")
    return value


def _integer(
    payload: dict[str, Any],
    key: str,
    *,
    minimum: int = 0,
    maximum: int | None = None,
) -> int:
    value = _required(payload, key)
    if type(value) is not int or value < minimum:
        raise EnergyRawV1Error(f"Field '{key}' must be an integer >= {minimum}")
    if maximum is not None and value > maximum:
        raise EnergyRawV1Error(f"Field '{key}' exceeds its maximum value")
    return value


def _finite_number(payload: dict[str, Any], key: str) -> float:
    value = _required(payload, key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EnergyRawV1Error(f"Field '{key}' must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise EnergyRawV1Error(f"Field '{key}' must be a finite number")
    return number


def _capture_timestamp(payload: dict[str, Any]) -> datetime:
    raw_timestamp = _text(payload, "capture_timestamp")
    try:
        parsed = datetime.fromisoformat(raw_timestamp.replace("Z", "+00:00"))
    except ValueError as exc:
        raise EnergyRawV1Error(
            "Field 'capture_timestamp' must be an ISO-8601 timestamp"
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise EnergyRawV1Error(
            "Field 'capture_timestamp' must include a timezone"
        )
    return parsed.astimezone(timezone.utc)


def _decode_measurements(
    payload: dict[str, Any], *, measurement_valid: bool
) -> tuple[float | None, float | None, float | None, float | None]:
    raw_values = {key: _required(payload, key) for key in _MEASUREMENT_FIELDS}
    if not measurement_valid:
        if any(value is not None for value in raw_values.values()):
            raise EnergyRawV1Error(
                "Invalid INA219 measurements must be null, not zero or stale values"
            )
        return None, None, None, None

    if any(value is None for value in raw_values.values()):
        raise EnergyRawV1Error(
            "Valid INA219 measurements must provide every measurement field"
        )
    bus_voltage_v = _finite_number(payload, "bus_voltage_v")
    shunt_voltage_mv = _finite_number(payload, "shunt_voltage_mv")
    current_a = _finite_number(payload, "current_a")
    power_w = _finite_number(payload, "power_w")

    if not 0.0 <= bus_voltage_v <= ENERGY_RAW_V1_MAX_BUS_VOLTAGE_V:
        raise EnergyRawV1Error("Field 'bus_voltage_v' is outside the 5 V system range")
    if abs(shunt_voltage_mv) > ENERGY_RAW_V1_MAX_SHUNT_VOLTAGE_MV:
        raise EnergyRawV1Error("Field 'shunt_voltage_mv' exceeds INA219 range")
    if abs(current_a) > ENERGY_RAW_V1_MAX_CURRENT_A:
        raise EnergyRawV1Error("Field 'current_a' exceeds the standard GY-219 range")

    maximum_power_w = bus_voltage_v * abs(current_a)
    tolerance_w = max(
        ENERGY_RAW_V1_POWER_CONSISTENCY_TOLERANCE_W,
        maximum_power_w * 0.1,
    )
    if abs(power_w) > maximum_power_w + tolerance_w:
        raise EnergyRawV1Error(
            "Field 'power_w' is inconsistent with bus voltage and current"
        )
    return bus_voltage_v, shunt_voltage_mv, current_a, power_w


def decode_energy_raw_v1(
    topic: str,
    payload_bytes: bytes | bytearray,
    *,
    topic_prefix: str = "urjasetu",
    expected_node_id: str | None = None,
    expected_device_id: str | None = None,
) -> DecodedEnergyRawV1:
    """Validate one Energy raw-v1 message without creating a SensorReading."""
    if not is_energy_raw_v1_topic(topic, topic_prefix):
        raise EnergyRawV1Error("MQTT topic is not an Energy raw-v1 topic")
    if len(payload_bytes) > ENERGY_RAW_V1_MAX_PAYLOAD_BYTES:
        raise EnergyRawV1Error("Energy raw-v1 payload exceeds the size limit")

    topic_parts = topic.split("/")
    topic_node_id, topic_device_id = topic_parts[2], topic_parts[3]
    if expected_node_id is not None and topic_node_id != expected_node_id:
        raise EnergyRawV1Error("MQTT topic node ID does not match this edge node")
    if expected_device_id is not None and topic_device_id != expected_device_id:
        raise EnergyRawV1Error("MQTT topic device ID does not match the configured device")

    try:
        payload = json.loads(
            bytes(payload_bytes).decode("utf-8"),
            object_pairs_hook=_unique_object,
        )
    except EnergyRawV1Error:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EnergyRawV1Error("Energy raw-v1 payload must be valid UTF-8 JSON") from exc
    if not isinstance(payload, dict):
        raise EnergyRawV1Error("Energy raw-v1 payload must be a JSON object")

    missing_fields = _REQUIRED_FIELDS - payload.keys()
    if missing_fields:
        raise EnergyRawV1Error(
            f"Missing required fields: {', '.join(sorted(missing_fields))}"
        )
    unexpected_fields = payload.keys() - _REQUIRED_FIELDS
    if unexpected_fields:
        raise EnergyRawV1Error(
            f"Unexpected fields: {', '.join(sorted(unexpected_fields))}"
        )

    schema_version = _text(payload, "schema_version")
    if schema_version != ENERGY_RAW_V1_SCHEMA_VERSION:
        raise EnergyRawV1Error("Unsupported Energy raw-v1 schema version")
    node_id = _text(payload, "node_id")
    device_id = _text(payload, "device_id")
    if not _SEGMENT_PATTERN.fullmatch(node_id):
        raise EnergyRawV1Error("Payload node_id is not a valid MQTT topic segment")
    if not _SEGMENT_PATTERN.fullmatch(device_id):
        raise EnergyRawV1Error("Payload device_id is not a valid MQTT topic segment")
    if node_id != topic_node_id or device_id != topic_device_id:
        raise EnergyRawV1Error("Payload identifiers do not match the MQTT topic")

    boot_id = _text(payload, "boot_id")
    if not _BOOT_ID_PATTERN.fullmatch(boot_id):
        raise EnergyRawV1Error("Field 'boot_id' must be a 64-bit hexadecimal ID")
    sequence_number = _integer(
        payload,
        "sequence_number",
        maximum=ENERGY_RAW_V1_MAX_SEQUENCE_NUMBER,
    )
    capture_timestamp = _capture_timestamp(payload)
    measurement_valid = _boolean(payload, "measurement_valid")
    is_simulated = _boolean(payload, "is_simulated")
    relay_1_state = _boolean(payload, "relay_1_state")
    relay_2_state = _boolean(payload, "relay_2_state")
    (
        bus_voltage_v,
        shunt_voltage_mv,
        current_a,
        power_w,
    ) = _decode_measurements(payload, measurement_valid=measurement_valid)

    return DecodedEnergyRawV1(
        schema_version=schema_version,
        node_id=node_id,
        device_id=device_id,
        boot_id=boot_id,
        sequence_number=sequence_number,
        capture_timestamp=capture_timestamp,
        bus_voltage_v=bus_voltage_v,
        shunt_voltage_mv=shunt_voltage_mv,
        current_a=current_a,
        power_w=power_w,
        relay_1_state=relay_1_state,
        relay_2_state=relay_2_state,
        measurement_valid=measurement_valid,
        is_simulated=is_simulated,
    )
