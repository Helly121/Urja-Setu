"""
Versioned Pydantic schemas and MQTT topic conventions for UrjaSetu telemetry.
All emitted telemetry carries is_simulated=True to distinguish simulated streams from hardware.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator


SCHEMA_VERSION = "1.0.0"

Vertical = Literal["energy", "industrial", "civic"]
QualityFlag = Literal[
    "ok",
    "simulated",
    "degraded",
    "fault_injected",
    "sensor_dropout",
    "missing",
    "out_of_range",
]
MetricValue = float | int | str | bool | None


class SensorReading(BaseModel):
    """Canonical telemetry payload published to urjasetu/{vertical}/{node_id}/{device_id}/telemetry."""

    schema_version: str = Field(default=SCHEMA_VERSION, description="Payload schema version")
    node_id: str = Field(..., min_length=1, description="Edge enclave / site identifier")
    vertical: Vertical = Field(..., description="Domain vertical: energy, industrial, or civic")
    device_id: str = Field(..., min_length=1, description="Simulated sensor or machine identifier")
    ts: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC ISO-8601 observation timestamp",
    )
    metrics: dict[str, MetricValue] = Field(
        default_factory=dict,
        description="Domain-specific telemetry readings",
    )
    quality_flag: QualityFlag = Field(
        default="simulated",
        description="Telemetry quality / fault state",
    )
    is_simulated: bool = Field(
        default=True,
        description="Always True in simulation mode; marks data as simulated",
    )
    fault_active: str | None = Field(
        default=None,
        description="Active injected fault name if any",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional contextual metadata (e.g. location, subsystem)",
    )

    @field_validator("node_id", "device_id")
    @classmethod
    def _no_mqtt_wildcards(cls, v: str) -> str:
        if any(ch in v for ch in ("/", "+", "#", " ")):
            raise ValueError(f"Identifier '{v}' cannot contain MQTT wildcards or slashes")
        return v

    @field_validator("ts")
    @classmethod
    def _ensure_tz_aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            return v.replace(tzinfo=timezone.utc)
        return v.astimezone(timezone.utc)


class FaultInjectionRequest(BaseModel):
    """Request payload for POST /inject fault-injection endpoint."""

    vertical: Vertical
    node_id: str = Field(..., min_length=1)
    device_id: str = Field(..., min_length=1)
    fault: str = Field(..., min_length=1)
    duration: float = Field(..., gt=0, description="Fault duration in seconds")


class FaultInjectionStatus(BaseModel):
    """Active or cleared fault status returned by control API."""

    vertical: Vertical
    node_id: str
    device_id: str
    fault: str
    duration_s: float
    remaining_s: float
    started_at: datetime
    expires_at: datetime
    is_simulated: bool = True


class FaultCommand(BaseModel):
    """Control-plane MQTT command distributed to running simulator subprocesses."""

    action: Literal["inject", "clear"]
    vertical: Vertical
    node_id: str
    device_id: str
    fault: str = ""
    duration_s: float = 0.0
    issued_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PartitionRequest(BaseModel):
    """Request payload for POST /partition network-partition demo switch."""

    node_id: str = Field(..., min_length=1, description="Target edge node_id or '*' for all nodes")
    partitioned: bool = Field(..., description="True to cut uplink, False to restore uplink")


class PartitionCommand(BaseModel):
    """Control-plane MQTT command toggling simulated uplink partition on edge nodes."""

    node_id: str
    partitioned: bool
    issued_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


ActuatorType = Literal[
    "stop_motor",
    "reduce_load",
    "resume_machine",
    "update_signal_timing",
    "dim_streetlights",
    "schedule_water_pump",
    "isolate_feeder",
    "flag_inspection",
]


class ActuatorCommand(BaseModel):
    """Closed-loop actuator command issued by the control plane to simulators."""

    command_id: str = Field(..., min_length=1)
    decision_id: str | None = None
    vertical: Vertical
    node_id: str = Field(..., min_length=1)
    device_id: str = Field(..., min_length=1)
    command_type: ActuatorType
    params: dict[str, Any] = Field(default_factory=dict)
    duration_s: float = Field(default=300.0, gt=0.0)
    issued_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    is_simulated: bool = True


class ActuatorStatus(BaseModel):
    """Active actuator state returned by simulator control or registry."""

    command_id: str
    decision_id: str | None = None
    vertical: Vertical
    node_id: str
    device_id: str
    command_type: ActuatorType
    params: dict[str, Any] = Field(default_factory=dict)
    remaining_s: float
    issued_at: datetime
    expires_at: datetime
    is_simulated: bool = True


def build_telemetry_topic(
    vertical: Vertical,
    node_id: str,
    device_id: str,
    prefix: str = "urjasetu",
) -> str:
    """Build canonical MQTT topic: urjasetu/{vertical}/{node_id}/{device_id}/telemetry."""
    return f"{prefix}/{vertical}/{node_id}/{device_id}/telemetry"


def parse_telemetry_topic(topic: str, expected_prefix: str = "urjasetu") -> dict[str, str]:
    """Parse and validate a canonical telemetry MQTT topic."""
    parts = topic.split("/")
    if len(parts) != 5 or parts[0] != expected_prefix or parts[4] != "telemetry":
        raise ValueError(
            f"Invalid telemetry topic '{topic}'. Expected '{expected_prefix}/{{vertical}}/{{node_id}}/{{device_id}}/telemetry'."
        )
    vertical = parts[1]
    if vertical not in ("energy", "industrial", "civic"):
        raise ValueError(f"Unsupported vertical '{vertical}' in topic '{topic}'.")
    return {
        "prefix": parts[0],
        "vertical": vertical,
        "node_id": parts[2],
        "device_id": parts[3],
    }
