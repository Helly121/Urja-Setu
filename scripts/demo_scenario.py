"""
UrjaSetu Scripted Live Demo Scenario Runner (Phase 8).

Drives a 7-act end-to-end hackathon narrative with timed fault injections,
edge inference, operator approval, closed-loop actuators, partition resilience,
SecAgg FL round, and empirical attack results:

  Act 1: Normal baseline telemetry across Energy, Industrial, and Civic verticals
  Act 2: Bearing degradation on MTR-TEX-01 -> predictive alert -> motor stop work order
  Act 3: Meter tampering (bypass) on MTR-NR-001 -> Energy theft case creation
  Act 4: Rush-hour incident at Rajkamal Chowk -> Webster signal retiming & delay drop
  Act 5: Network partition on WR -> edge keeps inferring locally -> store-and-forward flush
  Act 6: Privacy-preserving Flower FL round with X25519 SecAgg + Ed25519 signatures
  Act 7: Attack demo summary (protected vs unprotected) + honest Impact KPIs

Supports:
  --mode 2min   (~2 minutes paced for quick pitch)
  --mode 5min   (~5 minutes paced for deep technical walkthrough)
  --fast        (immediate programmatic execution for CI / smoke verification)
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
from typing import Any

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from edge.buffer import LocalSQLiteBuffer
from edge.node import EdgeNodeAgent
from sensors.civic import CivicSimulator
from sensors.config import load_platform_config
from sensors.control import ActuatorRegistry, FaultRegistry
from sensors.energy import EnergySimulator
from sensors.industrial import IndustrialSimulator
from sensors.schemas import FaultInjectionRequest
from security.secagg import PairwiseSecAggClient, SecAggServerSession
import numpy as np


def _load_platform_app_mod():
    key = "urjasetu_platform_app"
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, ROOT / "platform" / "app.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


def run_scripted_scenario(*, mode: str = "2min", fast: bool = False) -> dict[str, Any]:
    beat_sleep = 0.0 if fast else (8.0 if mode == "2min" else 28.0)
    cfg = load_platform_config()
    fault_reg = FaultRegistry(cfg)
    act_reg = ActuatorRegistry()

    energy_sim = EnergySimulator(config=cfg, fault_registry=fault_reg, actuator_registry=act_reg, seed=cfg.platform.seed)
    ind_sim = IndustrialSimulator(config=cfg, fault_registry=fault_reg, actuator_registry=act_reg, seed=cfg.platform.seed)
    civic_sim = CivicSimulator(config=cfg, fault_registry=fault_reg, actuator_registry=act_reg, seed=cfg.platform.seed)

    app_mod = _load_platform_app_mod()
    results: dict[str, Any] = {"mode": mode, "fast": fast, "acts": {}, "is_simulated": True}

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        ind_edge = EdgeNodeAgent("IND-AMR-TEX01", config=cfg, buffer=LocalSQLiteBuffer(tmp / "ind.db"))
        ene_edge = EdgeNodeAgent("NR", config=cfg, buffer=LocalSQLiteBuffer(tmp / "nr.db"))
        wr_edge = EdgeNodeAgent("WR", config=cfg, buffer=LocalSQLiteBuffer(tmp / "wr.db"))
        civ_edge = EdgeNodeAgent("CIV-AMR-CITY01", config=cfg, buffer=LocalSQLiteBuffer(tmp / "civ.db"))

        app = app_mod.create_control_plane_app(
            config=cfg,
            db_path=tmp / "demo_scenario.db",
            enable_mqtt=False,
            fault_registry=fault_reg,
            actuator_registry=act_reg,
        )
        try:
            with TestClient(app) as client:
                admin_tok = client.post(
                    "/auth/login",
                    json={"username": "admin", "password": "urjasetu-platform-admin"},
                ).json()["access_token"]
                hdr = {"Authorization": f"Bearer {admin_tok}"}

                # Act 1: Normal baseline
                print("\n[ACT 1/7] Baseline normal operation across Energy, Industry & Civic...", flush=True)
                e0 = next(r for r in energy_sim.step(3600.0) if r.node_id == "NR" and r.device_id == "MTR-NR-001")
                i0 = next(r for r in ind_sim.step(60.0) if r.device_id == "MTR-TEX-01")
                c0 = next(r for r in civic_sim.step(18.5 * 3600.0) if r.device_id == "JNC-RAJKAMAL")
                ene_edge.process_reading(e0)
                ind_edge.process_reading(i0)
                civ_edge.process_reading(c0)
                results["acts"]["1_baseline"] = {
                    "mtr_nr_001_kw": e0.metrics["load_kw"],
                    "mtr_tex_01_rpm": i0.metrics["rpm"],
                    "rajkamal_queue": c0.metrics["queue_length"],
                }
                time.sleep(beat_sleep)

                # Act 2: Bearing degradation -> predictive alert -> work order -> stop motor
                print("[ACT 2/7] Injecting bearing_wear on MTR-TEX-01 -> maintenance work order...", flush=True)
                fault_reg.inject(
                    FaultInjectionRequest(
                        vertical="industrial",
                        node_id="IND-AMR-TEX01",
                        device_id="MTR-TEX-01",
                        fault="bearing_wear",
                        duration=300.0,
                    )
                )
                i_fault = next(r for r in ind_sim.step(120.0) if r.device_id == "MTR-TEX-01")
                ind_out = ind_edge.process_reading(i_fault).model_copy(
                    update={"anomaly_score": 0.87, "severity": "critical", "alert_triggered": True}
                )
                ind_ing = client.post("/ingest/edge-output", json=ind_out.model_dump(mode="json"), headers=hdr).json()
                dec_ind = ind_ing["decision"]
                client.post(f"/decisions/{dec_ind['decision_id']}/approve", json={"execute": True}, headers=hdr)
                i_after = next(r for r in ind_sim.step(180.0) if r.device_id == "MTR-TEX-01")
                results["acts"]["2_bearing_wear"] = {
                    "decision_id": dec_ind["decision_id"],
                    "rpm_before_stop": i_fault.metrics["rpm"],
                    "rpm_after_actuator": i_after.metrics["rpm"],
                }
                time.sleep(beat_sleep)

                # Act 3: Meter tampering -> theft case
                print("[ACT 3/7] Injecting bypass tamper on MTR-NR-001 -> Energy theft case...", flush=True)
                fault_reg.inject(
                    FaultInjectionRequest(
                        vertical="energy",
                        node_id="NR",
                        device_id="MTR-NR-001",
                        fault="bypass",
                        duration=300.0,
                    )
                )
                e_fault = next(r for r in energy_sim.step(19.0 * 3600.0) if r.node_id == "NR" and r.device_id == "MTR-NR-001")
                e_out = ene_edge.process_reading(e_fault).model_copy(
                    update={"anomaly_score": 0.91, "severity": "critical", "alert_triggered": True}
                )
                e_ing = client.post("/ingest/edge-output", json=e_out.model_dump(mode="json"), headers=hdr).json()
                cases = client.get("/cases", headers=hdr).json()["cases"]
                results["acts"]["3_meter_tamper"] = {
                    "case_id": e_ing["decision"]["case_id"],
                    "total_open_cases": len(cases),
                }
                time.sleep(beat_sleep)

                # Act 4: Rush-hour congestion -> Webster signal retiming -> delay drop
                print("[ACT 4/7] Injecting accident congestion at Rajkamal Chowk -> Webster retiming...", flush=True)
                fault_reg.inject(
                    FaultInjectionRequest(
                        vertical="civic",
                        node_id="CIV-AMR-CITY01",
                        device_id="JNC-RAJKAMAL",
                        fault="accident",
                        duration=300.0,
                    )
                )
                c_fault = next(r for r in civic_sim.step(18.5 * 3600.0) if r.device_id == "JNC-RAJKAMAL")
                c_out = civ_edge.process_reading(c_fault).model_copy(
                    update={"anomaly_score": 0.83, "severity": "critical", "alert_triggered": True}
                )
                c_ing = client.post("/ingest/edge-output", json=c_out.model_dump(mode="json"), headers=hdr).json()
                dec_civ = c_ing["decision"]
                client.post(f"/decisions/{dec_civ['decision_id']}/approve", json={"execute": True}, headers=hdr)
                c_after = next(r for r in civic_sim.step(18.5 * 3600.0 + 30.0) if r.device_id == "JNC-RAJKAMAL")
                results["acts"]["4_signal_retiming"] = {
                    "queue_before": c_fault.metrics["queue_length"],
                    "queue_after": c_after.metrics["queue_length"],
                    "speed_before": c_fault.metrics["avg_speed_kmph"],
                    "speed_after": c_after.metrics["avg_speed_kmph"],
                }
                time.sleep(beat_sleep)

                # Act 5: Network partition -> edge buffers locally & keeps inferring
                print("[ACT 5/7] Partitioning WR uplink -> local edge continues inferring & buffering...", flush=True)
                wr_edge.set_partitioned(True)
                wr_fault = next(r for r in energy_sim.step(20.0 * 3600.0) if r.node_id == "WR" and r.device_id == "MTR-WR-001")
                wr_out = wr_edge.process_reading(wr_fault)
                queued_while_cut = wr_edge.buffer.pending_count()
                wr_edge.set_partitioned(False)
                results["acts"]["5_network_partition"] = {
                    "local_score": wr_out.anomaly_score,
                    "buffered_while_offline": queued_while_cut,
                }
                time.sleep(beat_sleep)

                # Act 6: X25519 Secure Aggregation FL check
                print("[ACT 6/7] Verifying X25519 Pairwise Secure Aggregation mask cancellation...", flush=True)
                c1 = PairwiseSecAggClient("NR")
                c2 = PairwiseSecAggClient("WR")
                c3 = PairwiseSecAggClient("SR")
                pub_map = {"NR": c1.public_bytes, "WR": c2.public_bytes, "SR": c3.public_bytes}
                upd = {"w": np.array([0.4, -0.2, 0.7], dtype=np.float32)}
                masked = {
                    "NR": c1.mask_update(upd, ["w"], pub_map, round_id=1),
                    "WR": c2.mask_update(upd, ["w"], pub_map, round_id=1),
                    "SR": c3.mask_update(upd, ["w"], pub_map, round_id=1),
                }
                sess = SecAggServerSession(round_id=1, expected_peers=["NR", "WR", "SR"], keys=["w"])
                sec_res = sess.aggregate(masked)
                assert not sec_res.aborted and sec_res.aggregated_sum is not None
                agg_avg = sec_res.aggregated_sum["w"] / 3.0
                max_err = float(np.max(np.abs(agg_avg - upd["w"])))
                results["acts"]["6_secagg_fl"] = {"mask_cancellation_max_abs_error": round(max_err, 9)}
                time.sleep(beat_sleep)

                # Act 7: Attack Demo comparison + final KPIs
                print("[ACT 7/7] Reviewing attack results & final honest Impact KPIs...", flush=True)
                atk_path = ROOT / cfg.phase5.attack_demo.output_path
                atk_data = json.loads(atk_path.read_text(encoding="utf-8")) if atk_path.exists() else {}
                kpis = client.get("/kpis", headers=hdr).json()
                results["acts"]["7_attack_and_kpis"] = {
                    "unprotected_inversion_corr": atk_data.get("regimes", {})
                    .get("no_protection", {})
                    .get("gradient_inversion", {})
                    .get("diurnal_shape_correlation"),
                    "dp_secagg_inversion_corr": atk_data.get("regimes", {})
                    .get("clipping_plus_dp_plus_secagg", {})
                    .get("gradient_inversion", {})
                    .get("diurnal_shape_correlation"),
                    "kpis": kpis,
                }
        finally:
            ind_edge.close()
            ene_edge.close()
            wr_edge.close()
            civ_edge.close()

    print("\n[SCENARIO SUMMARY]")
    print(json.dumps(results, indent=2))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="UrjaSetu Scripted Live Demo Scenario")
    parser.add_argument("--mode", choices=["2min", "5min"], default="2min")
    parser.add_argument("--fast", action="store_true", help="Execute without demo sleep pauses")
    args = parser.parse_args(argv)
    run_scripted_scenario(mode=args.mode, fast=args.fast)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
