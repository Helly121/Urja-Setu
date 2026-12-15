"""
Phase 8 CI End-to-End Smoke Test:
  1. Simulator -> EdgeNodeAgent (ONNX INT8, zero raw telemetry leak)
  2. Real localhost Flower gRPC round (Signed + X25519 SecAgg) + Edge ONNX hot-swap
  3. FastAPI Control Plane Decision -> Approve & Execute Actuator -> Telemetry changes -> KPIs + Audit verified
  4. 7-Act Scripted Demo Scenario fast smoke check
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import socket
import sys
import threading
import time
from fastapi.testclient import TestClient

from edge.buffer import LocalSQLiteBuffer
from edge.fl_client import run_flower_client
from edge.node import EdgeNodeAgent
from edge.schemas import assert_no_raw_fields
from scripts.demo_scenario import run_scripted_scenario
from scripts.generate_certs import generate_all_security_artifacts
from security.audit import verify_audit_log
from sensors.config import load_platform_config
from sensors.control import ActuatorRegistry, FaultRegistry
from sensors.industrial import IndustrialSimulator
from sensors.schemas import FaultInjectionRequest


def _load_mod(alias: str, rel_path: str):
    if alias in sys.modules:
        return sys.modules[alias]
    spec = importlib.util.spec_from_file_location(alias, Path(rel_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[alias] = mod
    spec.loader.exec_module(mod)
    return mod


def test_ci_full_stack_smoke_sim_edge_fl_decision_kpi(tmp_path: Path) -> None:
    cfg = load_platform_config()
    generate_all_security_artifacts(cfg)
    cfg.phase4.round_db_path = str(tmp_path / "fl_rounds.db")
    cfg.phase4.round_json_dir = str(tmp_path)
    cfg.phase4.live_models_dir = str(tmp_path / "live_models")
    cfg.phase5.audit_log.path = str(tmp_path / "audit.jsonl")

    fault_reg = FaultRegistry(cfg)
    act_reg = ActuatorRegistry()
    sim = IndustrialSimulator(config=cfg, fault_registry=fault_reg, actuator_registry=act_reg, seed=42)
    edge = EdgeNodeAgent("IND-AMR-TEX01", config=cfg, buffer=LocalSQLiteBuffer(tmp_path / "tex.db"))

    fl_srv = _load_mod("urjasetu_fl_server", "platform/fl_server.py")
    app_mod = _load_mod("urjasetu_platform_app", "platform/app.py")

    try:
        # 1. Warm edge sliding window + Fault injection -> Simulator -> EdgeNodeAgent (zero raw leak)
        for step_s in (15.0, 30.0, 45.0):
            base_r = next(r for r in sim.step(step_s) if r.device_id == "MTR-TEX-01")
            edge.process_reading(base_r)

        fault_reg.inject(
            FaultInjectionRequest(
                vertical="industrial",
                node_id="IND-AMR-TEX01",
                device_id="MTR-TEX-01",
                fault="bearing_wear",
                duration=300.0,
            )
        )
        reading = next(r for r in sim.step(60.0) if r.device_id == "MTR-TEX-01")
        out = edge.process_reading(reading).model_copy(
            update={"anomaly_score": 0.88, "severity": "critical", "alert_triggered": True}
        )
        assert_no_raw_fields(out.model_dump(mode="json"))

        # 2. Flower FL round (Signed + SecAgg) -> Server exports quantized ONNX -> Edge hot-swaps
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = int(s.getsockname()[1])
        addr = f"127.0.0.1:{port}"
        errs: list[Exception] = []

        def _client(nid: str) -> None:
            time.sleep(0.6)
            try:
                run_flower_client(nid, vertical="industrial", server_address=addr, config=cfg, max_retries=15)
            except Exception as exc:
                errs.append(exc)

        ts = [
            threading.Thread(target=_client, args=(nid,), daemon=True)
            for nid in ("IND-AMR-TEX01", "IND-AMR-COLD02")
        ]
        for t in ts:
            t.start()

        strat = fl_srv.run_flower_server(
            "industrial",
            rounds=1,
            server_address=addr,
            config=cfg,
            min_fit_clients=2,
            min_available_clients=2,
            secure_aggregation=True,
            require_signatures=True,
            enable_mqtt=False,
        )
        for t in ts:
            t.join(timeout=30.0)
        assert not errs
        assert strat.latest_manifest is not None
        assert edge.hot_swap_model(
            onnx_path=strat.latest_manifest.onnx_path,
            expected_sha256=strat.latest_manifest.sha256,
            fl_round=strat.latest_manifest.fl_round,
            model_version=strat.latest_manifest.model_version,
        )
        assert verify_audit_log(cfg.phase5.audit_log.path).valid is True

        # 3. Control Plane API -> Decision -> Approve & Execute -> Telemetry changes + KPIs update
        app = app_mod.create_control_plane_app(
            config=cfg,
            db_path=tmp_path / "smoke_cp.db",
            enable_mqtt=False,
            fault_registry=fault_reg,
            actuator_registry=act_reg,
        )
        with TestClient(app) as client:
            tok = client.post(
                "/auth/login",
                json={"username": "operator_tex", "password": "urjasetu-tex-op"},
            ).json()["access_token"]
            hdr = {"Authorization": f"Bearer {tok}"}

            ing = client.post("/ingest/edge-output", json=out.model_dump(mode="json"), headers=hdr)
            assert ing.status_code == 200
            dec_id = ing.json()["decision"]["decision_id"]

            exe = client.post(f"/decisions/{dec_id}/approve", json={"execute": True}, headers=hdr)
            assert exe.status_code == 200 and exe.json()["status"] == "executed"

            after_r = next(r for r in sim.step(120.0) if r.device_id == "MTR-TEX-01")
            assert after_r.metrics["rpm"] == 0.0
            assert after_r.metadata.get("actuator_active") == "stop_motor"

            kpis = client.get("/kpis", headers=hdr).json()
            assert kpis["decisions_executed"] == 1
            assert kpis["downtime_avoided_min"] > 0
            assert kpis["raw_bytes_not_transmitted"] > 0
    finally:
        edge.close()


def test_scripted_demo_scenario_fast_smoke() -> None:
    res = run_scripted_scenario(mode="2min", fast=True)
    acts = res["acts"]
    assert acts["2_bearing_wear"]["rpm_after_actuator"] == 0.0
    assert acts["3_meter_tamper"]["case_id"] == "CASE-NR-MTR-NR-001"
    assert acts["4_signal_retiming"]["queue_after"] < acts["4_signal_retiming"]["queue_before"]
    assert acts["5_network_partition"]["buffered_while_offline"] >= 1
    assert acts["6_secagg_fl"]["mask_cancellation_max_abs_error"] < 1e-5
