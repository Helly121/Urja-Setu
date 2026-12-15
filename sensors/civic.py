"""
Simulated Civic Automation Telemetry Generator for UrjaSetu (Amravati Smart City).
Simulates:
  - 8 traffic junctions in Amravati with rush-hour curves, signal phases & incidents
  - 2 streetlight power corridors
  - 2 municipal water reservoir/overhead tanks
All telemetry is SIMULATED.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
import numpy as np

from .config import CivicDeviceLocationConfig, PlatformConfig, load_platform_config
from .control import ActuatorRegistry, FaultRegistry
from .schemas import QualityFlag, SensorReading


@dataclass
class _WaterState:
    device_id: str
    name: str
    level_pct: float


class CivicSimulator:
    """Simulates traffic junctions, streetlights, and water tanks for Amravati."""

    def __init__(
        self,
        config: PlatformConfig | None = None,
        fault_registry: FaultRegistry | None = None,
        actuator_registry: ActuatorRegistry | None = None,
        seed: int | None = None,
    ) -> None:
        self._config = config or load_platform_config()
        self._ccfg = self._config.verticals.civic
        self._fault_registry = fault_registry or FaultRegistry(self._config)
        self._actuator_registry = actuator_registry or ActuatorRegistry()
        self._seed = self._config.platform.seed if seed is None else seed
        self._rng = np.random.default_rng(self._seed + 202)
        self._water_states: dict[str, _WaterState] = {
            w.device_id: _WaterState(
                device_id=w.device_id,
                name=w.name,
                level_pct=self._ccfg.water_params.nominal_level_pct,
            )
            for w in self._ccfg.water_tanks
        }

    @property
    def node_id(self) -> str:
        return self._ccfg.node_id

    @property
    def device_ids(self) -> list[tuple[str, str]]:
        """Return all (node_id, device_id) pairs across junctions, streetlights, and water tanks."""
        devs: list[CivicDeviceLocationConfig] = (
            self._ccfg.junctions + self._ccfg.streetlights + self._ccfg.water_tanks
        )
        return [(self._ccfg.node_id, d.device_id) for d in devs]

    def _rush_hour_intensity(self, hour_float: float) -> float:
        tp = self._ccfg.traffic_params
        morning = tp.morning_peak_amp * math.exp(
            -((hour_float - tp.morning_peak_hour) ** 2) / (2.0 * tp.morning_peak_width ** 2)
        )
        evening = tp.evening_peak_amp * math.exp(
            -((hour_float - tp.evening_peak_hour) ** 2) / (2.0 * tp.evening_peak_width ** 2)
        )
        return tp.base_vehicles_per_lane + morning + evening

    def step(
        self,
        sim_time_s: float,
        dt_s: float = 60.0,
        ts: datetime | None = None,
        fault_clock_s: float | None = None,
    ) -> list[SensorReading]:
        """Advance civic simulation by dt_s and emit readings for all civic devices."""
        obs_ts = ts or datetime.now(timezone.utc)
        hour_float = (sim_time_s / 3600.0) % 24.0
        readings: list[SensorReading] = []

        readings.extend(self._step_junctions(sim_time_s, hour_float, obs_ts, fault_clock_s))
        readings.extend(self._step_streetlights(hour_float, obs_ts, fault_clock_s))
        readings.extend(self._step_water_tanks(dt_s, obs_ts, fault_clock_s))
        return readings

    def _step_junctions(
        self,
        sim_time_s: float,
        hour_float: float,
        obs_ts: datetime,
        fault_clock_s: float | None,
    ) -> list[SensorReading]:
        tp = self._ccfg.traffic_params
        base_demand = self._rush_hour_intensity(hour_float)
        cycle_pos = (sim_time_s % tp.cycle_seconds) / max(tp.cycle_seconds, 1)
        if cycle_pos < 0.45:
            signal_phase = "NS_GREEN"
        elif cycle_pos < 0.50:
            signal_phase = "ALL_RED"
        elif cycle_pos < 0.95:
            signal_phase = "EW_GREEN"
        else:
            signal_phase = "ALL_RED"

        out: list[SensorReading] = []
        for idx, junc in enumerate(self._ccfg.junctions):
            active_fault = self._fault_registry.get_active_fault(
                "civic",
                self._ccfg.node_id,
                junc.device_id,
                now_s=fault_clock_s,
            )
            meta = {
                "subsystem": "traffic_junction",
                "locality": junc.name,
                "lat": junc.lat,
                "lon": junc.lon,
            }

            if active_fault == "sensor_dropout":
                out.append(
                    SensorReading(
                        schema_version=self._config.platform.schema_version,
                        node_id=self._ccfg.node_id,
                        vertical="civic",
                        device_id=junc.device_id,
                        ts=obs_ts,
                        metrics={
                            "vehicles_per_lane": None,
                            "queue_length": None,
                            "signal_phase": None,
                            "avg_speed_kmph": None,
                        },
                        quality_flag="sensor_dropout",
                        is_simulated=True,
                        fault_active=active_fault,
                        metadata=meta,
                    )
                )
                continue

            weight = junc.traffic_weight or 1.0
            vehicles = max(
                1.0,
                base_demand * weight + float(self._rng.normal(0.0, 1.8)),
            )
            congestion_ratio = float(np.clip(vehicles / 55.0, 0.0, 1.0))
            avg_speed = max(
                tp.min_speed_kmph,
                tp.free_flow_speed_kmph * (1.0 - 0.75 * congestion_ratio)
                + float(self._rng.normal(0.0, 1.2)),
            )
            queue_len = max(
                0.0,
                vehicles * (0.45 if signal_phase != "ALL_RED" else 0.75) * (0.6 + 0.8 * congestion_ratio),
            )

            if active_fault == "accident":
                avg_speed = max(tp.min_speed_kmph, avg_speed * tp.accident_speed_mult)
                queue_len *= tp.accident_queue_mult
            elif active_fault == "road_block":
                avg_speed = tp.road_block_speed_kmph
                queue_len *= tp.road_block_queue_mult
                vehicles *= 0.35

            active_act = self._actuator_registry.get_active_actuator(
                "civic",
                self._ccfg.node_id,
                junc.device_id,
                now_s=fault_clock_s,
            )
            junc_phase = signal_phase
            if active_act is not None and active_act.command_type == "update_signal_timing":
                ns_ratio = float(active_act.params.get("ns_green_ratio", 0.62))
                junc_phase = "NS_GREEN" if cycle_pos < ns_ratio else ("ALL_RED" if cycle_pos < min(0.95, ns_ratio + 0.05) else "EW_GREEN")
                queue_len *= 0.55
                avg_speed = min(tp.free_flow_speed_kmph, avg_speed * 1.35)
                meta["actuator_active"] = "update_signal_timing"
                meta["ns_green_ratio"] = ns_ratio

            quality: QualityFlag = "fault_injected" if active_fault else "simulated"
            out.append(
                SensorReading(
                    schema_version=self._config.platform.schema_version,
                    node_id=self._ccfg.node_id,
                    vertical="civic",
                    device_id=junc.device_id,
                    ts=obs_ts,
                    metrics={
                        "vehicles_per_lane": round(vehicles, 1),
                        "queue_length": round(queue_len, 1),
                        "signal_phase": junc_phase,
                        "avg_speed_kmph": round(avg_speed, 2),
                        "lanes": tp.lanes,
                        "junction_index": idx + 1,
                    },
                    quality_flag=quality,
                    is_simulated=True,
                    fault_active=active_fault,
                    metadata=meta,
                )
            )
        return out

    def _step_streetlights(
        self,
        hour_float: float,
        obs_ts: datetime,
        fault_clock_s: float | None,
    ) -> list[SensorReading]:
        sp = self._ccfg.streetlight_params
        is_night = hour_float < sp.sunrise_hour or hour_float >= sp.sunset_hour
        out: list[SensorReading] = []

        for zone in self._ccfg.streetlights:
            active_fault = self._fault_registry.get_active_fault(
                "civic",
                self._ccfg.node_id,
                zone.device_id,
                now_s=fault_clock_s,
            )
            power_kw = sp.nominal_power_kw if is_night else sp.daytime_standby_kw
            power_kw = max(0.0, power_kw + float(self._rng.normal(0.0, 0.25)))
            lamp_on_ratio = 0.99 if is_night else 0.0
            lux_level = 12.0 if is_night else 650.0

            if active_fault == "streetlight_fault":
                power_kw *= sp.fault_power_drop_mult
                lamp_on_ratio = 0.35

            active_act = self._actuator_registry.get_active_actuator(
                "civic",
                self._ccfg.node_id,
                zone.device_id,
                now_s=fault_clock_s,
            )
            sl_meta: dict[str, object] = {"subsystem": "streetlight_corridor", "zone_name": zone.name}
            if active_act is not None and active_act.command_type == "dim_streetlights":
                dim_ratio = float(active_act.params.get("dim_ratio", 0.35))
                power_kw *= dim_ratio
                lamp_on_ratio = min(lamp_on_ratio, dim_ratio)
                sl_meta["actuator_active"] = "dim_streetlights"
                sl_meta["dim_ratio"] = dim_ratio

            quality: QualityFlag = "fault_injected" if active_fault else "simulated"
            out.append(
                SensorReading(
                    schema_version=self._config.platform.schema_version,
                    node_id=self._ccfg.node_id,
                    vertical="civic",
                    device_id=zone.device_id,
                    ts=obs_ts,
                    metrics={
                        "power_draw_kw": round(power_kw, 3),
                        "lamp_on_ratio": round(lamp_on_ratio, 3),
                        "lux_level": round(lux_level, 1),
                    },
                    quality_flag=quality,
                    is_simulated=True,
                    fault_active=active_fault,
                    metadata=sl_meta,
                )
            )
        return out

    def _step_water_tanks(
        self,
        dt_s: float,
        obs_ts: datetime,
        fault_clock_s: float | None,
    ) -> list[SensorReading]:
        wp = self._ccfg.water_params
        dt_min = max(0.0, dt_s / 60.0)
        out: list[SensorReading] = []

        for tank_cfg in self._ccfg.water_tanks:
            state = self._water_states[tank_cfg.device_id]
            active_fault = self._fault_registry.get_active_fault(
                "civic",
                self._ccfg.node_id,
                tank_cfg.device_id,
                now_s=fault_clock_s,
            )

            inflow = max(0.0, wp.nominal_inflow_lpm + float(self._rng.normal(0.0, 8.0)))
            outflow = max(0.0, wp.nominal_outflow_lpm + float(self._rng.normal(0.0, 8.0)))
            pressure = max(0.1, wp.nominal_pressure_bar + float(self._rng.normal(0.0, 0.05)))

            if active_fault == "water_leak":
                outflow *= wp.leak_outflow_mult
                pressure *= wp.leak_pressure_mult

            active_act = self._actuator_registry.get_active_actuator(
                "civic",
                self._ccfg.node_id,
                tank_cfg.device_id,
                now_s=fault_clock_s,
            )
            wt_meta: dict[str, object] = {"subsystem": "water_distribution", "tank_name": tank_cfg.name}
            if active_act is not None and active_act.command_type == "schedule_water_pump":
                mult = float(active_act.params.get("pump_boost_mult", 1.75))
                inflow *= mult
                wt_meta["actuator_active"] = "schedule_water_pump"
                wt_meta["pump_boost_mult"] = mult

            delta_liters = (inflow - outflow) * dt_min
            delta_pct = (delta_liters / max(wp.tank_capacity_liters, 1.0)) * 100.0
            state.level_pct = float(np.clip(state.level_pct + delta_pct, 5.0, 99.0))

            quality: QualityFlag = "fault_injected" if active_fault else "simulated"
            out.append(
                SensorReading(
                    schema_version=self._config.platform.schema_version,
                    node_id=self._ccfg.node_id,
                    vertical="civic",
                    device_id=tank_cfg.device_id,
                    ts=obs_ts,
                    metrics={
                        "tank_level_pct": round(state.level_pct, 2),
                        "inflow_lpm": round(inflow, 2),
                        "outflow_lpm": round(outflow, 2),
                        "line_pressure_bar": round(pressure, 3),
                    },
                    quality_flag=quality,
                    is_simulated=True,
                    fault_active=active_fault,
                    metadata=wt_meta,
                )
            )
        return out
