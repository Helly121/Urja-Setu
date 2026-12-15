"""
Simulated Energy (Smart-Meter) Telemetry Generator for UrjaSetu.
Reuses diurnal load curve generation and tamper injection from src/fl_pipeline/dataset.py.
All readings are SIMULATED.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import numpy as np

from src.fl_pipeline.dataset import generate_diurnal_curve, inject_anomaly
from .config import PlatformConfig, load_platform_config
from .control import ActuatorRegistry, FaultRegistry
from .schemas import QualityFlag, SensorReading


@dataclass
class _MeterState:
    node_id: str
    device_id: str
    profile_type: str
    base_curve_24h: np.ndarray
    scale_kw: float
    rng: np.random.Generator
    tamper_cache: dict[str, np.ndarray] = field(default_factory=dict)


class EnergySimulator:
    """Simulates smart-meter telemetry across India's 5 regional grid enclaves."""

    def __init__(
        self,
        config: PlatformConfig | None = None,
        fault_registry: FaultRegistry | None = None,
        actuator_registry: ActuatorRegistry | None = None,
        seed: int | None = None,
    ) -> None:
        self._config = config or load_platform_config()
        self._ecfg = self._config.verticals.energy
        self._fault_registry = fault_registry or FaultRegistry(self._config)
        self._actuator_registry = actuator_registry or ActuatorRegistry()
        self._seed = self._config.platform.seed if seed is None else seed
        self._rng = np.random.default_rng(self._seed)
        self._meters: list[_MeterState] = []
        self._init_meters()

    def _init_meters(self) -> None:
        for node_id, node_cfg in self._ecfg.nodes.items():
            for idx in range(1, self._ecfg.meters_per_node + 1):
                device_id = f"MTR-{node_id}-{idx:03d}"
                meter_seed = int(self._rng.integers(0, 2**31 - 1))
                meter_rng = np.random.default_rng(meter_seed)
                base_curve = generate_diurnal_curve(
                    hours=24,
                    profile_type=node_cfg.profile_type,
                    rng=meter_rng,
                )
                scale = float(max(0.5, meter_rng.normal(node_cfg.base_load_mean, node_cfg.base_load_std)))
                self._meters.append(
                    _MeterState(
                        node_id=node_id,
                        device_id=device_id,
                        profile_type=node_cfg.profile_type,
                        base_curve_24h=base_curve,
                        scale_kw=scale,
                        rng=meter_rng,
                    )
                )

    @property
    def device_ids(self) -> list[tuple[str, str]]:
        """Return list of (node_id, device_id) pairs."""
        return [(m.node_id, m.device_id) for m in self._meters]

    def _get_hourly_curve(self, meter: _MeterState, fault: str | None) -> np.ndarray:
        raw_24h = meter.base_curve_24h * meter.scale_kw
        if fault is None:
            return raw_24h
        if fault not in meter.tamper_cache:
            tamper_rng = np.random.default_rng(int(self._seed) + abs(hash((meter.device_id, fault))) % 100000)
            meter.tamper_cache[fault] = inject_anomaly(raw_24h, fault, tamper_rng)
        return meter.tamper_cache[fault]

    def step(
        self,
        sim_time_s: float,
        dt_s: float = 60.0,
        ts: datetime | None = None,
        fault_clock_s: float | None = None,
    ) -> list[SensorReading]:
        """Advance energy simulation by one tick and emit SensorReadings for all meters."""
        del dt_s  # Diurnal load is evaluated as a function of simulated time-of-day
        obs_ts = ts or datetime.now(timezone.utc)
        hour_float = (sim_time_s / 3600.0) % 24.0
        h0 = int(hour_float) % 24
        h1 = (h0 + 1) % 24
        frac = hour_float - int(hour_float)

        readings: list[SensorReading] = []
        for meter in self._meters:
            active_fault = self._fault_registry.get_active_fault(
                "energy",
                meter.node_id,
                meter.device_id,
                now_s=fault_clock_s,
            )
            active_act = self._actuator_registry.get_active_actuator(
                "energy",
                meter.node_id,
                meter.device_id,
                now_s=fault_clock_s,
            )
            curve = self._get_hourly_curve(meter, active_fault)
            load_kw = float((1.0 - frac) * curve[h0] + frac * curve[h1])
            jitter = float(meter.rng.normal(0.0, 0.015 * max(load_kw, 0.1)))
            load_kw = max(0.0, load_kw + jitter)
            if active_act is not None and active_act.command_type == "isolate_feeder":
                load_kw = 0.0

            peak_kw = float(np.max(meter.base_curve_24h * meter.scale_kw)) + 1e-6
            norm_load = float(np.clip(load_kw / peak_kw, 0.0, 2.5))
            voltage_v = float(
                self._ecfg.base_voltage_v
                + meter.rng.normal(0.0, self._ecfg.voltage_jitter_v)
            )
            pf = float(
                np.clip(
                    self._ecfg.nominal_power_factor + meter.rng.normal(0.0, 0.015),
                    0.5,
                    1.0,
                )
            )

            quality: QualityFlag = "fault_injected" if active_fault else "simulated"
            meta: dict[str, object] = {
                "profile_type": meter.profile_type,
                "simulation_note": "Simulated smart-meter stream via dataset.py diurnal model",
            }
            if active_act is not None:
                meta["actuator_active"] = active_act.command_type
                meta["actuator_params"] = active_act.params
            readings.append(
                SensorReading(
                    schema_version=self._config.platform.schema_version,
                    node_id=meter.node_id,
                    vertical="energy",
                    device_id=meter.device_id,
                    ts=obs_ts,
                    metrics={
                        "load_kw": round(load_kw, 4),
                        "normalized_load": round(norm_load, 4),
                        "voltage_v": round(voltage_v, 2),
                        "power_factor": round(pf, 3),
                        "hour_of_day": round(hour_float, 2),
                    },
                    quality_flag=quality,
                    is_simulated=True,
                    fault_active=active_fault,
                    metadata=meta,
                )
            )
        return readings
