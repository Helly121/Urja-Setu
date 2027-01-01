"""Decoder for raw Industrial ESP32 MQTT blocks."""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import re
from typing import Any

import numpy as np

from .industrial_contract import (
    INDUSTRIAL_COUNTS_PER_G,
    INDUSTRIAL_RAW_METADATA_KEY,
    INDUSTRIAL_SAMPLE_COUNT,
    INDUSTRIAL_SAMPLE_RATE_HZ,
    calculate_industrial_vibration_block,
)
from sensors.schemas import SensorReading

INDUSTRIAL_RAW_V2_SCHEMA = "industrial.raw.v2"
INDUSTRIAL_RAW_V2_SAMPLE_COUNT = INDUSTRIAL_SAMPLE_COUNT
INDUSTRIAL_RAW_V2_SAMPLE_RATE_HZ = INDUSTRIAL_SAMPLE_RATE_HZ
INDUSTRIAL_RAW_V2_SAMPLE_PERIOD_US = 1_000_000 // INDUSTRIAL_SAMPLE_RATE_HZ
INDUSTRIAL_RAW_V2_COUNTS_PER_G = INDUSTRIAL_COUNTS_PER_G
INDUSTRIAL_RAW_V2_MAX_PAYLOAD_BYTES = 10240
RAW_BLOCK_DEDUP_CACHE_SIZE = 4096

_SEGMENT_PATTERN = re.compile(r"[A-Za-z0-9_-]+\Z")
_BOOT_ID_PATTERN = re.compile(r"(?:[0-9A-Fa-f]{8}|[0-9A-Fa-f]{16})\Z")


class IndustrialRawV2Error(ValueError):
    """A raw-v2 topic or payload does not match the firmware contract."""


@dataclass(frozen=True)
class DecodedIndustrialRawV2:
    reading: SensorReading
    boot_id: str
    block_seq: int


def industrial_raw_v2_subscription_topic(prefix: str, node_id: str) -> str:
    """Return the per-node subscription filter for raw-v2 hardware blocks."""
    if not prefix or "/" in prefix:
        raise ValueError("MQTT topic prefix must be a single non-empty segment")
    if not _SEGMENT_PATTERN.fullmatch(node_id):
        raise ValueError("Industrial node ID is not a valid MQTT topic segment")
    return f"{prefix}/industrial/{node_id}/+/raw/v2"


def is_industrial_raw_v2_topic(topic: str, prefix: str) -> bool:
    parts = topic.split("/")
    return (
        len(parts) == 6
        and parts[0] == prefix
        and parts[1] == "industrial"
        and _SEGMENT_PATTERN.fullmatch(parts[2]) is not None
        and _SEGMENT_PATTERN.fullmatch(parts[3]) is not None
        and parts[4:] == ["raw", "v2"]
    )


def _required(payload: dict[str, Any], key: str) -> Any:
    if key not in payload:
        raise IndustrialRawV2Error(f"Missing required field '{key}'")
    return payload[key]


def _integer(payload: dict[str, Any], key: str, *, minimum: int = 0) -> int:
    value = _required(payload, key)
    if type(value) is not int or value < minimum:
        raise IndustrialRawV2Error(f"Field '{key}' must be an integer >= {minimum}")
    return value


def _boolean(payload: dict[str, Any], key: str) -> bool:
    value = _required(payload, key)
    if type(value) is not bool:
        raise IndustrialRawV2Error(f"Field '{key}' must be a boolean")
    return value


def _text(payload: dict[str, Any], key: str) -> str:
    value = _required(payload, key)
    if not isinstance(value, str) or not value:
        raise IndustrialRawV2Error(f"Field '{key}' must be a non-empty string")
    return value


