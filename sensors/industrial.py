"""
Simulated Industrial IIoT Telemetry Generator for UrjaSetu (Amravati MIDC setting).
Models 3 factories with motors, pumps, and CNC machines, physics-inspired degradation,
fault injection (bearing_wear, overload, imbalance, sensor_dropout), and hidden RUL ground truth.
All telemetry is SIMULATED.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
import numpy as np

from .config import MachineProfileConfig, PlatformConfig, load_platform_config
from .control import ActuatorRegistry, FaultRegistry
from .schemas import QualityFlag, SensorReading


@dataclass
class _MachineState:
    node_id: str
    factory_name: str
    location: str
    device_id: str
    machine_type: str
    profile: MachineProfileConfig
    initial_rul_hours: float
    true_rul_hours: float
    wear_level: float
    rng: np.random.Generator


class IndustrialSimulator:
    """Physics-inspired IIoT machinery degradation & fault simulator."""

    def __init__(
        self,
        config: PlatformConfig | None = None,
        fault_registry: FaultRegistry | None = None,
        actuator_registry: ActuatorRegistry | None = None,
        seed: int | None = None,
    ) -> None:
        self._config = config or load_platform_config()
        self._icfg = self._config.verticals.industrial
        self._fault_registry = fault_registry or FaultRegistry(self._config)
        self._actuator_registry = actuator_registry or ActuatorRegistry()
        self._seed = self._config.platform.seed if seed is None else seed
        self._rng = np.random.default_rng(self._seed + 101)
        self._machines: dict[str, _MachineState] = {}
        self._init_machines()

    def _init_machines(self) -> None:
        for node_id, factory in self._icfg.factories.items():
            for dev in factory.devices:
                profile = self._icfg.machine_profiles[dev.machine_type]
                m_seed = int(self._rng.integers(0, 2**31 - 1))
                m_rng = np.random.default_rng(m_seed)
                init_rul = float(
                    m_rng.uniform(profile.initial_rul_min_h, profile.initial_rul_max_h)
                )
                self._machines[dev.device_id] = _MachineState(
                    node_id=node_id,
                    factory_name=factory.name,
                    location=factory.location,
                    device_id=dev.device_id,
                    machine_type=dev.machine_type,
                    profile=profile,
                    initial_rul_hours=init_rul,
                    true_rul_hours=init_rul,
                    wear_level=0.0,
                    rng=m_rng,
                )

    @property
    def device_ids(self) -> list[tuple[str, str]]:
        """Return list of (node_id, device_id) tuples."""
        return [(m.node_id, m.device_id) for m in self._machines.values()]

    def get_hidden_rul(self, device_id: str) -> float:
        """Return hidden remaining-useful-life ground truth (hours) for evaluation/testing."""
        return self._machines[device_id].true_rul_hours

    def get_all_hidden_rul(self) -> dict[str, float]:
        """Return hidden RUL ground truth map keyed by device_id."""
        return {dev_id: round(m.true_rul_hours, 4) for dev_id, m in self._machines.items()}

    def step(
        self,
        sim_time_s: float,
        dt_s: float = 60.0,
        ts: datetime | None = None,
        fault_clock_s: float | None = None,
    ) -> list[SensorReading]:
        """Advance machine degradation by dt_s and emit industrial telemetry readings."""
        obs_ts = ts or datetime.now(timezone.utc)
        phys = self._icfg.physics
        dt_hours = max(0.0, dt_s / 3600.0)
        readings: list[SensorReading] = []

        for machine in self._machines.values():
            active_fault = self._fault_registry.get_active_fault(
                "industrial",
                machine.node_id,
                machine.device_id,
                now_s=fault_clock_s,
            )
            active_act = self._actuator_registry.get_active_actuator(
                "industrial",
                machine.node_id,
                machine.device_id,
                now_s=fault_clock_s,
            )

            accel = 1.0
            if active_act is not None and active_act.command_type == "stop_motor":
                accel = 0.0
            elif active_fault == "bearing_wear":
                accel = phys.bearing_wear_rul_accel
            elif active_fault == "overload":
                accel = phys.overload_rul_accel

            machine.true_rul_hours = max(0.0, machine.true_rul_hours - dt_hours * accel)
            machine.wear_level = float(
                np.clip(
                    1.0 - (machine.true_rul_hours / max(machine.initial_rul_hours, 1e-6)),
                    0.0,
                    1.0,
                )
            )

            if active_fault == "sensor_dropout":
                readings.append(
                    SensorReading(
                        schema_version=self._config.platform.schema_version,
                        node_id=machine.node_id,
                        vertical="industrial",
                        device_id=machine.device_id,
                        ts=obs_ts,
                        metrics={
                            "vibration_rms": None,
                            "vibration_kurtosis": None,
                            "motor_current": None,
                            "temperature": None,
                            "rpm": None,
                            "power_factor": None,
                        },
                        quality_flag="sensor_dropout",
                        is_simulated=True,
                        fault_active=active_fault,
                        metadata={
                            "factory": machine.factory_name,
                            "location": machine.location,
                            "machine_type": machine.machine_type,
                        },
                    )
                )
                continue

            prof = machine.profile
            w = machine.wear_level
            nf = phys.noise_fraction

            vib_rms = prof.vibration_rms + w * phys.wear_vib_gain
            vib_kurt = prof.vibration_kurtosis + w * phys.wear_kurtosis_gain
            current = prof.motor_current * (1.0 + 0.08 * w)
            temp = prof.temperature + w * phys.wear_temp_gain
            rpm = prof.rpm * (1.0 - 0.015 * w)
            pf = prof.power_factor - 0.02 * w

            if active_fault == "bearing_wear":
                vib_rms *= phys.bearing_wear_vib_mult
                vib_kurt += phys.bearing_wear_kurtosis_add
                temp += phys.bearing_wear_temp_add
            elif active_fault == "overload":
                current *= phys.overload_current_mult
                temp += phys.overload_temp_add
                rpm *= phys.overload_rpm_mult
                pf -= phys.overload_pf_drop
            elif active_fault == "imbalance":
                osc = 1.0 + phys.imbalance_osc_amp * math.sin(sim_time_s * 0.5)
                vib_rms *= phys.imbalance_vib_mult * max(0.5, osc)
                vib_kurt += phys.imbalance_kurtosis_add

            vib_rms = max(0.05, vib_rms + float(machine.rng.normal(0.0, nf * prof.vibration_rms)))
            vib_kurt = max(1.0, vib_kurt + float(machine.rng.normal(0.0, nf * prof.vibration_kurtosis)))
            current = max(0.0, current + float(machine.rng.normal(0.0, nf * prof.motor_current)))
            temp = max(self._icfg.ambient_temp_c, temp + float(machine.rng.normal(0.0, nf * 10.0)))
            rpm = max(0.0, rpm + float(machine.rng.normal(0.0, nf * 0.25 * prof.rpm)))
            pf = float(np.clip(pf + float(machine.rng.normal(0.0, 0.008)), 0.1, 1.0))

            if active_act is not None:
                if active_act.command_type == "stop_motor":
                    vib_rms = 0.02
                    vib_kurt = 1.0
                    current = 0.0
                    rpm = 0.0
                    temp = max(self._icfg.ambient_temp_c, self._icfg.ambient_temp_c + 2.0)
                    pf = 1.0
                elif active_act.command_type == "reduce_load":
                    factor = float(active_act.params.get("load_factor", 0.65))
                    current *= factor
                    rpm *= max(0.5, factor)
                    vib_rms *= max(0.45, factor)

            quality: QualityFlag = "fault_injected" if active_fault else "simulated"
            meta: dict[str, object] = {
                "factory": machine.factory_name,
                "location": machine.location,
                "machine_type": machine.machine_type,
            }
            if active_act is not None:
                meta["actuator_active"] = active_act.command_type
                meta["actuator_params"] = active_act.params
            readings.append(
                SensorReading(
                    schema_version=self._config.platform.schema_version,
                    node_id=machine.node_id,
                    vertical="industrial",
                    device_id=machine.device_id,
                    ts=obs_ts,
                    metrics={
                        "vibration_rms": round(vib_rms, 4),
                        "vibration_kurtosis": round(vib_kurt, 4),
                        "motor_current": round(current, 3),
                        "temperature": round(temp, 2),
                        "rpm": round(rpm, 1),
                        "power_factor": round(pf, 3),
                    },
                    quality_flag=quality,
                    is_simulated=True,
                    fault_active=active_fault,
                    metadata=meta,
                )
            )

        return readings
