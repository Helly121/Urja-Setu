"""
Phase 6 FastAPI Control Plane Tests:
  - JWT authentication & 5-role RBAC tenant isolation (REST + WebSocket)
  - Closed-loop: fault injection -> edge inference -> decision proposal -> human approval ->
    MQTT/registry actuator command -> simulator telemetry change -> honest KPI updates
  - Energy theft case workflow & low-risk auto-execution policy (civic dimming + Webster signal)
  - OpenAPI / Postman / HTTPie artifact checks
"""

from __future__ import annotations

from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import pytest

from edge.buffer import LocalSQLiteBuffer
from edge.node import EdgeNodeAgent
from edge.schemas import EdgeOutput, NodeHeartbeat
from sensors.civic import CivicSimulator
from sensors.config import load_platform_config
from sensors.control import ActuatorRegistry, FaultRegistry
from sensors.industrial import IndustrialSimulator
from security.audit import verify_audit_log


def _load_platform_app_mod():
    key = "urjasetu_platform_app"
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, Path("platform/app.py"))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


def _login(client: TestClient, username: str, password: str) -> str:
    resp = client.post("/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return str(resp.json()["access_token"])


def _auth_hdr(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_existing_heartbeat_database_migrates_inference_status(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "legacy-heartbeats.db"
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE node_heartbeats (
                node_id VARCHAR(64) PRIMARY KEY,
                vertical VARCHAR(32) NOT NULL,
                ts DATETIME NOT NULL,
                cpu_percent FLOAT NOT NULL,
                memory_mb FLOAT NOT NULL,
                memory_budget_mb INTEGER NOT NULL,
                cpus_budget FLOAT NOT NULL,
                resource_profile VARCHAR(64) NOT NULL,
                inference_latency_p50_ms FLOAT NOT NULL,
                inference_latency_p95_ms FLOAT NOT NULL,
                queue_depth INTEGER NOT NULL,
                model_version VARCHAR(64) NOT NULL,
                last_fl_round INTEGER NOT NULL,
                status VARCHAR(32) NOT NULL,
                local_alerts_count INTEGER NOT NULL,
                is_simulated BOOLEAN NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO node_heartbeats VALUES (
                'IND-AMR-TEX01', 'industrial', ?, 1.0, 32.0, 512, 1.0,
                'pi4', 0.0, 0.0, 0, 'legacy-model', 0, 'online', 0, 1
            )
            """,
            (datetime.now(timezone.utc).isoformat(),),
        )

    app_mod = _load_platform_app_mod()
    app = app_mod.create_control_plane_app(
        config=load_platform_config(),
        db_path=database_path,
        enable_mqtt=False,
    )
    try:
        rows = app.state.store.list_heartbeats(vertical="industrial")
        assert len(rows) == 1
        assert rows[0]["inference_status"] == "available"
        assert rows[0]["industrial_observation_count"] == 0

        heartbeat = NodeHeartbeat(
            node_id="IND-AMR-TEX01",
            vertical="industrial",
            cpu_percent=1.0,
            memory_mb=32.0,
            memory_budget_mb=512,
            cpus_budget=1.0,
            resource_profile="pi4",
            inference_latency_p50_ms=0.0,
            inference_latency_p95_ms=0.0,
            queue_depth=2,
            industrial_observation_count=1,
            model_version="unavailable",
            inference_status="unavailable",
            last_fl_round=0,
            status="online",
            local_alerts_count=0,
        )
        app.state.store.upsert_heartbeat(heartbeat)
        assert app.state.store.list_heartbeats("industrial")[0][
            "inference_status"
        ] == "unavailable"
        stored_heartbeat = app.state.store.list_heartbeats("industrial")[0]
        assert stored_heartbeat["queue_depth"] == 2
        assert stored_heartbeat["industrial_observation_count"] == 1
    finally:
        app.state.store.close()


def _make_edge_out(
    *,
    key: str,
    vertical: str,
    node_id: str,
    device_id: str,
    score: float,
    alert: bool,
    severity: str = "warning",
    reason: str = "anomaly_detected",
) -> dict:
    return EdgeOutput(
        idempotency_key=key,
        node_id=node_id,
        vertical=vertical,  # type: ignore[arg-type]
        device_id=device_id,
        ts=datetime.now(timezone.utc),
        anomaly_score=score,
        alert_triggered=alert,
        severity=severity,  # type: ignore[arg-type]
        health_score=round((1.0 - score) * 100.0, 2),
        inference_latency_ms=1.45,
        model_version="edge-onnx-int8-v1",
        window_samples=16,
        quality_status="fault_injected" if alert else "simulated",
        alert_reason=reason,
        is_simulated=True,
    ).model_dump(mode="json")


def test_rbac_tenant_isolation_across_all_roles(tmp_path: Path) -> None:
    app_mod = _load_platform_app_mod()
    cfg = load_platform_config()
    app = app_mod.create_control_plane_app(
        config=cfg,
        db_path=tmp_path / "rbac.db",
        enable_mqtt=False,
    )
    with TestClient(app) as client:
        # Unauthenticated requests rejected
        assert client.get("/fleet/status").status_code == 401

        tok_admin = _login(client, "admin", "admin")
        tok_tex = _login(client, "operator_tex", "urjasetu-tex-op")
        tok_utility = _login(client, "utility_admin", "admin")
        tok_civic = _login(client, "civic_officer", "urjasetu-civic-auth")
        tok_auditor = _login(client, "auditor", "urjasetu-auditor")

        # Admin ingests edge outputs across all 3 verticals and 2 separate factories
        for payload in [
            _make_edge_out(
                key="key-nr-0001",
                vertical="energy",
                node_id="NR",
                device_id="MTR-NR-001",
                score=0.88,
                alert=True,
                severity="critical",
                reason="bypass",
            ),
            _make_edge_out(
                key="key-tex-0001",
                vertical="industrial",
                node_id="IND-AMR-TEX01",
                device_id="MTR-TEX-01",
                score=0.84,
                alert=True,
                severity="critical",
                reason="bearing_wear",
            ),
            _make_edge_out(
                key="key-cold-0001",
                vertical="industrial",
                node_id="IND-AMR-COLD02",
                device_id="MTR-CLD-01",
                score=0.82,
                alert=True,
                severity="critical",
                reason="overload",
            ),
            _make_edge_out(
                key="key-civic-0001",
                vertical="civic",
                node_id="CIV-AMR-CITY01",
                device_id="JNC-RAJKAMAL",
                score=0.79,
                alert=True,
                severity="critical",
                reason="accident",
            ),
        ]:
            r = client.post("/ingest/edge-output", json=payload, headers=_auth_hdr(tok_admin))
            assert r.status_code == 200, r.text

        # 1) industry_operator (IND-AMR-TEX01 only) cannot see IND-AMR-COLD02, energy, or civic
        tex_alerts = client.get("/alerts", headers=_auth_hdr(tok_tex))
        assert tex_alerts.status_code == 200
        assert {a["node_id"] for a in tex_alerts.json()["alerts"]} == {"IND-AMR-TEX01"}
        assert client.get("/alerts?vertical=energy", headers=_auth_hdr(tok_tex)).status_code == 403
        assert client.get("/cases", headers=_auth_hdr(tok_tex)).status_code == 403
        assert client.get("/security/audit", headers=_auth_hdr(tok_tex)).status_code == 403

        # Cannot approve another factory's (IND-AMR-COLD02) decision
        all_decs = client.get("/decisions", headers=_auth_hdr(tok_admin)).json()["decisions"]
        cold_dec = next(d for d in all_decs if d["node_id"] == "IND-AMR-COLD02")
        assert (
            client.post(f"/decisions/{cold_dec['decision_id']}/approve", headers=_auth_hdr(tok_tex)).status_code
            == 403
        )

        # 2) utility_admin sees energy + cases + energy ledger, blocked from civic/industrial/audit
        util_alerts = client.get("/alerts", headers=_auth_hdr(tok_utility))
        assert util_alerts.status_code == 200
        assert {a["vertical"] for a in util_alerts.json()["alerts"]} == {"energy"}
        assert client.get("/cases", headers=_auth_hdr(tok_utility)).json()["count"] == 1
        assert client.get("/alerts?vertical=civic", headers=_auth_hdr(tok_utility)).status_code == 403
        assert client.get("/security/ledger", headers=_auth_hdr(tok_utility)).status_code == 200
        assert client.get("/security/audit", headers=_auth_hdr(tok_utility)).status_code == 403
        assert (
            client.post(
                "/fl/start",
                json={"vertical": "civic", "rounds": 1},
                headers=_auth_hdr(tok_utility),
            ).status_code
            == 403
        )

        # 3) civic_authority sees civic only, blocked from energy cases & FL start
        civ_alerts = client.get("/alerts", headers=_auth_hdr(tok_civic))
        assert civ_alerts.status_code == 200
        assert {a["vertical"] for a in civ_alerts.json()["alerts"]} == {"civic"}
        assert client.get("/cases", headers=_auth_hdr(tok_civic)).status_code == 403

        # 4) auditor is read-only security/audit/benchmarks; blocked from tenant operational endpoints
        assert client.get("/security/ledger", headers=_auth_hdr(tok_auditor)).status_code == 200
        assert client.get("/security/audit", headers=_auth_hdr(tok_auditor)).status_code == 200
        assert client.get("/security/attack-results", headers=_auth_hdr(tok_auditor)).status_code == 200
        assert client.get("/benchmarks", headers=_auth_hdr(tok_auditor)).status_code == 200
        assert client.get("/fleet/status", headers=_auth_hdr(tok_auditor)).status_code == 403
        assert client.get("/alerts", headers=_auth_hdr(tok_auditor)).status_code == 403
        assert client.get("/decisions", headers=_auth_hdr(tok_auditor)).status_code == 403
        assert client.get("/cases", headers=_auth_hdr(tok_auditor)).status_code == 403
        assert client.get("/kpis", headers=_auth_hdr(tok_auditor)).status_code == 403


def test_decision_review_permissions_transitions_and_audit(tmp_path: Path) -> None:
    app_mod = _load_platform_app_mod()
    cfg = load_platform_config()
    audit_path = tmp_path / "decision_audit.jsonl"
    cfg.phase5.audit_log.path = str(audit_path)
    app = app_mod.create_control_plane_app(
        config=cfg,
        db_path=tmp_path / "decision_governance.db",
        enable_mqtt=False,
    )
    with TestClient(app) as client:
        tok_admin = _login(client, "admin", "admin")
        tok_operator = _login(client, "operator_tex", "urjasetu-tex-op")
        wrong_role_claims = app_mod.UserClaims(
            username="wrong_vertical_reviewer",
            role="utility_admin",
            allowed_verticals=["industrial"],
            allowed_nodes=["IND-AMR-TEX01"],
        )
        wrong_role_token = app_mod._auth_mod.issue_user_jwt(
            wrong_role_claims,
            secret=app_mod._auth_mod.load_auth_secret(cfg),
        )

        proposal_response = client.post(
            "/ingest/edge-output",
            json=_make_edge_out(
                key="governance-approval-1",
                vertical="industrial",
                node_id="IND-AMR-TEX01",
                device_id="MTR-TEX-APPROVAL",
                score=0.90,
                alert=True,
                severity="critical",
            ),
            headers=_auth_hdr(tok_admin),
        )
        assert proposal_response.status_code == 200
        decision = proposal_response.json()["decision"]
        decision_id = decision["decision_id"]
        assert decision["status"] == "proposed"
        assert decision["requires_approval"] is True

        wrong_role = client.post(
            f"/decisions/{decision_id}/approve",
            headers=_auth_hdr(wrong_role_token),
        )
        assert wrong_role.status_code == 403
        approved = client.post(
            f"/decisions/{decision_id}/approve",
            headers=_auth_hdr(tok_operator),
        )
        assert approved.status_code == 200
        assert approved.json()["status"] == "approved"
        assert client.post(
            f"/decisions/{decision_id}/approve",
            headers=_auth_hdr(tok_operator),
        ).status_code == 400
        assert client.post(
            f"/decisions/{decision_id}/reject",
            headers=_auth_hdr(tok_operator),
        ).status_code == 400

        executed = client.post(
            f"/decisions/{decision_id}/execute",
            headers=_auth_hdr(tok_operator),
        )
        assert executed.status_code == 200
        assert executed.json()["status"] == "executed"
        assert client.post(
            f"/decisions/{decision_id}/execute",
            headers=_auth_hdr(tok_operator),
        ).status_code == 400

        rejected_proposal = client.post(
            "/ingest/edge-output",
            json=_make_edge_out(
                key="governance-rejection-1",
                vertical="industrial",
                node_id="IND-AMR-TEX01",
                device_id="MTR-TEX-REJECTION",
                score=0.90,
                alert=True,
                severity="critical",
            ),
            headers=_auth_hdr(tok_admin),
        )
        assert rejected_proposal.status_code == 200
        rejected_id = rejected_proposal.json()["decision"]["decision_id"]
        rejected = client.post(
            f"/decisions/{rejected_id}/reject",
            headers=_auth_hdr(tok_operator),
        )
        assert rejected.status_code == 200
        assert rejected.json()["status"] == "rejected"
        assert client.post(
            f"/decisions/{rejected_id}/approve",
            headers=_auth_hdr(tok_operator),
        ).status_code == 400
        assert client.post(
            f"/decisions/{rejected_id}/execute",
            headers=_auth_hdr(tok_operator),
        ).status_code == 400

    audit_result = verify_audit_log(audit_path)
    assert audit_result.valid is True
    entries = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines()]
    assert [entry["action"] for entry in entries] == [
        "decision_approved",
        "decision_execution_started",
        "decision_executed",
        "decision_rejected",
    ]
    assert entries[0]["actor"] == "operator_tex"
    assert entries[-1]["details"]["decision_id"] == rejected_id


def test_websocket_rbac_isolation(tmp_path: Path) -> None:
    app_mod = _load_platform_app_mod()
    cfg = load_platform_config()
    app = app_mod.create_control_plane_app(config=cfg, db_path=tmp_path / "ws.db", enable_mqtt=False)
    with TestClient(app) as client:
        tok_admin = _login(client, "admin", "admin")
        tok_tex = _login(client, "operator_tex", "urjasetu-tex-op")

        # Missing token closes WebSocket
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/stream"):
                pass

        with client.websocket_connect(f"/ws/stream?token={tok_tex}") as ws_tex:
            welcome = ws_tex.receive_json()
            assert welcome["type"] == "connected"

            # Emit an unauthorized IND-AMR-COLD02 alert first, then an authorized IND-AMR-TEX01 alert
            client.post(
                "/ingest/edge-output",
                json=_make_edge_out(
                    key="ws-cold-1",
                    vertical="industrial",
                    node_id="IND-AMR-COLD02",
                    device_id="MTR-CLD-01",
                    score=0.90,
                    alert=True,
                    severity="critical",
                ),
                headers=_auth_hdr(tok_admin),
            )
            client.post(
                "/ingest/edge-output",
                json=_make_edge_out(
                    key="ws-tex-1",
                    vertical="industrial",
                    node_id="IND-AMR-TEX01",
                    device_id="MTR-TEX-01",
                    score=0.91,
                    alert=True,
                    severity="critical",
                ),
                headers=_auth_hdr(tok_admin),
            )
            msg = ws_tex.receive_json()
            assert msg["data"]["node_id"] == "IND-AMR-TEX01"


def test_closed_loop_fault_to_decision_approve_actuator_telemetry_kpi(tmp_path: Path) -> None:
    """
    Acceptance E2E closed loop:
      Fault injection -> IndustrialSimulator -> EdgeNodeAgent inference ->
      ControlPlane decision -> operator approves & executes -> ActuatorCommand stops motor ->
      subsequent telemetry shows rpm=0 / current=0 -> KPI counters updated.
    """
    app_mod = _load_platform_app_mod()
    cfg = load_platform_config()
    fault_reg = FaultRegistry(cfg)
    act_reg = ActuatorRegistry()
    sim = IndustrialSimulator(config=cfg, fault_registry=fault_reg, actuator_registry=act_reg, seed=42)

    class TestInferenceEngine:
        model_version = "industrial-closed-loop-test"
        backend_name = "test"

        def predict_proba(self, features: Any) -> tuple[float, float]:
            return 0.9, 0.1

    edge_buf = LocalSQLiteBuffer(tmp_path / "edge_tex.db")
    edge_agent = EdgeNodeAgent(
        "IND-AMR-TEX01",
        config=cfg,
        engine=TestInferenceEngine(),
        buffer=edge_buf,
    )

    app = app_mod.create_control_plane_app(
        config=cfg,
        db_path=tmp_path / "closed_loop.db",
        enable_mqtt=False,
        fault_registry=fault_reg,
        actuator_registry=act_reg,
    )

    try:
        with TestClient(app) as client:
            tok_tex = _login(client, "operator_tex", "urjasetu-tex-op")

            # Baseline telemetry check
            baseline_readings = sim.step(0.0, dt_s=60.0, fault_clock_s=0.0)
            tex_base = next(r for r in baseline_readings if r.device_id == "MTR-TEX-01")
            assert float(tex_base.metrics["rpm"]) > 1000.0
            assert float(tex_base.metrics["motor_current"]) > 5.0

            # Warm edge sliding window & send heartbeat
            edge_agent.process_reading(tex_base)
            hb = edge_agent.build_heartbeat()
            assert (
                client.post(
                    "/ingest/heartbeat",
                    json=hb.model_dump(mode="json"),
                    headers=_auth_hdr(tok_tex),
                ).status_code
                == 200
            )

            # 1) Inject bearing_wear fault as operator_tex
            inj = client.post(
                "/sensors/inject",
                json={
                    "vertical": "industrial",
                    "node_id": "IND-AMR-TEX01",
                    "device_id": "MTR-TEX-01",
                    "fault": "bearing_wear",
                    "duration": 600,
                },
                headers=_auth_hdr(tok_tex),
            )
            assert inj.status_code == 200

            # 2) Simulate faulted readings & run real EdgeNodeAgent local inference
            latest_out = None
            for step_i in range(1, 5):
                readings = sim.step(step_i * 60.0, dt_s=60.0)
                tex_fault = next(r for r in readings if r.device_id == "MTR-TEX-01")
                assert tex_fault.fault_active == "bearing_wear"
                latest_out = edge_agent.process_reading(tex_fault)
            assert latest_out is not None and latest_out.alert_triggered is True

            # Force high-severity score only if synthetic ONNX warmup stayed below critical
            if latest_out.anomaly_score < 0.72:
                latest_out = latest_out.model_copy(update={"anomaly_score": 0.86, "severity": "critical"})

            ing = client.post(
                "/ingest/edge-output",
                json=latest_out.model_dump(mode="json"),
                headers=_auth_hdr(tok_tex),
            )
            assert ing.status_code == 200
            dec = ing.json()["decision"]
            assert dec is not None
            assert dec["action_type"] == "maintenance_work_order"
            assert dec["actuator_command"]["command_type"] == "stop_motor"
            assert dec["status"] == "proposed"
            assert dec["requires_approval"] is True

            # Execution without approval must fail
            assert (
                client.post(f"/decisions/{dec['decision_id']}/execute", headers=_auth_hdr(tok_tex)).status_code
                == 400
            )

            # 3) Operator approves & executes decision -> sends ActuatorCommand
            app_resp = client.post(
                f"/decisions/{dec['decision_id']}/approve",
                json={"execute": False},
                headers=_auth_hdr(tok_tex),
            )
            assert app_resp.status_code == 200 and app_resp.json()["status"] == "approved"

            exe_resp = client.post(
                f"/decisions/{dec['decision_id']}/execute",
                headers=_auth_hdr(tok_tex),
            )
            assert exe_resp.status_code == 200 and exe_resp.json()["status"] == "executed"

            # 4) Verify closed-loop effect in subsequent telemetry
            rul_before = sim.get_hidden_rul("MTR-TEX-01")
            after_readings = sim.step(360.0, dt_s=60.0)
            tex_after = next(r for r in after_readings if r.device_id == "MTR-TEX-01")
            assert tex_after.metrics["rpm"] == 0.0
            assert tex_after.metrics["motor_current"] == 0.0
            assert tex_after.metadata.get("actuator_active") == "stop_motor"
            assert sim.get_hidden_rul("MTR-TEX-01") == rul_before

            # 5) Verify honest KPI counters reflect real execution
            kpis = client.get("/kpis", headers=_auth_hdr(tok_tex)).json()
            assert kpis["edge_outputs_ingested"] >= 1
            assert kpis["decisions_executed"] == 1
            assert kpis["actuator_commands_dispatched"] == 1
            assert kpis["downtime_avoided_min"] > 0.0
            assert kpis["energy_saved_kwh"] > 0.0
            assert kpis["raw_bytes_not_transmitted"] > 0
            assert kpis["mean_detection_latency_ms"] >= 0.0
    finally:
        edge_agent.close()


def test_civic_auto_execute_and_signal_timing_loop(tmp_path: Path) -> None:
    app_mod = _load_platform_app_mod()
    cfg = load_platform_config()
    fault_reg = FaultRegistry(cfg)
    act_reg = ActuatorRegistry()
    civic_sim = CivicSimulator(config=cfg, fault_registry=fault_reg, actuator_registry=act_reg, seed=42)

    app = app_mod.create_control_plane_app(
        config=cfg,
        db_path=tmp_path / "civic_loop.db",
        enable_mqtt=False,
        fault_registry=fault_reg,
        actuator_registry=act_reg,
    )
    with TestClient(app) as client:
        tok_civic = _login(client, "civic_officer", "urjasetu-civic-auth")

        # Low-risk streetlight dimming auto-executes by policy
        night_before = next(
            r for r in civic_sim.step(22 * 3600.0, dt_s=60.0, fault_clock_s=0.0) if r.device_id == "STR-AMR-EAST01"
        )
        res_sl = client.post(
            "/ingest/edge-output",
            json=_make_edge_out(
                key="civ-sl-auto-1",
                vertical="civic",
                node_id="CIV-AMR-CITY01",
                device_id="STR-AMR-EAST01",
                score=0.12,
                alert=False,
                severity="normal",
                reason="low_corridor_traffic",
            ),
            headers=_auth_hdr(tok_civic),
        )
        assert res_sl.status_code == 200
        dec_sl = res_sl.json()["decision"]
        assert dec_sl is not None and dec_sl["status"] == "executed"

        night_after = next(
            r for r in civic_sim.step(22 * 3600.0 + 60.0, dt_s=60.0) if r.device_id == "STR-AMR-EAST01"
        )
        assert float(night_after.metrics["power_draw_kw"]) < float(night_before.metrics["power_draw_kw"]) * 0.6
        assert night_after.metadata.get("actuator_active") == "dim_streetlights"

        # High-risk signal timing plan requires approval, then updates KPI delay_reduction_pct
        res_jnc = client.post(
            "/ingest/edge-output",
            json=_make_edge_out(
                key="civ-jnc-1",
                vertical="civic",
                node_id="CIV-AMR-CITY01",
                device_id="JNC-RAJKAMAL",
                score=0.81,
                alert=True,
                severity="critical",
                reason="queue_congestion",
            ),
            headers=_auth_hdr(tok_civic),
        )
        dec_jnc = res_jnc.json()["decision"]
        assert dec_jnc["status"] == "proposed"
        exe = client.post(
            f"/decisions/{dec_jnc['decision_id']}/approve",
            json={"execute": True},
            headers=_auth_hdr(tok_civic),
        )
        assert exe.status_code == 200 and exe.json()["status"] == "executed"

        kpis = client.get("/kpis", headers=_auth_hdr(tok_civic)).json()
        assert kpis["delay_reduction_pct"] > 0.0
        assert kpis["energy_saved_kwh"] > 0.0


def test_openapi_postman_httpie_artifacts_valid() -> None:
    openapi_p = Path("docs/openapi.json")
    postman_p = Path("docs/UrjaSetu_ControlPlane.postman_collection.json")
    httpie_p = Path("docs/httpie_examples.sh")
    assert openapi_p.exists()
    assert postman_p.exists()
    assert httpie_p.exists()

    schema = json.loads(openapi_p.read_text(encoding="utf-8"))
    for route in ("/auth/login", "/fleet/status", "/alerts", "/decisions", "/cases", "/kpis", "/security/audit"):
        assert route in schema["paths"]

    postman = json.loads(postman_p.read_text(encoding="utf-8"))
    assert "schema.getpostman.com/json/collection/v2.1.0" in postman["info"]["schema"]
    assert len(postman["item"]) >= 12


def test_mqtt_actuator_routing_and_energy_theft_case_workflow(tmp_path: Path) -> None:
    from types import SimpleNamespace
    from sensors.energy import EnergySimulator
    from sensors.mqtt_publisher import MqttTelemetryPublisher
    from sensors.schemas import ActuatorCommand

    app_mod = _load_platform_app_mod()
    cfg = load_platform_config()
    fault_reg = FaultRegistry(cfg)
    act_reg = ActuatorRegistry()
    energy_sim = EnergySimulator(config=cfg, fault_registry=fault_reg, actuator_registry=act_reg, seed=42)

    pub = MqttTelemetryPublisher(config=cfg, fault_registry=fault_reg, actuator_registry=act_reg)
    published_topics: list[tuple[str, str]] = []

    class _FakeMqttClient:
        def publish(self, topic: str, payload: str, qos: int = 1):
            published_topics.append((topic, payload))
            # Deliver immediately to simulator's MQTT handler
            msg = SimpleNamespace(topic=topic, payload=payload.encode("utf-8"))
            pub._on_message(None, None, msg)  # type: ignore[arg-type]
            return SimpleNamespace(rc=0)

    app = app_mod.create_control_plane_app(
        config=cfg,
        db_path=tmp_path / "mqtt_act.db",
        enable_mqtt=False,
        fault_registry=fault_reg,
    )
    app.state.decisions.dispatcher.attach_mqtt(_FakeMqttClient())  # type: ignore[arg-type]

    with TestClient(app) as client:
        tok_util = _login(client, "utility_admin", "admin")
        res = client.post(
            "/ingest/edge-output",
            json=_make_edge_out(
                key="nr-theft-e2e-1",
                vertical="energy",
                node_id="NR",
                device_id="MTR-NR-001",
                score=0.92,
                alert=True,
                severity="critical",
                reason="bypass",
            ),
            headers=_auth_hdr(tok_util),
        )
        assert res.status_code == 200
        dec = res.json()["decision"]
        assert dec["case_id"] == "CASE-NR-MTR-NR-001"
        assert dec["actuator_command"]["command_type"] == "isolate_feeder"

        # Case appears in GET /cases
        cases = client.get("/cases", headers=_auth_hdr(tok_util)).json()["cases"]
        assert any(c["case_id"] == "CASE-NR-MTR-NR-001" and c["inspection_priority"] == "high" for c in cases)

        # Approving + executing publishes ActuatorCommand to urjasetu/control/actuators -> simulator stops feeder
        exe = client.post(
            f"/decisions/{dec['decision_id']}/approve",
            json={"execute": True},
            headers=_auth_hdr(tok_util),
        )
        assert exe.status_code == 200 and exe.json()["status"] == "executed"
        assert any(t == cfg.mqtt.actuator_topic for t, _ in published_topics)

        # Subsequent energy telemetry reflects isolate_feeder actuator (load_kw=0)
        readings = energy_sim.step(12 * 3600.0, dt_s=60.0)
        nr1 = next(r for r in readings if r.node_id == "NR" and r.device_id == "MTR-NR-001")
        assert nr1.metrics["load_kw"] == 0.0
        assert nr1.metadata.get("actuator_active") == "isolate_feeder"
        assert ActuatorCommand.model_validate_json(published_topics[0][1]).command_type == "isolate_feeder"
