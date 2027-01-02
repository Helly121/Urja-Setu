from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import sqlite3
import uuid
from typing import Any

from sqlalchemy import Engine, text

from water.topology import initial_assets, initial_pipelines, initial_sensors, initial_zones


class WaterStore:
    """AquaSetu repositories sharing the control plane's existing SQLite engine."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._create_schema()
        self._seed_topology()

    def _create_schema(self) -> None:
        statements = [
            """CREATE TABLE IF NOT EXISTS water_assets (
                asset_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL, source_type TEXT NOT NULL DEFAULT 'simulated')""",
            """CREATE TABLE IF NOT EXISTS water_zones (
                zone_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL, source_type TEXT NOT NULL DEFAULT 'simulated')""",
            """CREATE TABLE IF NOT EXISTS water_pipelines (
                pipeline_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL, source_type TEXT NOT NULL DEFAULT 'simulated')""",
            """CREATE TABLE IF NOT EXISTS water_sensors (
                sensor_id TEXT PRIMARY KEY, asset_id TEXT NOT NULL, payload_json TEXT NOT NULL,
                source_type TEXT NOT NULL DEFAULT 'simulated')""",
            """CREATE TABLE IF NOT EXISTS water_simulations (
                simulation_id TEXT PRIMARY KEY, scenario TEXT NOT NULL, random_seed INTEGER NOT NULL,
                speed REAL NOT NULL, status TEXT NOT NULL, tick_index INTEGER NOT NULL DEFAULT 0,
                simulation_time_seconds REAL NOT NULL DEFAULT 0, started_at TEXT NOT NULL,
                stopped_at TEXT, actor TEXT NOT NULL, runtime_state_json TEXT NOT NULL,
                analytics_json TEXT NOT NULL, updated_at TEXT NOT NULL, is_simulated INTEGER NOT NULL DEFAULT 1)""",
            "CREATE INDEX IF NOT EXISTS ix_water_sim_status ON water_simulations(status, updated_at)",
            """CREATE TABLE IF NOT EXISTS water_readings (
                reading_id INTEGER PRIMARY KEY AUTOINCREMENT, simulation_id TEXT NOT NULL,
                sensor_id TEXT NOT NULL, asset_id TEXT NOT NULL, timestamp TEXT NOT NULL,
                value REAL NOT NULL, unit TEXT NOT NULL, quality_status TEXT NOT NULL,
                source_type TEXT NOT NULL DEFAULT 'simulated', is_simulated INTEGER NOT NULL DEFAULT 1)""",
            "CREATE INDEX IF NOT EXISTS ix_water_readings_session_time ON water_readings(simulation_id, timestamp DESC)",
            "CREATE INDEX IF NOT EXISTS ix_water_readings_sensor_time ON water_readings(sensor_id, timestamp DESC)",
            """CREATE TABLE IF NOT EXISTS water_alerts (
                alert_id TEXT PRIMARY KEY, simulation_id TEXT NOT NULL, anomaly_type TEXT NOT NULL,
                asset_id TEXT NOT NULL, zone_id TEXT, severity TEXT NOT NULL, evidence_json TEXT NOT NULL,
                detection_method TEXT NOT NULL, status TEXT NOT NULL, timestamp TEXT NOT NULL,
                updated_at TEXT NOT NULL, note TEXT, is_simulated INTEGER NOT NULL DEFAULT 1)""",
            "CREATE INDEX IF NOT EXISTS ix_water_alert_status ON water_alerts(status, timestamp DESC)",
            """CREATE TABLE IF NOT EXISTS water_recommendations (
                recommendation_id TEXT PRIMARY KEY, alert_id TEXT NOT NULL, asset_id TEXT NOT NULL,
                severity TEXT NOT NULL, triggering_measurement_json TEXT NOT NULL,
                reason TEXT NOT NULL, action TEXT NOT NULL, status TEXT NOT NULL,
                created_at TEXT NOT NULL, is_simulated INTEGER NOT NULL DEFAULT 1)""",
        ]
        with self.engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))

    def _seed_topology(self) -> None:
        with self.engine.begin() as connection:
            for table, key, rows in (
                ("water_assets", "asset_id", initial_assets()),
                ("water_zones", "zone_id", initial_zones()),
                ("water_pipelines", "pipeline_id", initial_pipelines()),
                ("water_sensors", "sensor_id", initial_sensors()),
            ):
                for row in rows:
                    connection.execute(
                        text(f"INSERT OR IGNORE INTO {table} ({key}, payload_json) VALUES (:key, :payload)"),
                        {"key": row[key], "payload": json.dumps(row, separators=(",", ":"))},
                    )

    @staticmethod
    def _decode(row: Any, json_key: str = "payload_json") -> dict[str, Any]:
        return json.loads(row[json_key])

    def topology(self) -> dict[str, list[dict[str, Any]]]:
        with self.engine.connect() as connection:
            result: dict[str, list[dict[str, Any]]] = {}
            for public, table in (("assets", "water_assets"), ("zones", "water_zones"),
                                  ("pipelines", "water_pipelines"), ("sensors", "water_sensors")):
                rows = connection.execute(text(f"SELECT payload_json FROM {table} ORDER BY 1")).mappings().all()
                result[public] = [self._decode(row) for row in rows]
        return result

    def create_simulation(self, state: dict[str, Any]) -> None:
        with self.engine.begin() as connection:
            connection.execute(text("""INSERT INTO water_simulations
                (simulation_id, scenario, random_seed, speed, status, tick_index, simulation_time_seconds,
                 started_at, stopped_at, actor, runtime_state_json, analytics_json, updated_at, is_simulated)
                VALUES (:id, :scenario, :seed, :speed, :status, :tick, :sim_time, :started, :stopped,
                 :actor, :runtime, :analytics, :updated, 1)"""), self._simulation_params(state))

    @staticmethod
    def _simulation_params(state: dict[str, Any]) -> dict[str, Any]:
        return {"id": state["simulation_id"], "scenario": state["scenario"], "seed": state["random_seed"],
                "speed": state["speed"], "status": state["status"], "tick": state["tick_index"],
                "sim_time": state["simulation_time_seconds"], "started": state["started_at"],
                "stopped": state.get("stopped_at"), "actor": state["actor"],
                "runtime": json.dumps(state["runtime_state"], separators=(",", ":")),
                "analytics": json.dumps(state["analytics"], separators=(",", ":")),
                "updated": state["updated_at"]}

    def save_simulation(self, state: dict[str, Any]) -> None:
        params = self._simulation_params(state)
        with self.engine.begin() as connection:
            connection.execute(text("""UPDATE water_simulations SET scenario=:scenario, speed=:speed,
                status=:status, tick_index=:tick, simulation_time_seconds=:sim_time, stopped_at=:stopped,
                runtime_state_json=:runtime, analytics_json=:analytics, updated_at=:updated
                WHERE simulation_id=:id"""), params)

    def latest_simulation(self, active_only: bool = False) -> dict[str, Any] | None:
        where = "WHERE status IN ('running', 'paused')" if active_only else ""
        with self.engine.connect() as connection:
            row = connection.execute(text(f"SELECT * FROM water_simulations {where} ORDER BY updated_at DESC LIMIT 1")).mappings().first()
        if row is None:
            return None
        return {"simulation_id": row["simulation_id"], "scenario": row["scenario"],
                "random_seed": row["random_seed"], "speed": row["speed"], "status": row["status"],
                "tick_index": row["tick_index"], "simulation_time_seconds": row["simulation_time_seconds"],
                "started_at": row["started_at"], "stopped_at": row["stopped_at"], "actor": row["actor"],
                "runtime_state": json.loads(row["runtime_state_json"]),
                "analytics": json.loads(row["analytics_json"]), "updated_at": row["updated_at"],
                "is_simulated": bool(row["is_simulated"])}

    def append_readings(self, readings: list[dict[str, Any]], *, max_rows: int = 30000) -> None:
        if not readings:
            return
        with self.engine.begin() as connection:
            connection.execute(text("""INSERT INTO water_readings
                (simulation_id, sensor_id, asset_id, timestamp, value, unit, quality_status, source_type, is_simulated)
                VALUES (:simulation_id, :sensor_id, :asset_id, :timestamp, :value, :unit, :quality_status, 'simulated', 1)"""), readings)
            count = connection.execute(text("SELECT COUNT(*) FROM water_readings")).scalar_one()
            if count > max_rows:
                connection.execute(text("DELETE FROM water_readings WHERE reading_id NOT IN (SELECT reading_id FROM water_readings ORDER BY reading_id DESC LIMIT :keep)"), {"keep": max_rows})

    def readings(self, *, limit: int = 250, sensor_id: str | None = None, asset_id: str | None = None) -> list[dict[str, Any]]:
        clauses, params = [], {"limit": max(1, min(limit, 2000))}
        if sensor_id:
            clauses.append("sensor_id=:sensor_id"); params["sensor_id"] = sensor_id
        if asset_id:
            clauses.append("asset_id=:asset_id"); params["asset_id"] = asset_id
        where = "WHERE " + " AND ".join(clauses) if clauses else ""
        with self.engine.connect() as connection:
            rows = connection.execute(text(f"SELECT * FROM water_readings {where} ORDER BY reading_id DESC LIMIT :limit"), params).mappings().all()
        return [dict(row) | {"is_simulated": bool(row["is_simulated"])} for row in reversed(rows)]

    def add_anomaly(self, *, simulation_id: str, anomaly: dict[str, Any], recommendation: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        now = datetime.now(timezone.utc).isoformat()
        with self.engine.begin() as connection:
            row = connection.execute(text("""SELECT * FROM water_alerts WHERE simulation_id=:sid AND anomaly_type=:kind
                AND asset_id=:asset AND status IN ('open','acknowledged') ORDER BY timestamp DESC LIMIT 1"""),
                {"sid": simulation_id, "kind": anomaly["anomaly_type"], "asset": anomaly["asset_id"]}).mappings().first()
            if row:
                return self._alert_row(row), False
            alert_id = uuid.uuid4().hex
            connection.execute(text("""INSERT INTO water_alerts
                (alert_id, simulation_id, anomaly_type, asset_id, zone_id, severity, evidence_json,
                 detection_method, status, timestamp, updated_at, is_simulated)
                VALUES (:id,:sid,:kind,:asset,:zone,:severity,:evidence,:method,'open',:now,:now,1)"""),
                {"id": alert_id, "sid": simulation_id, "kind": anomaly["anomaly_type"],
                 "asset": anomaly["asset_id"], "zone": anomaly.get("zone_id"),
                 "severity": anomaly["severity"], "evidence": json.dumps(anomaly["evidence"]),
                 "method": anomaly["detection_method"], "now": now})
            rec_id = uuid.uuid4().hex
            connection.execute(text("""INSERT INTO water_recommendations
                (recommendation_id, alert_id, asset_id, severity, triggering_measurement_json,
                 reason, action, status, created_at, is_simulated)
                VALUES (:id,:alert,:asset,:severity,:measurement,:reason,:action,'open',:now,1)"""),
                {"id": rec_id, "alert": alert_id, "asset": anomaly["asset_id"],
                 "severity": anomaly["severity"], "measurement": json.dumps(recommendation["triggering_measurement"]),
                 "reason": recommendation["reason"], "action": recommendation["action"], "now": now})
            saved = connection.execute(text("SELECT * FROM water_alerts WHERE alert_id=:id"), {"id": alert_id}).mappings().one()
        return self._alert_row(saved), True

    @staticmethod
    def _alert_row(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["evidence"] = json.loads(item.pop("evidence_json"))
        item["is_simulated"] = bool(item["is_simulated"])
        return item

    def list_alerts(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.engine.connect() as connection:
            rows = connection.execute(text("SELECT * FROM water_alerts ORDER BY timestamp DESC LIMIT :limit"), {"limit": max(1, min(limit, 500))}).mappings().all()
        return [self._alert_row(row) for row in rows]

    def recommendations(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.engine.connect() as connection:
            rows = connection.execute(text("SELECT * FROM water_recommendations ORDER BY created_at DESC LIMIT :limit"), {"limit": max(1, min(limit, 500))}).mappings().all()
        return [{**dict(row), "triggering_measurement": json.loads(row["triggering_measurement_json"]),
                 "is_simulated": bool(row["is_simulated"])} for row in rows]

    def alert_action(self, alert_id: str, action: str, actor: str, note: str | None) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc).isoformat()
        with self.engine.begin() as connection:
            row = connection.execute(text("SELECT * FROM water_alerts WHERE alert_id=:id"), {"id": alert_id}).mappings().first()
            if row is None:
                return None
            evidence = json.loads(row["evidence_json"])
            if note:
                evidence["operator_note"] = note
            connection.execute(text("UPDATE water_alerts SET status=:status, evidence_json=:evidence, updated_at=:now, note=:note WHERE alert_id=:id"),
                               {"status": action, "evidence": json.dumps(evidence), "now": now, "note": f"{actor}: {note}" if note else actor, "id": alert_id})
            connection.execute(text("UPDATE water_recommendations SET status=:status WHERE alert_id=:id"), {"status": action, "id": alert_id})
            saved = connection.execute(text("SELECT * FROM water_alerts WHERE alert_id=:id"), {"id": alert_id}).mappings().one()
        return self._alert_row(saved)
