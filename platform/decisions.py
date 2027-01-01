"""
UrjaSetu Automated Decision Engine & Closed-Loop Actuator Dispatcher (Phase 6).

Evaluates incoming EdgeOutput events across Energy, Industrial, and Civic verticals:
  - Energy: high theft score -> creates Energy theft case (caseStore-compatible) +
    inspection/isolation decision (human approval required for feeder isolation).
  - Industrial: RUL warning / fault class -> maintenance work order with predicted
    failure window & estimated downtime avoided (critical motor stop requires approval;
    low-risk load reduction can auto-execute by policy).
  - Civic: congestion forecast -> Webster-inspired signal timing plan (approval required);
    low-traffic corridor -> streetlight dimming plan (low-risk, auto-executable);
    low-tank/leak -> off-peak water pump boost schedule (low-risk, auto-executable).
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from typing import Any, Callable
import uuid

import httpx
import paho.mqtt.client as mqtt

from edge.schemas import EdgeOutput
from sensors.config import PlatformConfig, load_platform_config
from sensors.schemas import ActuatorCommand, ActuatorType
from security.audit import AuditLogger


class ActuatorDispatcher:
    """Dispatches ActuatorCommand messages over MQTT (with optional local/HTTP sinks)."""

    def __init__(
        self,
        config: PlatformConfig | None = None,
        *,
        mqtt_client: mqtt.Client | None = None,
        local_callback: Callable[[ActuatorCommand], None] | None = None,
        control_api_url: str | None = None,
    ) -> None:
        self.config = config or load_platform_config()
        self._mqtt_client = mqtt_client
        self._local_callback = local_callback
        self._control_api_url = control_api_url
        self.dispatched_commands: list[ActuatorCommand] = []

    def attach_mqtt(self, client: mqtt.Client) -> None:
        self._mqtt_client = client

    def dispatch(self, cmd: ActuatorCommand, store: Any | None = None) -> str:
        """Send actuator command to simulators and record delivery channel."""
        channels: list[str] = []
        if self._local_callback is not None:
            self._local_callback(cmd)
            channels.append("in_process_registry")

        if self._mqtt_client is not None:
            info = self._mqtt_client.publish(
                self.config.mqtt.actuator_topic,
                cmd.model_dump_json(),
                qos=self.config.mqtt.qos,
            )
            if info.rc == mqtt.MQTT_ERR_SUCCESS:
                channels.append("mqtt")

        if self._control_api_url:
            try:
                resp = httpx.post(
                    f"{self._control_api_url.rstrip('/')}/actuator",
                    json=cmd.model_dump(mode="json"),
                    timeout=2.0,
                )
                if resp.status_code < 300:
                    channels.append("control_http")
            except Exception:
                pass

        via = "+".join(channels) if channels else "logged_only"
        self.dispatched_commands.append(cmd)
        if store is not None:
            store.record_actuator_event(cmd.model_dump(mode="json"), delivered_via=via)
        return via


class DecisionEngine:
    """Policy-driven recommender transforming derived EdgeOutputs into actionable decisions."""

    def __init__(
        self,
        store: Any,
        dispatcher: ActuatorDispatcher | None = None,
        config: PlatformConfig | None = None,
    ) -> None:
        self.store = store
        self.config = config or load_platform_config()
        self.dispatcher = dispatcher or ActuatorDispatcher(self.config)
        self.audit = AuditLogger(self.config.phase5.audit_log.path)
        self._seen_low_risk: set[tuple[str, str, str]] = set()

    def evaluate_edge_output(
        self,
        out: EdgeOutput,
        *,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any] | None:
        """Analyze an EdgeOutput and propose (or auto-execute) a decision if policy triggers."""
        spec = self._build_decision_spec(out)
        if spec is None:
            return None

        # Avoid duplicate open decisions for the same device + action
        existing = self.store.find_open_decision(
            out.vertical, out.node_id, out.device_id, spec["action_type"]
        )
        if existing is not None:
            return None
        if spec["risk_level"] == "low":
            low_key = (out.node_id, out.device_id, spec["action_type"])
            if low_key in self._seen_low_risk:
                return None
            self._seen_low_risk.add(low_key)

        decision_id = f"DEC-{out.vertical[:3].upper()}-{uuid.uuid4().hex[:8].upper()}"
        case_id: str | None = None
        if out.vertical == "energy":
            case_id = self._upsert_energy_case(out, decision_id)

        cmd_dict = {
            "command_id": f"ACT-{uuid.uuid4().hex[:8].upper()}",
            "decision_id": decision_id,
            "vertical": out.vertical,
            "node_id": out.node_id,
            "device_id": out.device_id,
            "command_type": spec["command_type"],
            "params": spec["actuator_params"],
            "duration_s": self.config.phase6.decisions.default_actuator_duration_s,
            "is_simulated": True,
        }

        auto_exec = (
            spec["risk_level"] == "low" and self.config.phase6.decisions.auto_execute_low_risk
        )
        record = self.store.create_decision(
            {
                "decision_id": decision_id,
                "vertical": out.vertical,
                "node_id": out.node_id,
                "device_id": out.device_id,
                "action_type": spec["action_type"],
                "title": spec["title"],
                "description": spec["description"],
                "confidence": spec["confidence"],
                "contributing_features": spec["contributing_features"],
                "expected_benefit": spec["expected_benefit"],
                "risk_level": spec["risk_level"],
                "status": "proposed",
                "requires_approval": not auto_exec,
                "proposed_by": "urjasetu-decision-engine",
                "case_id": case_id,
                "actuator_command": cmd_dict,
                "kpi_impact": spec["kpi_impact"],
            }
        )

        if auto_exec:
            record = self.execute_decision(decision_id, actor="policy:auto-execute", on_event=on_event)
        elif on_event is not None:
            on_event("decision", record)

        return record

    def approve_decision(
        self,
        decision_id: str,
        *,
        actor: str,
        execute_immediately: bool = False,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        cur = self.store.get_decision(decision_id)
        if cur is None:
            raise KeyError(f"Decision '{decision_id}' not found")
        if not cur["requires_approval"] or cur["status"] != "proposed":
            raise ValueError(f"Decision '{decision_id}' cannot be approved from status '{cur['status']}'")
        updated = self.store.update_decision_status(
            decision_id, status="approved", actor=actor, expected_status="proposed"
        )
        if updated is None:
            raise ValueError(f"Decision '{decision_id}' changed before it could be approved")
        self._audit_decision("decision_approved", updated, actor)
        if execute_immediately:
            return self.execute_decision(decision_id, actor=actor, on_event=on_event)
        if on_event is not None:
            on_event("decision", updated)
        return updated

    def reject_decision(
        self,
        decision_id: str,
        *,
        actor: str,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        cur = self.store.get_decision(decision_id)
        if cur is None:
            raise KeyError(f"Decision '{decision_id}' not found")
        if cur["status"] != "proposed":
            raise ValueError(f"Decision '{decision_id}' cannot be rejected from status '{cur['status']}'")
        updated = self.store.update_decision_status(
            decision_id, status="rejected", actor=actor, expected_status="proposed"
        )
        if updated is None:
            raise ValueError(f"Decision '{decision_id}' changed before it could be rejected")
        self._audit_decision("decision_rejected", updated, actor)
        if on_event is not None:
            on_event("decision", updated)
        return updated

    def execute_decision(
        self,
        decision_id: str,
        *,
        actor: str,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        cur = self.store.get_decision(decision_id)
        if cur is None:
            raise KeyError(f"Decision '{decision_id}' not found")
        if cur["requires_approval"]:
            if cur["status"] != "approved":
                raise ValueError(
                    f"Decision '{decision_id}' requires approval before execution (status='{cur['status']}')"
                )
        elif cur["status"] != "proposed":
            raise ValueError(
                f"Decision '{decision_id}' cannot execute from status '{cur['status']}'"
            )

        claimed = self.store.update_decision_status(
            decision_id,
            status="executing",
            actor=actor,
            expected_status=cur["status"],
        )
        if claimed is None:
            raise ValueError(f"Decision '{decision_id}' changed before it could be executed")
        self._audit_decision("decision_execution_started", claimed, actor)
        cmd = ActuatorCommand(**cur["actuator_command"], issued_at=datetime.now(timezone.utc))
        try:
            via = self.dispatcher.dispatch(cmd, store=self.store)
        except Exception:
            failed = self.store.update_decision_status(
                decision_id,
                status="execution_failed",
                actor=actor,
                expected_status="executing",
            )
            if failed is not None:
                self._audit_decision("decision_execution_failed", failed, actor)
            raise
        updated = self.store.update_decision_status(
            decision_id,
            status="executed",
            actor=actor,
            expected_status="executing",
            is_execution=True,
        )
        if updated is None:
            raise ValueError(f"Decision '{decision_id}' changed before execution could be recorded")
        self._audit_decision("decision_executed", updated, actor)
        if on_event is not None:
            on_event("decision", updated)
            on_event(
                "actuator",
                {
                    "command": cmd.model_dump(mode="json"),
                    "delivered_via": via,
                    "is_simulated": True,
                },
            )
        return updated

    def _audit_decision(self, action: str, decision: dict[str, Any], actor: str) -> None:
        details = {
            "decision_id": decision["decision_id"],
            "vertical": decision["vertical"],
            "node_id": decision["node_id"],
            "risk_level": decision["risk_level"],
            "status": decision["status"],
        }
        checksum = hashlib.sha256(
            json.dumps(details, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        self.audit.append(
            actor=actor,
            action=action,
            fl_round=0,
            checksum=checksum,
            details=details,
        )

    def _upsert_energy_case(self, out: EdgeOutput, decision_id: str) -> str:
        dcfg = self.config.phase6.decisions
        priority = "high" if out.anomaly_score >= dcfg.energy_high_priority_threshold else "medium"
        node_cfg = self.config.verticals.energy.nodes.get(out.node_id)
        region_name = node_cfg.name if node_cfg else out.node_id
        case_id = f"CASE-{out.node_id}-{out.device_id}"
        self.store.create_or_update_case(
            {
                "case_id": case_id,
                "node_id": out.node_id,
                "region_name": region_name,
                "meter_id": out.device_id,
                "score": out.anomaly_score,
                "inspection_priority": priority,
                "status": "Investigation Created",
                "anomaly_type": out.alert_reason or "Possible Meter Tamper",
                "recommended_action": "request-inspection",
                "decision_id": decision_id,
            }
        )
        return case_id

    def _build_decision_spec(self, out: EdgeOutput) -> dict[str, Any] | None:
        dcfg = self.config.phase6.decisions
        kcfg = self.config.phase6.kpi

        if out.vertical == "energy":
            if not (out.alert_triggered or out.anomaly_score >= dcfg.energy_theft_score_threshold):
                return None
            high = out.anomaly_score >= dcfg.energy_high_priority_threshold
            cmd_type: ActuatorType = "isolate_feeder" if high else "flag_inspection"
            return {
                "action_type": "create_theft_case",
                "command_type": cmd_type,
                "title": f"Energy Theft Inspection & Feeder Action ({out.device_id})",
                "description": (
                    f"Edge anomaly score {out.anomaly_score:.2f} at enclave {out.node_id} "
                    f"({out.alert_reason or 'anomalous diurnal consumption'})."
                ),
                "confidence": round(min(0.99, 0.55 + 0.45 * out.anomaly_score), 3),
                "contributing_features": [
                    {"feature": "anomaly_score", "value": out.anomaly_score, "contribution": 0.62},
                    {"feature": "health_score", "value": out.health_score, "contribution": 0.24},
                    {"feature": "window_samples", "value": out.window_samples, "contribution": 0.14},
                ],
                "expected_benefit": "Reduces non-technical feeder loss and isolates tampered load path.",
                "risk_level": "high",
                "actuator_params": {
                    "inspection_priority": "high" if high else "medium",
                    "case_id": f"CASE-{out.node_id}-{out.device_id}",
                },
                "kpi_impact": {
                    "energy_saved_kwh": round(kcfg.industrial_energy_saved_kwh_per_stop, 2),
                },
            }

        if out.vertical == "industrial":
            max_rul = self.config.phase3.industrial.max_rul_hours
            est_rul_h = round(max(1.0, (1.0 - out.anomaly_score) * max_rul), 1)
            if not (
                out.alert_triggered
                or out.anomaly_score >= dcfg.industrial_anomaly_threshold
                or est_rul_h <= dcfg.industrial_rul_warning_hours
            ):
                return None
            is_critical = out.severity == "critical" or out.anomaly_score >= 0.72
            cmd_type = "stop_motor" if is_critical else "reduce_load"
            downtime_saved = (
                kcfg.downtime_avoided_min_per_action
                if is_critical
                else round(kcfg.downtime_avoided_min_per_action * 0.55, 1)
            )
            return {
                "action_type": "maintenance_work_order",
                "command_type": cmd_type,
                "title": f"Predictive Maintenance Order ({out.device_id})",
                "description": (
                    f"{'Emergency shutdown' if is_critical else 'Load derating'} recommended: "
                    f"estimated RUL {est_rul_h:.1f}h, anomaly {out.anomaly_score:.2f} "
                    f"({out.alert_reason or 'degradation trend'})."
                ),
                "confidence": round(min(0.99, 0.50 + 0.48 * out.anomaly_score), 3),
                "contributing_features": [
                    {"feature": "vibration_kurtosis_proxy", "value": out.anomaly_score, "contribution": 0.48},
                    {"feature": "estimated_rul_hours", "value": est_rul_h, "contribution": 0.34},
                    {"feature": "thermal_health_drop", "value": round(100.0 - out.health_score, 2), "contribution": 0.18},
                ],
                "expected_benefit": (
                    f"Failure window ~{est_rul_h:.1f}h; prevents ~{downtime_saved:.0f} min unplanned downtime."
                ),
                "risk_level": "high" if is_critical else "low",
                "actuator_params": {
                    "predicted_failure_window_h": est_rul_h,
                    "load_factor": 0.0 if is_critical else 0.65,
                },
                "kpi_impact": {
                    "downtime_avoided_min": downtime_saved,
                    "energy_saved_kwh": kcfg.industrial_energy_saved_kwh_per_stop if is_critical else 8.5,
                },
            }

        # Civic vertical: junctions (JNC-*), streetlights (STR-*), water tanks (WTR-*)
        dev = out.device_id.upper()
        if dev.startswith("STR-"):
            if out.anomaly_score <= dcfg.civic_low_traffic_threshold or out.alert_triggered:
                return {
                    "action_type": "streetlight_dimming_plan",
                    "command_type": "dim_streetlights",
                    "title": f"Adaptive Streetlight Dimming ({out.device_id})",
                    "description": (
                        f"Low corridor occupancy/fault signal (score {out.anomaly_score:.2f}); "
                        f"apply {int(dcfg.dim_light_ratio * 100)}% corridor dimming schedule."
                    ),
                    "confidence": round(min(0.97, 0.72 + (0.25 if out.alert_triggered else 0.15)), 3),
                    "contributing_features": [
                        {"feature": "corridor_traffic_proxy", "value": out.anomaly_score, "contribution": 0.65},
                        {"feature": "health_score", "value": out.health_score, "contribution": 0.35},
                    ],
                    "expected_benefit": f"Saves ~{kcfg.streetlight_energy_saved_kwh_per_action:.1f} kWh per corridor cycle.",
                    "risk_level": "low",
                    "actuator_params": {"dim_ratio": dcfg.dim_light_ratio},
                    "kpi_impact": {
                        "energy_saved_kwh": kcfg.streetlight_energy_saved_kwh_per_action,
                    },
                }
            return None

        if dev.startswith("WTR-"):
            if out.alert_triggered or out.anomaly_score >= dcfg.civic_congestion_threshold:
                return {
                    "action_type": "water_pump_schedule",
                    "command_type": "schedule_water_pump",
                    "title": f"Off-Peak Water Pump Boost ({out.device_id})",
                    "description": (
                        f"Reservoir pressure/level anomaly ({out.anomaly_score:.2f}); "
                        "schedule off-peak pump inflow boost."
                    ),
                    "confidence": round(min(0.98, 0.60 + 0.35 * out.anomaly_score), 3),
                    "contributing_features": [
                        {"feature": "tank_deficit_score", "value": out.anomaly_score, "contribution": 0.70},
                        {"feature": "tariff_window_score", "value": 1.0, "contribution": 0.30},
                    ],
                    "expected_benefit": f"Maintains reservoir reserve while saving ~{kcfg.pump_energy_saved_kwh_per_action:.1f} kWh.",
                    "risk_level": "low",
                    "actuator_params": {"pump_boost_mult": dcfg.pump_boost_inflow_mult},
                    "kpi_impact": {
                        "energy_saved_kwh": kcfg.pump_energy_saved_kwh_per_action,
                    },
                }
            return None

        # Default civic traffic junction (JNC-*)
        if out.alert_triggered or out.anomaly_score >= dcfg.civic_congestion_threshold:
            return {
                "action_type": "adaptive_signal_timing",
                "command_type": "update_signal_timing",
                "title": f"Webster Adaptive Signal Plan ({out.device_id})",
                "description": (
                    f"Congestion/incident detected (score {out.anomaly_score:.2f}, "
                    f"reason={out.alert_reason or 'queue_buildup'}). Reallocate NS green split to "
                    f"{int(dcfg.webster_ns_green_ratio * 100)}%."
                ),
                "confidence": round(min(0.98, 0.55 + 0.42 * out.anomaly_score), 3),
                "contributing_features": [
                    {"feature": "queue_congestion_score", "value": out.anomaly_score, "contribution": 0.68},
                    {"feature": "junction_health_drop", "value": round(100.0 - out.health_score, 2), "contribution": 0.32},
                ],
                "expected_benefit": (
                    f"Estimated {kcfg.signal_delay_reduction_pct_per_plan:.1f}% junction delay reduction."
                ),
                "risk_level": "high",
                "actuator_params": {"ns_green_ratio": dcfg.webster_ns_green_ratio},
                "kpi_impact": {
                    "delay_reduction_pct": kcfg.signal_delay_reduction_pct_per_plan,
                },
            }
        return None