def _finite_number(payload: dict[str, Any], key: str) -> float:
    value = _required(payload, key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise IndustrialRawV2Error(f"Field '{key}' must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise IndustrialRawV2Error(f"Field '{key}' must be a finite number")
    return result


def _sensor_value(
    payload: dict[str, Any],
    *,
    valid_key: str,
    value_key: str,
    age_key: str,
    minimum: float | None = None,
    maximum: float | None = None,
) -> tuple[bool, float | None, int | None]:
    valid = _boolean(payload, valid_key)
    raw_value = _required(payload, value_key)
    raw_age = _required(payload, age_key)
    if not valid:
        if raw_value is not None or raw_age is not None:
            raise IndustrialRawV2Error(
                f"Invalid sensor fields '{value_key}' and '{age_key}' must be null"
            )
        return False, None, None

    value = _finite_number(payload, value_key)
    age = _integer(payload, age_key)
    if minimum is not None and value < minimum:
        raise IndustrialRawV2Error(f"Field '{value_key}' is below its valid range")
    if maximum is not None and value > maximum:
        raise IndustrialRawV2Error(f"Field '{value_key}' is above its valid range")
    return True, value, age


def _derive_vibration_metrics(samples_g: np.ndarray) -> dict[str, float | None]:
    block = calculate_industrial_vibration_block(samples_g)
    return {
        "vibration_rms": block.rms_g,
        "vibration_std": block.std_g,
        "vibration_max": block.peak_g,
        "vibration_kurtosis": block.pearson_kurtosis,
        "vibration_spectral_energy": block.spectral_energy,
        "vibration_dominant_bin_ratio": block.dominant_bin_ratio,
        "vibration_high_frequency_ratio": block.high_frequency_ratio,
        "vibration_spectral_entropy": block.spectral_entropy,
    }


def decode_industrial_raw_v2(
    topic: str,
    payload_bytes: bytes | bytearray,
    *,
    topic_prefix: str,
    expected_node_id: str,
    received_at: datetime | None = None,
) -> DecodedIndustrialRawV2:
    """Validate and convert one firmware raw-v2 block to a canonical reading."""
    if not is_industrial_raw_v2_topic(topic, topic_prefix):
        raise IndustrialRawV2Error("MQTT topic is not an Industrial raw-v2 topic")
    topic_parts = topic.split("/")
    topic_node_id, topic_device_id = topic_parts[2], topic_parts[3]
    if topic_node_id != expected_node_id:
        raise IndustrialRawV2Error("MQTT topic node ID does not match this edge node")
    if len(payload_bytes) > INDUSTRIAL_RAW_V2_MAX_PAYLOAD_BYTES:
        raise IndustrialRawV2Error("Raw-v2 payload exceeds the firmware buffer limit")

    try:
        payload = json.loads(bytes(payload_bytes).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IndustrialRawV2Error("Raw-v2 payload must be valid UTF-8 JSON") from exc
    if not isinstance(payload, dict):
        raise IndustrialRawV2Error("Raw-v2 payload must be a JSON object")

    if _text(payload, "schema") != INDUSTRIAL_RAW_V2_SCHEMA:
        raise IndustrialRawV2Error("Unsupported Industrial telemetry schema")
    node_id = _text(payload, "node_id")
    device_id = _text(payload, "device_id")
    if node_id != topic_node_id or device_id != topic_device_id:
        raise IndustrialRawV2Error("Payload identifiers do not match the MQTT topic")

    block_seq = _integer(payload, "block_seq")
    capture_start_mono_us_est = _integer(payload, "capture_start_mono_us_est")
    sample_rate_hz = _integer(payload, "sample_rate_hz", minimum=1)
    sample_period_us = _integer(payload, "sample_period_us", minimum=1)
    sample_count = _integer(payload, "sample_count", minimum=1)
    if (
        sample_rate_hz != INDUSTRIAL_RAW_V2_SAMPLE_RATE_HZ
        or sample_period_us != INDUSTRIAL_RAW_V2_SAMPLE_PERIOD_US
        or sample_rate_hz * sample_period_us != 1_000_000
    ):
        raise IndustrialRawV2Error("Raw-v2 sample rate/period does not match firmware")
    if sample_count != INDUSTRIAL_RAW_V2_SAMPLE_COUNT:
        raise IndustrialRawV2Error("Raw-v2 block must contain exactly 1024 samples")
    if _text(payload, "axis_order") != "xyz":
        raise IndustrialRawV2Error("Raw-v2 axis order must be xyz")
    if _integer(payload, "accel_range_g", minimum=1) != 4:
        raise IndustrialRawV2Error("Raw-v2 accelerometer range must be 4 g")
    counts_per_g = _integer(payload, "counts_per_g", minimum=1)
    if counts_per_g != INDUSTRIAL_RAW_V2_COUNTS_PER_G:
        raise IndustrialRawV2Error("Raw-v2 counts-per-g does not match firmware")
    if _text(payload, "encoding") != "base64-int16-le-interleaved-xyz":
        raise IndustrialRawV2Error("Unsupported raw-v2 sample encoding")
    if _boolean(payload, "is_simulated"):
        raise IndustrialRawV2Error("Industrial raw-v2 hardware data cannot be simulated")
    if _text(payload, "provenance") != "hardware":
        raise IndustrialRawV2Error("Industrial raw-v2 provenance must be hardware")
    boot_id = _text(payload, "boot_id")
    if _BOOT_ID_PATTERN.fullmatch(boot_id) is None:
        raise IndustrialRawV2Error("Raw-v2 boot_id must be eight hexadecimal digits")

    encoded_samples = _text(payload, "samples_b64")
    try:
        sample_bytes = base64.b64decode(encoded_samples, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise IndustrialRawV2Error("samples_b64 is not valid base64") from exc
    expected_sample_bytes = sample_count * 3 * 2
    if len(sample_bytes) != expected_sample_bytes:
        raise IndustrialRawV2Error(
            "Decoded sample byte length does not match sample_count"
        )
    samples_g = (
        np.frombuffer(sample_bytes, dtype="<i2")
        .reshape(sample_count, 3)
        .astype(np.float64)
        / counts_per_g
    )
    vibration = _derive_vibration_metrics(samples_g)

    temperature_valid, temperature, temperature_age = _sensor_value(
        payload,
        valid_key="temperature_valid",
        value_key="temperature_c",
        age_key="temperature_age_ms",
        minimum=-55.0,
        maximum=125.0,
    )
    rpm_valid, rpm, rpm_age = _sensor_value(
        payload,
        valid_key="rpm_valid",
        value_key="rpm",
        age_key="rpm_age_ms",
        minimum=0.0,
    )
    if rpm_valid and rpm == 0.0:
        raise IndustrialRawV2Error("A valid RPM reading must be greater than zero")

    calibration_valid = _boolean(payload, "accel_calibration_valid")
    raw_bias = _required(payload, "accel_bias_g")
    if not isinstance(raw_bias, list) or len(raw_bias) != 3:
        raise IndustrialRawV2Error("accel_bias_g must contain three axis values")
    if calibration_valid:
        accel_bias = [
            _finite_number({"bias": value}, "bias") for value in raw_bias
        ]
    else:
        if raw_bias != [None, None, None]:
            raise IndustrialRawV2Error(
                "Uncalibrated raw-v2 blocks must use null acceleration biases"
            )
        accel_bias = raw_bias

    counters = {
        key: _integer(payload, key)
        for key in (
            "accepted_tach_pulses",
            "fifo_overflow_total",
            "fifo_read_failures_total",
            "dropped_samples_total",
            "dropped_blocks_total",
            "publish_failures_total",
        )
    }
    timestamp = received_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    else:
        timestamp = timestamp.astimezone(timezone.utc)

    metrics: dict[str, float | None] = {
        **vibration,
        "temperature": temperature,
        "rpm": rpm,
    }
    metadata = {
        INDUSTRIAL_RAW_METADATA_KEY: {
            "boot_id": boot_id,
            "block_seq": block_seq,
            "sequence_gap_before": 0,
            "capture_start_mono_us_est": capture_start_mono_us_est,
            "timestamp_semantics": "estimated_monotonic",
            "sample_rate_hz": sample_rate_hz,
            "sample_period_us": sample_period_us,
            "sample_count": sample_count,
            "accel_calibration_valid": calibration_valid,
            "accel_bias_g": accel_bias,
            "temperature_valid": temperature_valid,
            "temperature_age_ms": temperature_age,
            "rpm_valid": rpm_valid,
            "rpm_age_ms": rpm_age,
            **counters,
            "received_at": timestamp.isoformat(),
        }
    }
    reading = SensorReading(
        node_id=node_id,
        vertical="industrial",
        device_id=device_id,
        ts=timestamp,
        metrics=metrics,
        quality_flag=(
            "ok" if temperature_valid and rpm_valid else "sensor_dropout"
        ),
        is_simulated=False,
        metadata=metadata,
    )
    return DecodedIndustrialRawV2(
        reading=reading,
        boot_id=boot_id,
        block_seq=block_seq,
    )
