from __future__ import annotations

from datetime import datetime, timezone
import math
from pathlib import Path
import random
import threading
import uuid
from typing import Any, Callable

from water.anomaly import GaussianBaselineModel, WaterAnomalyDetector
from water.store import WaterStore
from water.topology import initial_assets, initial_pipelines, initial_zones

SCENARIOS = {
    "normal": "Normal water supply",
    "pipeline_leak": "Pipeline leakage",
    "low_reservoir": "Low reservoir level",
    "pump_failure": "Pump failure",
    "water_quality": "Water quality anomaly",
    "summer_scarcity": "High demand / summer scarcity",
}


class WaterSimulationManager:
    """Single backend-owned simulator. All values and detections retain simulated provenance."""

    def __init__(self, store: WaterStore, *, model_path: Path | None = None,
                 on_event: Callable[[str, dict[str, Any]], None] | None = None) -> None:
        self.store = store
        self._lock = threading.RLock()
        self.on_event = on_event or (lambda _event_type, _data: None)
        self.model = GaussianBaselineModel(model_path)
        self.detector = WaterAnomalyDetector(self.model)
        self._state = store.latest_simulation(active_only=True)
        if self._state is None:
            self._state = store.latest_simulation()
        self._topology = store.topology()

    @staticmethod
    def _new_runtime(seed: int, initial_level_pct: float = 62.0) -> dict[str, Any]:
        assets = {asset["asset_id"]: asset for asset in initial_assets()}
        reservoirs = {}
        for asset_id, asset in assets.items():
            if asset["asset_type"] in {"master_reservoir", "esr", "gsr"}:
                capacity = float(asset["capacity_m3"])
                level = initial_level_pct if asset_id == "MBR-AMR-01" else 58.0
                reservoirs[asset_id] = {"capacity_m3": capacity, "volume_m3": capacity * level / 100.0}
        return {"reservoirs": reservoirs, "reservoir_history": {}, "cumulative_processed_m3": 0.0,
                "cumulative_supplied_m3": 0.0, "pump_energy_kwh": 0.0,
                "anomaly_streaks": {}, "pressure_history": [], "availability_history": [],
                "zone_metrics": [], "last_snapshot": {}, "seed": seed}

    def _create_state(self, *, scenario: str, random_seed: int, speed: float,
                      actor: str, status: str, initial_level_pct: float = 62.0) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        return {"simulation_id": uuid.uuid4().hex, "scenario": scenario, "random_seed": random_seed,
                "speed": speed, "status": status, "tick_index": 0, "simulation_time_seconds": 6 * 3600.0,
                "started_at": now, "stopped_at": None, "actor": actor,
                "runtime_state": self._new_runtime(random_seed, initial_level_pct),
                "analytics": self._empty_analytics(), "updated_at": now, "is_simulated": True}

    @staticmethod
    def _empty_analytics() -> dict[str, Any]:
        return {"total_available_water_m3": 0.0, "total_water_processed_m3": 0.0,
                "total_water_supplied_m3": 0.0, "current_reservoir_storage_m3": 0.0,
                "water_demand_m3h": 0.0, "distribution_efficiency_pct": None,
                "estimated_unaccounted_water_m3h": 0.0, "pump_energy_consumption_kwh": 0.0,
                "pump_energy_intensity_kwh_m3": None, "average_pressure_bar": 0.0,
                "water_quality_status": "not_available", "active_anomaly_count": 0,
                "network_health": "not_started", "zone_metrics": [], "water_availability_trend": [],
                "source_type": "simulated", "is_simulated": True}

    def status(self) -> dict[str, Any]:
        with self._lock:
            if self._state is None:
                initial_runtime = self._new_runtime(2027)
                return {"status": "stopped", "scenario": "normal", "simulation_id": None,
                        "speed": 10.0, "random_seed": None, "simulation_time_seconds": 0.0,
                        "model_status": self.model.status, "analytics": self._empty_analytics(),
                        "last_snapshot": self._initial_snapshot(initial_runtime), "is_simulated": True}
            state = self._state
            last_snapshot = state["runtime_state"].get("last_snapshot", {})
            if not last_snapshot:
                last_snapshot = self._initial_snapshot(state["runtime_state"])
            return ({key: state[key] for key in ("simulation_id", "scenario", "random_seed", "speed",
                    "status", "tick_index", "simulation_time_seconds", "started_at", "stopped_at", "updated_at")}
            | {"scenario_label": SCENARIOS[state["scenario"]], "model_status": self.model.status,
               "analytics": state["analytics"], "last_snapshot": last_snapshot,
               "is_simulated": True})

    @staticmethod
    def _initial_snapshot(runtime: dict[str, Any]) -> dict[str, Any]:
        reservoirs = {asset_id: {"volume_m3": round(item["volume_m3"], 2),
                                 "capacity_m3": item["capacity_m3"],
                                 "level_pct": round(100 * item["volume_m3"] / item["capacity_m3"], 2),
                                 "inflow_m3h": 0.0, "outflow_m3h": 0.0}
                      for asset_id, item in runtime["reservoirs"].items()}
        pipelines = [{**pipe, "flow_m3h": 0.0, "pressure_bar": 0.0, "status": "idle",
                      "anomaly": False, "last_update": None} for pipe in initial_pipelines()]
        return {"reservoirs": reservoirs, "zones": [], "pipelines": pipelines,
                "pumps": [{"asset_id": pump_id, "status": "idle", "flow_m3h": 0.0,
                           "expected_flow_m3h": 0.0, "energy_kw": 0.0}
                          for pump_id in ("PUMP-TRANSFER-01", "PUMP-BOOST-NORTH", "PUMP-BOOST-SOUTH")],
                "timestamp": None, "source_type": "simulated", "is_simulated": True}

    def start(self, *, scenario: str, random_seed: int, speed: float, actor: str) -> dict[str, Any]:
        with self._lock:
            if self._state and self._state["status"] in {"running", "paused"}:
                raise ValueError("A water simulation already exists; pause, resume, stop or reset it first.")
            initial_level = 18.0 if scenario == "low_reservoir" else 32.0 if scenario == "summer_scarcity" else 62.0
            self._state = self._create_state(scenario=scenario, random_seed=random_seed,
                                             speed=speed, actor=actor, status="running",
                                             initial_level_pct=initial_level)
            self.store.create_simulation(self._state)
        self._emit("water.simulation.status", {"status": "running", "scenario": scenario,
                                               "simulation_id": self._state["simulation_id"]})
        return self.status()

    def pause(self) -> dict[str, Any]:
        return self._set_status("paused")

    def resume(self) -> dict[str, Any]:
        return self._set_status("running")

    def stop(self) -> dict[str, Any]:
        return self._set_status("stopped", set_stopped_at=True)

    def _set_status(self, target: str, *, set_stopped_at: bool = False) -> dict[str, Any]:
        with self._lock:
            if self._state is None:
                raise ValueError("No water simulation exists. Start a simulation first.")
            current = self._state["status"]
            allowed = {"paused": {"running"}, "running": {"paused"}, "stopped": {"running", "paused"}}
            if current not in allowed[target]:
                raise ValueError(f"Simulation cannot change from {current} to {target}.")
            self._state["status"] = target
            self._state["stopped_at"] = datetime.now(timezone.utc).isoformat() if set_stopped_at else None
            self._save_state()
            result = self.status()
        self._emit("water.simulation.status", {"status": target, "simulation_id": result["simulation_id"]})
        return result

    def reset(self, *, actor: str, scenario: str = "normal") -> dict[str, Any]:
        with self._lock:
            if self._state and self._state["status"] in {"running", "paused"}:
                self._state["status"] = "stopped"
                self._state["stopped_at"] = datetime.now(timezone.utc).isoformat()
                self._save_state()
            initial_level = 18.0 if scenario == "low_reservoir" else 32.0 if scenario == "summer_scarcity" else 62.0
            self._state = self._create_state(scenario=scenario, random_seed=2027, speed=10.0,
                                             actor=actor, status="stopped", initial_level_pct=initial_level)
            self.store.create_simulation(self._state)
        self._emit("water.simulation.status", {"status": "stopped", "scenario": scenario,
                                               "simulation_id": self._state["simulation_id"]})
        return self.status()

    def set_speed(self, speed: float) -> dict[str, Any]:
        with self._lock:
            if self._state is None:
                raise ValueError("Start a simulation before changing its speed.")
            self._state["speed"] = speed
            self._save_state()
        return self.status()

    def set_scenario(self, scenario: str) -> dict[str, Any]:
        with self._lock:
            if self._state is None or self._state["status"] not in {"running", "paused"}:
                raise ValueError("Start a simulation before selecting a scenario.")
            self._state["scenario"] = scenario
            self._save_state()
        self._emit("water.simulation.status", {"status": self._state["status"], "scenario": scenario,
                                               "simulation_id": self._state["simulation_id"]})
        return self.status()

    def _save_state(self) -> None:
        assert self._state is not None
        self._state["updated_at"] = datetime.now(timezone.utc).isoformat()
        self.store.save_simulation(self._state)

    def tick(self) -> dict[str, Any] | None:
        with self._lock:
            state = self._state
            if state is None or state["status"] != "running":
                return None
            runtime = state["runtime_state"]
            rng = random.Random(int(state["random_seed"]) + int(state["tick_index"]))
            dt_hours = float(state["speed"]) / 120.0  # 30 simulated seconds per real second at 1x.
            sim_time = float(state["simulation_time_seconds"]) + dt_hours * 3600.0
            scenario = state["scenario"]
            hour = (sim_time / 3600.0) % 24.0
            demand_factor = 1.22 if 6.0 <= hour < 9.0 or 17.0 <= hour < 21.0 else 0.88 if 0 <= hour < 5 else 1.0
            if scenario == "summer_scarcity":
                demand_factor *= 1.42
            if scenario == "low_reservoir":
                demand_factor *= 1.18
            supply_factor = .68 if scenario == "summer_scarcity" else .88 if scenario == "low_reservoir" else 1.0

            zone_rows = initial_zones()
            zone_demands = {zone["zone_id"]: float(zone["base_demand_m3h"]) * demand_factor * rng.uniform(.97, 1.03)
                            for zone in zone_rows}
            demand = sum(zone_demands.values())
            transfer_pump_on = True
            source_flow = 640.0 * rng.uniform(.985, 1.015)
            if scenario == "low_reservoir": source_flow = 320.0 * rng.uniform(.97, 1.03)
            if scenario == "summer_scarcity": source_flow = 300.0 * rng.uniform(.97, 1.03)
            treated_flow = source_flow * .975
            if not transfer_pump_on: treated_flow = source_flow * .975

            unaccounted_flow = 115.0 if scenario == "pipeline_leak" else 9.0 * rng.uniform(.5, 1.5)
            normal_allowance = max(10.0, demand * .025)
            leak_residual = max(0.0, unaccounted_flow - normal_allowance)
            zone_metrics: list[dict[str, Any]] = []
            total_delivery = 0.0
            transfer_flow = 0.0
            for zone in zone_rows:
                zone_id = zone["zone_id"]
                expected = zone_demands[zone_id]
                pump_failed_for_zone = scenario == "pump_failure" and zone_id == "ZONE-NORTH"
                supply = expected * (0.22 if pump_failed_for_zone else supply_factor * rng.uniform(.965, .995))
                pressure = float(zone["nominal_pressure_bar"]) + rng.gauss(0, .055)
                if pump_failed_for_zone: pressure = max(.5, pressure * .46)
                if scenario == "pipeline_leak" and zone_id in {"ZONE-NORTH", "ZONE-CENTRAL"}: pressure -= .52
                transfer = supply * 1.012
                total_delivery += supply
                transfer_flow += transfer
                reservoir_id = zone["reservoir_id"]
                reservoir = runtime["reservoirs"][reservoir_id]
                reservoir_inflow = expected * (0.0 if pump_failed_for_zone else .94)
                new_volume = max(0.0, min(reservoir["capacity_m3"], reservoir["volume_m3"] +
                                  (reservoir_inflow - expected) * dt_hours))
                reservoir["volume_m3"] = new_volume
                zone_metrics.append({"zone_id": zone_id, "name": zone["name"], "reservoir_id": reservoir_id,
                    "demand_m3h": round(expected, 2), "supply_m3h": round(supply, 2),
                    "pressure_bar": round(max(0.0, pressure), 3),
                    "supply_status": "low" if supply < expected * .75 else "normal",
                    "available_water_m3": round(new_volume, 2),
                    "reservoir_inflow_m3h": round(reservoir_inflow, 2),
                    "level_pct": round(new_volume / reservoir["capacity_m3"] * 100, 2),
                    "active_alerts": 0, "last_update": datetime.now(timezone.utc).isoformat(),
                    "source_type": "simulated", "is_simulated": True})

            mbr = runtime["reservoirs"]["MBR-AMR-01"]
            actual_mbr_out = transfer_flow + (unaccounted_flow if scenario == "pipeline_leak" else 0.0)
            mbr["volume_m3"] = max(0.0, min(mbr["capacity_m3"], mbr["volume_m3"] + (treated_flow - actual_mbr_out) * dt_hours))
            reservoirs: dict[str, dict[str, float]] = {}
            for asset_id, item in runtime["reservoirs"].items():
                pct = item["volume_m3"] / item["capacity_m3"] * 100.0
                reservoirs[asset_id] = {"volume_m3": round(item["volume_m3"], 2),
                                        "capacity_m3": item["capacity_m3"], "level_pct": round(pct, 2),
                                        "inflow_m3h": round(treated_flow if asset_id == "MBR-AMR-01" else sum(
                                            row["reservoir_inflow_m3h"] for row in zone_metrics if row["reservoir_id"] == asset_id), 2),
                                        "outflow_m3h": round(actual_mbr_out if asset_id == "MBR-AMR-01" else sum(
                                            row["supply_m3h"] for row in zone_metrics if row["reservoir_id"] == asset_id), 2)}

            pressure_avg = sum(row["pressure_bar"] for row in zone_metrics) / max(1, len(zone_metrics))
            quality = {"ph": 7.35 + rng.gauss(0, .08), "turbidity_ntu": max(.1, 1.1 + rng.gauss(0, .12)),
                       "residual_chlorine_mg_l": max(.05, .48 + rng.gauss(0, .025)), "source_type": "simulated",
                       "is_simulated": True}
            if scenario == "water_quality":
                quality.update({"ph": 8.95 + rng.gauss(0, .04), "turbidity_ntu": 8.2 + rng.gauss(0, .2),
                                "residual_chlorine_mg_l": .12 + rng.gauss(0, .01)})
            pump_power_kw = 90.0 if scenario != "pump_failure" else 80.0
            energy_delta = pump_power_kw * dt_hours
            runtime["pump_energy_kwh"] += energy_delta
            volume_delta = total_delivery * dt_hours
            runtime["cumulative_processed_m3"] += treated_flow * dt_hours
            runtime["cumulative_supplied_m3"] += volume_delta
            total_storage = sum(item["volume_m3"] for item in runtime["reservoirs"].values())
            energy_intensity = energy_delta / max(volume_delta, .001)
            delivered_fraction = total_delivery / max(demand, .001)
            efficiency = max(0.0, min(100.0, delivered_fraction * 100.0 * demand / max(demand + unaccounted_flow, .001)))
            quality_ok = (6.5 <= quality["ph"] <= 8.5 and quality["turbidity_ntu"] <= 5.0 and
                          quality["residual_chlorine_mg_l"] >= .2)
            runtime["availability_history"].append({"time_seconds": sim_time, "available_m3": round(total_storage, 2)})
            del runtime["availability_history"][:-120]
            analytics = {"total_available_water_m3": round(total_storage, 2),
                "total_water_processed_m3": round(runtime["cumulative_processed_m3"], 2),
                "total_water_supplied_m3": round(runtime["cumulative_supplied_m3"], 2),
                "current_reservoir_storage_m3": round(total_storage, 2), "water_demand_m3h": round(demand, 2),
                "water_supplied_m3h": round(total_delivery, 2), "distribution_efficiency_pct": round(efficiency, 2),
                "estimated_unaccounted_water_m3h": round(leak_residual, 2),
                "pump_energy_consumption_kwh": round(runtime["pump_energy_kwh"], 3),
                "pump_energy_intensity_kwh_m3": round(energy_intensity, 4),
                "average_pressure_bar": round(pressure_avg, 3),
                "water_quality_status": "within_configured_limits" if quality_ok else "threshold_review_needed",
                "active_anomaly_count": len([a for a in self.store.list_alerts() if a["status"] in {"open", "acknowledged"}]),
                "network_health": "warning" if (not quality_ok or any(row["supply_status"] == "low" for row in zone_metrics)) else "normal",
                "zone_metrics": zone_metrics, "water_availability_trend": list(runtime["availability_history"]),
                "source_type": "simulated", "is_simulated": True}
            leak_evidence = {"pipeline_id": "PIPE-MBR-TRANSFER", "inlet_flow_m3h": round(transfer_flow + unaccounted_flow, 2),
                "metered_delivery_m3h": round(total_delivery, 2), "expected_demand_m3h": round(demand, 2),
                "normal_loss_allowance_m3h": round(normal_allowance, 2), "unaccounted_flow_m3h": round(leak_residual, 2),
                "upstream_pressure_bar": round(pressure_avg + (.45 if scenario == "pipeline_leak" else .06), 3),
                "downstream_pressure_bar": round(pressure_avg, 3)}
            reservoir_history = runtime.setdefault("reservoir_history", {})
            for asset_id, reservoir in reservoirs.items():
                series = reservoir_history.setdefault(asset_id, [])
                series.append({"time_seconds": sim_time, "level_pct": reservoir["level_pct"],
                               "volume_m3": reservoir["volume_m3"]})
                del series[:-120]
            zone_by_id = {row["zone_id"]: row for row in zone_metrics}
            pipeline_rows = []
            for pipe in self._topology["pipelines"]:
                pipe_id = pipe["pipeline_id"]
                source, destination = pipe["source_asset_id"], pipe["destination_asset_id"]
                flow, pressure = 0.0, pressure_avg
                if pipe_id == "PIPE-SOURCE-WTP": flow, pressure = source_flow, 4.4
                elif pipe_id == "PIPE-WTP-MBR": flow, pressure = treated_flow, 3.9
                elif pipe_id == "PIPE-MBR-TRANSFER":
                    flow = transfer_flow + unaccounted_flow
                    pressure = max(0.0, pressure_avg - (.52 if scenario == "pipeline_leak" else 0.0))
                else:
                    zone_id = destination if destination in zone_by_id else None
                    if destination == "PUMP-BOOST-NORTH": zone_id = "ZONE-NORTH"
                    if destination == "PUMP-BOOST-SOUTH": zone_id = "ZONE-SOUTH"
                    metric = zone_by_id.get(zone_id) if zone_id else None
                    if metric:
                        flow, pressure = metric["supply_m3h"], metric["pressure_bar"]
                failed_segment = scenario == "pump_failure" and pipe_id in {"PIPE-NORTH-ZONE", "PIPE-NORTH-DIST"}
                pipe_status = ("leak_suspected" if scenario == "pipeline_leak" and pipe_id == "PIPE-MBR-TRANSFER"
                               else "pump_failure" if failed_segment else "normal")
                pipeline_rows.append({"pipeline_id": pipe_id, "source_asset_id": source,
                    "destination_asset_id": destination, "flow_m3h": round(flow, 2),
                    "pressure_bar": round(max(0.0, pressure), 3), "status": pipe_status,
                    "anomaly": pipe_status != "normal", "last_update": datetime.now(timezone.utc).isoformat(),
                    "source_type": "simulated", "is_simulated": True})
            ml_features = {"flow_imbalance_m3h": leak_residual, "average_pressure_bar": pressure_avg,
                "reservoir_level_pct": reservoirs["MBR-AMR-01"]["level_pct"],
                "pump_energy_intensity_kwh_m3": energy_intensity,
                "quality_deviation": abs(quality["ph"] - 7.35) + quality["turbidity_ntu"] * .08 + abs(quality["residual_chlorine_mg_l"] - .48)}
            pumps = [
                {"asset_id": "PUMP-TRANSFER-01", "status": "on", "flow_m3h": round(transfer_flow, 2),
                 "expected_flow_m3h": round(transfer_flow, 2), "energy_kw": 72.0},
                {"asset_id": "PUMP-BOOST-NORTH", "status": "off" if scenario == "pump_failure" else "on",
                 "flow_m3h": 0.0 if scenario == "pump_failure" else round(zone_demands["ZONE-NORTH"] * .985, 2),
                 "expected_flow_m3h": round(zone_demands["ZONE-NORTH"] * .985, 2),
                 "energy_kw": 0.0 if scenario == "pump_failure" else 18.0},
                {"asset_id": "PUMP-BOOST-SOUTH", "status": "on",
                 "flow_m3h": round(zone_demands["ZONE-SOUTH"] * .985, 2),
                 "expected_flow_m3h": round(zone_demands["ZONE-SOUTH"] * .985, 2), "energy_kw": 18.0},
            ]
            snapshot = {"reservoirs": reservoirs, "reservoir_history": reservoir_history,
                        "zones": zone_metrics, "pipelines": pipeline_rows, "quality": quality, "pumps": pumps,
                        "leak_evidence": leak_evidence, "ml_features": ml_features, "analytics": analytics,
                        "timestamp": datetime.now(timezone.utc).isoformat()}
            findings = self.detector.evaluate(snapshot, runtime)
            new_alerts = []
            for finding in findings:
                alert, created = self.store.add_anomaly(simulation_id=state["simulation_id"], anomaly=finding,
                    recommendation={"reason": finding["reason"], "action": finding["action"],
                                    "triggering_measurement": finding["evidence"]})
                if created:
                    new_alerts.append(alert)
                    self._emit("water.pipeline.anomaly" if "leak" in finding["anomaly_type"] else "water.quality.alert"
                                if "quality" in finding["anomaly_type"] else "water.recommendation.created", alert)
            readings = self._readings(state["simulation_id"], snapshot)
            self.store.append_readings(readings)
            state["tick_index"] += 1
            state["simulation_time_seconds"] = sim_time
            runtime["zone_metrics"] = zone_metrics
            runtime["last_snapshot"] = snapshot
            analytics["active_anomaly_count"] = len([a for a in self.store.list_alerts() if a["status"] in {"open", "acknowledged"}])
            state["analytics"] = analytics
            self._save_state()
            emitted = {"simulation_id": state["simulation_id"], "scenario": scenario, "analytics": analytics,
                       "timestamp": snapshot["timestamp"], "source_type": "simulated", "is_simulated": True}
        self._emit("water.analytics.updated", emitted)
        return {"snapshot": snapshot, "new_alerts": new_alerts}

    @staticmethod
    def _readings(simulation_id: str, snapshot: dict[str, Any]) -> list[dict[str, Any]]:
        timestamp = snapshot["timestamp"]
        readings: list[dict[str, Any]] = []
        def add(sensor_id: str, asset_id: str, value: float, unit: str) -> None:
            readings.append({"simulation_id": simulation_id, "sensor_id": sensor_id, "asset_id": asset_id,
                             "timestamp": timestamp, "value": round(float(value), 5), "unit": unit,
                             "quality_status": "good"})
        add("S-SRC-WARDHA-01-SOURCE_FLOW", "SRC-WARDHA-01", snapshot["leak_evidence"]["inlet_flow_m3h"], "m3/h")
        add("S-WTP-TAPOVAN-01-TREATED_FLOW", "WTP-TAPOVAN-01", snapshot["reservoirs"]["MBR-AMR-01"]["inflow_m3h"], "m3/h")
        for asset_id, data in snapshot["reservoirs"].items():
            for key, suffix, unit in (("level_pct", "LEVEL", "%"), ("inflow_m3h", "FLOW_IN", "m3/h"), ("outflow_m3h", "FLOW_OUT", "m3/h")):
                add(f"S-{asset_id}-{suffix}", asset_id, data[key], unit)
        for zone in snapshot["zones"]:
            for key, suffix, unit in (("demand_m3h", "ZONE_DEMAND", "m3/h"), ("supply_m3h", "ZONE_SUPPLY", "m3/h"), ("pressure_bar", "PRESSURE", "bar")):
                add(f"S-{zone['zone_id']}-{suffix}", zone["reservoir_id"], zone[key], unit)
        for sensor, key, unit in (("PH", "ph", "pH"), ("TURBIDITY", "turbidity_ntu", "NTU"),
                                  ("CHLORINE", "residual_chlorine_mg_l", "mg/L")):
            add(f"S-WTP-TAPOVAN-01-{sensor}", "WTP-TAPOVAN-01", snapshot["quality"][key], unit)
        pump = snapshot["pumps"][0]
        add("S-PUMP-TRANSFER-01-PUMP_STATUS", pump["asset_id"], 1.0 if pump["status"] == "on" else 0.0, "state")
        add("S-PUMP-TRANSFER-01-PUMP_FLOW", pump["asset_id"], pump["flow_m3h"], "m3/h")
        add("S-PUMP-TRANSFER-01-PUMP_ENERGY", pump["asset_id"], snapshot["analytics"]["pump_energy_intensity_kwh_m3"], "kWh/m3")
        for key, measurement in snapshot["leak_evidence"].items():
            if key.endswith("_pressure_bar") or key.endswith("_flow_m3h"):
                add("S-PIPE-MBR-TRANSFER-PIPELINE_FLOW", "MBR-AMR-01", measurement,
                    "bar" if key.endswith("_pressure_bar") else "m3/h")
        return readings

    def _emit(self, event_type: str, data: dict[str, Any]) -> None:
        self.on_event(event_type, {"vertical": "civic", "node_id": "WATER-AMRAVATI", **data})
