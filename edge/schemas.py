"""
Pydantic schemas and privacy guardrails for Edge AI outbound payloads.
Raw sensor metrics must NEVER appear in outbound edge-output payloads.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from pydantic import BaseModel, Field

from sensors.schemas import SCHEMA_VERSION, Vertical


FORBIDDEN_RAW_FIELDS: frozenset[str] = frozenset(
    {
        "metrics",
        "raw_readings",
        "raw_payload",
        "hourly_load",
        "load_kw",
        "normalized_load",
        "voltage_v",
        "vibration_rms",
        "vibration_kurtosis",
        "motor_current",
        "temperature",
        "rpm",
        "vehicles_per_lane",
        "queue_length",
        "avg_speed_kmph",
        "power_draw_kw",
        "inflow_lpm",
        "outflow_lpm",
        "tank_level_pct",
    }
)


def find_forbidden_raw_fields(payload: Any, prefix: str = "") -> list[str]:
    """Recursively scan a JSON-serializable structure for forbidden raw-reading field names."""
    violations: list[str] = []
    if isinstance(payload, dict):
        for key, value in payload.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            if str(key) in FORBIDDEN_RAW_FIELDS:
                violations.append(path)
            violations.extend(find_forbidden_raw_fields(value, path))
    elif isinstance(payload, list):
        for idx, item in enumerate(payload):
            violations.extend(find_forbidden_raw_fields(item, f"{prefix}[{idx}]"))
    return violations


def assert_no_raw_fields(payload: dict[str, Any]) -> None:
    """Raise ValueError if any raw telemetry key leaks into an outbound payload."""
    violations = find_forbidden_raw_fields(payload)
    if violations:
        raise ValueError(f"Privacy violation: raw telemetry fields found in outbound payload: {violations}")


class EdgeOutput(BaseModel):
    """Derived edge-inference output published to urjasetu/{vertical}/{node_id}/edge-output."""

    schema_version: str = Field(default=SCHEMA_VERSION)
    idempotency_key: str = Field(..., min_length=8)
    node_id: str
    vertical: Vertical
    device_id: str
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    anomaly_score: float = Field(..., ge=0.0, le=1.0)
    alert_triggered: bool
    severity: Literal["normal", "warning", "critical"]
    health_score: float = Field(..., ge=0.0, le=100.0)
    inference_latency_ms: float = Field(..., ge=0.0)
    model_version: str
    window_samples: int = Field(..., ge=1)
    quality_status: str
    alert_reason: str | None = None
    is_simulated: bool = True


class ModelUpdatePayload(BaseModel):
    """Privacy-preserving FL model update metadata buffered during partitions."""

    schema_version: str = Field(default=SCHEMA_VERSION)
    idempotency_key: str = Field(..., min_length=8)
    node_id: str
    vertical: Vertical
    fl_round: int = Field(..., ge=0)
    sample_count: int = Field(..., ge=0)
    weight_delta_l2_norm: float = Field(..., ge=0.0)
    clipped: bool
    model_version: str
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    is_simulated: bool = True


class NodeHeartbeat(BaseModel):
    """Edge node health, resource utilization, and buffer status."""

    schema_version: str = Field(default=SCHEMA_VERSION)
    node_id: str
    vertical: Vertical
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    cpu_percent: float = Field(..., ge=0.0)
    memory_mb: float = Field(..., ge=0.0)
    memory_budget_mb: int = Field(..., gt=0)
    cpus_budget: float = Field(..., gt=0.0)
    resource_profile: str
    inference_latency_p50_ms: float = Field(..., ge=0.0)
    inference_latency_p95_ms: float = Field(..., ge=0.0)
    queue_depth: int = Field(..., ge=0)
    industrial_observation_count: int = Field(default=0, ge=0)
    model_version: str
    inference_status: Literal["available", "unavailable"] = "available"
    last_fl_round: int = Field(..., ge=0)
    status: Literal["online", "offline_buffered"]
    local_alerts_count: int = Field(..., ge=0)
    is_simulated: bool = True


def build_edge_output_topic(vertical: Vertical, node_id: str, prefix: str = "urjasetu") -> str:
    """Canonical outbound derived topic: urjasetu/{vertical}/{node_id}/edge-output."""
    return f"{prefix}/{vertical}/{node_id}/edge-output"


def build_heartbeat_topic(vertical: Vertical, node_id: str, prefix: str = "urjasetu") -> str:
    """Canonical edge heartbeat topic: urjasetu/{vertical}/{node_id}/heartbeat."""
    return f"{prefix}/{vertical}/{node_id}/heartbeat"


def build_model_update_topic(vertical: Vertical, node_id: str, prefix: str = "urjasetu") -> str:
    """Canonical FL model-update topic: urjasetu/{vertical}/{node_id}/model-update."""
    return f"{prefix}/{vertical}/{node_id}/model-update"


class ModelAvailableManifest(BaseModel):
    """Notification pushed after an FL round so edge nodes verify SHA-256 and hot-swap ONNX."""

    schema_version: str = Field(default=SCHEMA_VERSION)
    vertical: Vertical
    fl_round: int = Field(..., ge=1)
    onnx_path: str
    sha256: str = Field(..., min_length=64, max_length=64)
    model_version: str
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    is_simulated: bool = True
