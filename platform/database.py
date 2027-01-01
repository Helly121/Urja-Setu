"""
SQLAlchemy SQLite Persistence Layer for UrjaSetu Control Plane (Phase 6).
Stores edge outputs (derived only, zero raw metrics), node heartbeats,
automated/human-approved decisions, energy theft cases, users, and actuator logs.
All stored telemetry & KPI counters represent simulated data (is_simulated=True).
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
from typing import Any
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    create_engine,
    inspect,
    select,
    text,
    update,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from edge.schemas import EdgeOutput, NodeHeartbeat, assert_no_raw_fields
from sensors.config import PlatformConfig, load_platform_config


def hash_password(password: str, salt_hex: str | None = None) -> str:
    """Hash a password with PBKDF2-HMAC-SHA256."""
    salt = bytes.fromhex(salt_hex) if salt_hex else os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return f"pbkdf2_sha256${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored PBKDF2-HMAC-SHA256 hash."""
    try:
        algo, salt_hex, digest_hex = stored_hash.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        candidate = hash_password(password, salt_hex=salt_hex)
        return hmac.compare_digest(candidate, stored_hash)
    except Exception:
        return False


class Base(DeclarativeBase):
    pass


class UserRow(Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(64), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    allowed_verticals_json: Mapped[str] = mapped_column(Text, nullable=False)
    allowed_nodes_json: Mapped[str] = mapped_column(Text, nullable=False)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class EdgeOutputRow(Base):
    __tablename__ = "edge_outputs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    vertical: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    device_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    anomaly_score: Mapped[float] = mapped_column(Float, nullable=False)
    alert_triggered: Mapped[bool] = mapped_column(Boolean, index=True, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    health_score: Mapped[float] = mapped_column(Float, nullable=False)
    inference_latency_ms: Mapped[float] = mapped_column(Float, nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    window_samples: Mapped[int] = mapped_column(Integer, nullable=False)
    quality_status: Mapped[str] = mapped_column(String(32), nullable=False)
    alert_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_bytes_kept_local: Mapped[int] = mapped_column(Integer, nullable=False)
    derived_bytes_sent: Mapped[int] = mapped_column(Integer, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class NodeHeartbeatRow(Base):
    __tablename__ = "node_heartbeats"

    node_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    vertical: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    cpu_percent: Mapped[float] = mapped_column(Float, nullable=False)
    memory_mb: Mapped[float] = mapped_column(Float, nullable=False)
    memory_budget_mb: Mapped[int] = mapped_column(Integer, nullable=False)
    cpus_budget: Mapped[float] = mapped_column(Float, nullable=False)
    resource_profile: Mapped[str] = mapped_column(String(64), nullable=False)
    inference_latency_p50_ms: Mapped[float] = mapped_column(Float, nullable=False)
    inference_latency_p95_ms: Mapped[float] = mapped_column(Float, nullable=False)
    queue_depth: Mapped[int] = mapped_column(Integer, nullable=False)
    industrial_observation_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    inference_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="available", server_default=text("'available'")
    )
    last_fl_round: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    local_alerts_count: Mapped[int] = mapped_column(Integer, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class DecisionRow(Base):
    __tablename__ = "decisions"

    decision_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    vertical: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    device_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    contributing_features_json: Mapped[str] = mapped_column(Text, nullable=False)
    expected_benefit: Mapped[str] = mapped_column(Text, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False)
    proposed_by: Mapped[str] = mapped_column(String(64), nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    executed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    case_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actuator_command_json: Mapped[str] = mapped_column(Text, nullable=False)
    kpi_impact_json: Mapped[str] = mapped_column(Text, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class TheftCaseRow(Base):
    __tablename__ = "theft_cases"

    case_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    node_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    region_name: Mapped[str] = mapped_column(String(128), nullable=False)
    meter_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    inspection_priority: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    anomaly_type: Mapped[str] = mapped_column(String(64), nullable=False)
    recommended_action: Mapped[str] = mapped_column(String(128), nullable=False)
    decision_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ActuatorEventRow(Base):
    __tablename__ = "actuator_events"

    command_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    decision_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    vertical: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False)
    command_type: Mapped[str] = mapped_column(String(64), nullable=False)
    params_json: Mapped[str] = mapped_column(Text, nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    delivered_via: Mapped[str] = mapped_column(String(32), nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


def _decision_to_dict(row: DecisionRow) -> dict[str, Any]:
    return {
        "decision_id": row.decision_id,
        "vertical": row.vertical,
        "node_id": row.node_id,
        "device_id": row.device_id,
        "action_type": row.action_type,
        "title": row.title,
        "description": row.description,
        "confidence": row.confidence,
        "contributing_features": json.loads(row.contributing_features_json),
        "expected_benefit": row.expected_benefit,
        "risk_level": row.risk_level,
        "status": row.status,
        "requires_approval": row.requires_approval,
        "proposed_by": row.proposed_by,
        "reviewed_by": row.reviewed_by,
        "executed_by": row.executed_by,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
        "executed_at": row.executed_at.isoformat() if row.executed_at else None,
        "case_id": row.case_id,
        "actuator_command": json.loads(row.actuator_command_json),
        "kpi_impact": json.loads(row.kpi_impact_json),
        "is_simulated": row.is_simulated,
    }


def _case_to_dict(row: TheftCaseRow) -> dict[str, Any]:
    return {
        "case_id": row.case_id,
        "node_id": row.node_id,
        "region_name": row.region_name,
        "meter_id": row.meter_id,
        "score": row.score,
        "inspection_priority": row.inspection_priority,
        "status": row.status,
        "anomaly_type": row.anomaly_type,
        "recommended_action": row.recommended_action,
        "decision_id": row.decision_id,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
        "is_simulated": row.is_simulated,
    }


class ControlPlaneStore:
    """Thread-safe SQLAlchemy repository backing the Phase 6 FastAPI control plane."""

    def __init__(self, db_path: str | Path | None = None, config: PlatformConfig | None = None) -> None:
        self.config = config or load_platform_config()
        resolved = Path(db_path or self.config.phase6.db_path)
        resolved.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = resolved
        self.engine = create_engine(
            f"sqlite:///{resolved.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(self.engine)
        heartbeat_columns = {
            column["name"] for column in inspect(self.engine).get_columns("node_heartbeats")
        }
        heartbeat_migrations = {
            "inference_status": (
                "VARCHAR(24) NOT NULL DEFAULT 'available'"
            ),
            "industrial_observation_count": "INTEGER NOT NULL DEFAULT 0",
        }
        missing_heartbeat_columns = {
            name: definition
            for name, definition in heartbeat_migrations.items()
            if name not in heartbeat_columns
        }
        if missing_heartbeat_columns:
            with self.engine.begin() as connection:
                for name, definition in missing_heartbeat_columns.items():
                    connection.execute(
                        text(
                            f"ALTER TABLE node_heartbeats ADD COLUMN "
                            f"{name} {definition}"
                        )
                    )
        self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.seed_users()

    def session(self) -> Session:
        return self.SessionLocal()

    def close(self) -> None:
        self.engine.dispose()

    def seed_users(self) -> None:
        with self.session() as db:
            for u in self.config.phase6.auth.seeded_users:
                existing = db.get(UserRow, u.username)
                if existing is None:
                    db.add(
                        UserRow(
                            username=u.username,
                            password_hash=hash_password(u.password),
                            role=u.role,
                            allowed_verticals_json=json.dumps(u.allowed_verticals),
                            allowed_nodes_json=json.dumps(u.allowed_nodes),
                            disabled=False,
                        )
                    )
                else:
                    if not verify_password(u.password, existing.password_hash):
                        existing.password_hash = hash_password(u.password)
                    existing.role = u.role
                    existing.allowed_verticals_json = json.dumps(u.allowed_verticals)
                    existing.allowed_nodes_json = json.dumps(u.allowed_nodes)
            db.commit()

    def get_user(self, username: str) -> UserRow | None:
        with self.session() as db:
            return db.get(UserRow, username)

    def upsert_heartbeat(self, hb: NodeHeartbeat) -> dict[str, Any]:
        payload = hb.model_dump(mode="json")
        assert_no_raw_fields(payload)
        with self.session() as db:
            row = db.get(NodeHeartbeatRow, hb.node_id)
            if row is None:
                row = NodeHeartbeatRow(
                    node_id=hb.node_id,
                    vertical=hb.vertical,
                    ts=hb.ts,
                    cpu_percent=hb.cpu_percent,
                    memory_mb=hb.memory_mb,
                    memory_budget_mb=hb.memory_budget_mb,
                    cpus_budget=hb.cpus_budget,
                    resource_profile=hb.resource_profile,
                    inference_latency_p50_ms=hb.inference_latency_p50_ms,
                    inference_latency_p95_ms=hb.inference_latency_p95_ms,
                    queue_depth=hb.queue_depth,
                    industrial_observation_count=hb.industrial_observation_count,
                    model_version=hb.model_version,
                    inference_status=hb.inference_status,
                    last_fl_round=hb.last_fl_round,
                    status=hb.status,
                    local_alerts_count=hb.local_alerts_count,
                    is_simulated=True,
                )
                db.add(row)
            else:
                row.vertical = hb.vertical
                row.ts = hb.ts
                row.cpu_percent = hb.cpu_percent
                row.memory_mb = hb.memory_mb
                row.memory_budget_mb = hb.memory_budget_mb
                row.cpus_budget = hb.cpus_budget
                row.resource_profile = hb.resource_profile
                row.inference_latency_p50_ms = hb.inference_latency_p50_ms
                row.inference_latency_p95_ms = hb.inference_latency_p95_ms
                row.queue_depth = hb.queue_depth
                row.industrial_observation_count = hb.industrial_observation_count
                row.model_version = hb.model_version
                row.inference_status = hb.inference_status
                row.last_fl_round = hb.last_fl_round
                row.status = hb.status
                row.local_alerts_count = hb.local_alerts_count
            db.commit()
        return payload

    def record_edge_output(self, out: EdgeOutput) -> tuple[bool, dict[str, Any]]:
        payload = out.model_dump(mode="json")
        assert_no_raw_fields(payload)
        derived_bytes = len(json.dumps(payload).encode("utf-8"))
        # Raw telemetry never leaves the node; local window samples stay on the edge node.
        raw_kept_bytes = max(1, int(out.window_samples)) * int(self.config.phase6.kpi.raw_reading_bytes_est)

        with self.session() as db:
            existing = db.scalar(
                select(EdgeOutputRow).where(EdgeOutputRow.idempotency_key == out.idempotency_key)
            )
            if existing is not None:
                return False, payload
            row = EdgeOutputRow(
                idempotency_key=out.idempotency_key,
                node_id=out.node_id,
                vertical=out.vertical,
                device_id=out.device_id,
                ts=out.ts,
                anomaly_score=out.anomaly_score,
                alert_triggered=out.alert_triggered,
                severity=out.severity,
                health_score=out.health_score,
                inference_latency_ms=out.inference_latency_ms,
                model_version=out.model_version,
                window_samples=out.window_samples,
                quality_status=out.quality_status,
                alert_reason=out.alert_reason,
                raw_bytes_kept_local=raw_kept_bytes,
                derived_bytes_sent=derived_bytes,
                is_simulated=True,
            )
            db.add(row)
            db.commit()
        return True, payload

    def list_heartbeats(self, vertical: str | None = None) -> list[dict[str, Any]]:
        with self.session() as db:
            q = select(NodeHeartbeatRow)
            if vertical:
                q = q.where(NodeHeartbeatRow.vertical == vertical)
            rows = db.scalars(q.order_by(NodeHeartbeatRow.node_id)).all()
            return [
                {
                    "node_id": r.node_id,
                    "vertical": r.vertical,
                    "ts": r.ts.isoformat(),
                    "cpu_percent": r.cpu_percent,
                    "memory_mb": r.memory_mb,
                    "memory_budget_mb": r.memory_budget_mb,
                    "cpus_budget": r.cpus_budget,
                    "resource_profile": r.resource_profile,
                    "inference_latency_p50_ms": r.inference_latency_p50_ms,
                    "inference_latency_p95_ms": r.inference_latency_p95_ms,
                    "queue_depth": r.queue_depth,
                    "industrial_observation_count": r.industrial_observation_count,
                    "model_version": r.model_version,
                    "inference_status": r.inference_status,
                    "last_fl_round": r.last_fl_round,
                    "status": r.status,
                    "local_alerts_count": r.local_alerts_count,
                    "is_simulated": r.is_simulated,
                }
                for r in rows
            ]

    def list_latest_devices(self, vertical: str | None = None) -> list[dict[str, Any]]:
        with self.session() as db:
            q = select(EdgeOutputRow).order_by(EdgeOutputRow.id.desc()).limit(500)
            if vertical:
                q = select(EdgeOutputRow).where(EdgeOutputRow.vertical == vertical).order_by(EdgeOutputRow.id.desc()).limit(500)
            rows = db.scalars(q).all()
            latest: dict[tuple[str, str], dict[str, Any]] = {}
            for r in rows:
                key = (r.node_id, r.device_id)
                if key not in latest:
                    latest[key] = {
                        "vertical": r.vertical,
                        "node_id": r.node_id,
                        "device_id": r.device_id,
                        "ts": r.ts.isoformat(),
                        "anomaly_score": r.anomaly_score,
                        "alert_triggered": r.alert_triggered,
                        "severity": r.severity,
                        "health_score": r.health_score,
                        "inference_latency_ms": r.inference_latency_ms,
                        "quality_status": r.quality_status,
                        "alert_reason": r.alert_reason,
                        "is_simulated": r.is_simulated,
                    }
            return list(latest.values())

    def list_alerts(self, vertical: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self.session() as db:
            q = select(EdgeOutputRow).where(EdgeOutputRow.alert_triggered.is_(True))
            if vertical:
                q = q.where(EdgeOutputRow.vertical == vertical)
            rows = db.scalars(q.order_by(EdgeOutputRow.id.desc()).limit(limit)).all()
            return [
                {
                    "idempotency_key": r.idempotency_key,
                    "vertical": r.vertical,
                    "node_id": r.node_id,
                    "device_id": r.device_id,
                    "ts": r.ts.isoformat(),
                    "anomaly_score": r.anomaly_score,
                    "severity": r.severity,
                    "health_score": r.health_score,
                    "inference_latency_ms": r.inference_latency_ms,
                    "quality_status": r.quality_status,
                    "alert_reason": r.alert_reason,
                    "is_simulated": r.is_simulated,
                }
                for r in rows
            ]

    def create_decision(self, data: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        with self.session() as db:
            row = DecisionRow(
                decision_id=data["decision_id"],
                vertical=data["vertical"],
                node_id=data["node_id"],
                device_id=data["device_id"],
                action_type=data["action_type"],
                title=data["title"],
                description=data["description"],
                confidence=float(data["confidence"]),
                contributing_features_json=json.dumps(data.get("contributing_features", [])),
                expected_benefit=data["expected_benefit"],
                risk_level=data["risk_level"],
                status=data.get("status", "proposed"),
                requires_approval=bool(data.get("requires_approval", True)),
                proposed_by=data.get("proposed_by", "decision-engine"),
                reviewed_by=data.get("reviewed_by"),
                executed_by=data.get("executed_by"),
                created_at=now,
                updated_at=now,
                executed_at=now if data.get("status") == "executed" else None,
                case_id=data.get("case_id"),
                actuator_command_json=json.dumps(data.get("actuator_command", {})),
                kpi_impact_json=json.dumps(data.get("kpi_impact", {})),
                is_simulated=True,
            )
            db.add(row)
            db.commit()
            return _decision_to_dict(row)

    def get_decision(self, decision_id: str) -> dict[str, Any] | None:
        with self.session() as db:
            row = db.get(DecisionRow, decision_id)
            return _decision_to_dict(row) if row else None

    def find_open_decision(self, vertical: str, node_id: str, device_id: str, action_type: str) -> dict[str, Any] | None:
        with self.session() as db:
            row = db.scalar(
                select(DecisionRow).where(
                    DecisionRow.vertical == vertical,
                    DecisionRow.node_id == node_id,
                    DecisionRow.device_id == device_id,
                    DecisionRow.action_type == action_type,
                    DecisionRow.status.in_(["proposed", "approved"]),
                )
            )
            return _decision_to_dict(row) if row else None

    def list_decisions(self, vertical: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        with self.session() as db:
            q = select(DecisionRow)
            if vertical:
                q = q.where(DecisionRow.vertical == vertical)
            if status:
                q = q.where(DecisionRow.status == status)
            rows = db.scalars(q.order_by(DecisionRow.created_at.desc())).all()
            return [_decision_to_dict(r) for r in rows]

    def update_decision_status(
        self,
        decision_id: str,
        *,
        status: str,
        actor: str,
        expected_status: str,
        is_execution: bool = False,
    ) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc)
        with self.session() as db:
            values: dict[str, Any] = {"status": status, "updated_at": now}
            if status in ("approved", "rejected"):
                values["reviewed_by"] = actor
            if is_execution and status == "executed":
                values["executed_by"] = actor
                values["executed_at"] = now
            result = db.execute(
                update(DecisionRow)
                .where(
                    DecisionRow.decision_id == decision_id,
                    DecisionRow.status == expected_status,
                )
                .values(**values)
            )
            if result.rowcount != 1:
                return None
            db.commit()
            row = db.get(DecisionRow, decision_id)
            if row is None:
                return None
            return _decision_to_dict(row)

    def create_or_update_case(self, data: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        with self.session() as db:
            row = db.get(TheftCaseRow, data["case_id"])
            if row is None:
                row = TheftCaseRow(
                    case_id=data["case_id"],
                    node_id=data["node_id"],
                    region_name=data["region_name"],
                    meter_id=data["meter_id"],
                    score=float(data["score"]),
                    inspection_priority=data["inspection_priority"],
                    status=data.get("status", "Investigation Created"),
                    anomaly_type=data.get("anomaly_type", "High Anomaly Score"),
                    recommended_action=data.get("recommended_action", "request-inspection"),
                    decision_id=data.get("decision_id"),
                    created_at=now,
                    updated_at=now,
                    is_simulated=True,
                )
                db.add(row)
            else:
                row.score = max(row.score, float(data["score"]))
                row.inspection_priority = data["inspection_priority"]
                row.status = data.get("status", row.status)
                row.updated_at = now
            db.commit()
            return _case_to_dict(row)

    def list_cases(self, node_id: str | None = None) -> list[dict[str, Any]]:
        with self.session() as db:
            q = select(TheftCaseRow)
            if node_id:
                q = q.where(TheftCaseRow.node_id == node_id)
            rows = db.scalars(q.order_by(TheftCaseRow.updated_at.desc())).all()
            return [_case_to_dict(r) for r in rows]

    def record_actuator_event(self, payload: dict[str, Any], delivered_via: str) -> None:
        with self.session() as db:
            row = ActuatorEventRow(
                command_id=payload["command_id"],
                decision_id=payload.get("decision_id"),
                vertical=payload["vertical"],
                node_id=payload["node_id"],
                device_id=payload["device_id"],
                command_type=payload["command_type"],
                params_json=json.dumps(payload.get("params", {})),
                issued_at=datetime.now(timezone.utc),
                delivered_via=delivered_via,
                is_simulated=True,
            )
            db.add(row)
            db.commit()

    def compute_kpis(
        self,
        *,
        allowed_verticals: list[str] | None = None,
        allowed_nodes: list[str] | None = None,
    ) -> dict[str, Any]:
        """Compute KPI metrics honestly from persisted SQLite counters."""
        with self.session() as db:
            edge_rows = db.scalars(select(EdgeOutputRow)).all()
            dec_rows = db.scalars(select(DecisionRow)).all()
            act_rows = db.scalars(select(ActuatorEventRow)).all()

        def _permit(v: str, nid: str) -> bool:
            if allowed_verticals is not None and "*" not in allowed_verticals and v not in allowed_verticals:
                return False
            if allowed_nodes is not None and "*" not in allowed_nodes and nid not in allowed_nodes:
                return False
            return True

        f_edges = [r for r in edge_rows if _permit(r.vertical, r.node_id)]
        f_decs = [r for r in dec_rows if _permit(r.vertical, r.node_id)]
        f_acts = [r for r in act_rows if _permit(r.vertical, r.node_id)]

        raw_kept = sum(r.raw_bytes_kept_local for r in f_edges)
        derived_sent = sum(r.derived_bytes_sent for r in f_edges)
        bytes_not_transmitted = max(0, raw_kept - derived_sent)
        latencies = [r.inference_latency_ms for r in f_edges]
        mean_latency = round(sum(latencies) / len(latencies), 4) if latencies else 0.0

        executed_decs = [d for d in f_decs if d.status == "executed"]
        delay_reductions: list[float] = []
        downtime_avoided = 0.0
        energy_saved = 0.0
        for d in executed_decs:
            imp = json.loads(d.kpi_impact_json)
            if "delay_reduction_pct" in imp:
                delay_reductions.append(float(imp["delay_reduction_pct"]))
            downtime_avoided += float(imp.get("downtime_avoided_min", 0.0))
            energy_saved += float(imp.get("energy_saved_kwh", 0.0))

        mean_delay_reduction = (
            round(sum(delay_reductions) / len(delay_reductions), 2) if delay_reductions else 0.0
        )
        return {
            "is_simulated": True,
            "edge_outputs_ingested": len(f_edges),
            "alerts_triggered": sum(1 for r in f_edges if r.alert_triggered),
            "decisions_proposed": len(f_decs),
            "decisions_executed": len(executed_decs),
            "actuator_commands_dispatched": len(f_acts),
            "delay_reduction_pct": mean_delay_reduction,
            "downtime_avoided_min": round(downtime_avoided, 2),
            "energy_saved_kwh": round(energy_saved, 2),
            "mean_detection_latency_ms": mean_latency,
            "raw_bytes_kept_local": raw_kept,
            "derived_bytes_transmitted": derived_sent,
            "raw_bytes_not_transmitted": bytes_not_transmitted,
        }
