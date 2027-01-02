from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


Scenario = Literal["normal", "pipeline_leak", "low_reservoir", "pump_failure", "water_quality", "summer_scarcity"]


class SimulationControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    random_seed: int = Field(default=2027, ge=0, le=2**31 - 1)
    speed: float = Field(default=10.0, ge=0.25, le=60.0)
    scenario: Scenario = "normal"


class SimulationSpeed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    speed: float = Field(ge=0.25, le=60.0)


class SimulationScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Scenario


class AlertAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=500)


class WaterReading(BaseModel):
    reading_id: int
    simulation_id: str
    sensor_id: str
    asset_id: str
    timestamp: datetime
    value: float
    unit: str
    quality_status: Literal["good", "warning", "invalid"]
    source_type: Literal["simulated"] = "simulated"
    is_simulated: Literal[True] = True


class WaterAlert(BaseModel):
    alert_id: str
    simulation_id: str
    anomaly_type: str
    asset_id: str
    zone_id: str | None = None
    severity: Literal["low", "moderate", "high", "critical"]
    evidence: dict[str, Any]
    detection_method: Literal["rule_based", "statistical", "ml_based"]
    status: Literal["open", "acknowledged", "resolved", "dismissed"]
    timestamp: datetime
    updated_at: datetime
    is_simulated: Literal[True] = True


class WaterRecommendation(BaseModel):
    recommendation_id: str
    alert_id: str
    asset_id: str
    severity: str
    triggering_measurement: dict[str, Any]
    reason: str
    action: str
    status: Literal["open", "acknowledged", "resolved", "dismissed"]
    created_at: datetime
    is_simulated: Literal[True] = True
