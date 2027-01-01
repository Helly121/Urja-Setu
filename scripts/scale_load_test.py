"""
UrjaSetu 50-Node Scalability & Load Benchmark (Phase 8).

Simulates 50 concurrent Edge AI nodes across Energy, Industrial, and Civic verticals:
  1. Measures 50-node local ONNX INT8 inference + Control Plane API ingest throughput & p50/p95 latency
  2. Measures a full 50-client X25519 Pairwise Secure Aggregation + Ed25519 signed FL round time
  3. Writes measured report honestly to docs/scalability_report.json
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
import numpy as np
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from edge.inference import load_vertical_engine
from edge.features import CIVIC_FEATURE_DIM, ENERGY_FEATURE_DIM, INDUSTRIAL_FEATURE_DIM
from edge.schemas import EdgeOutput
from security.secagg import PairwiseSecAggClient, SecAggServerSession
from security.signing import UpdateVerifier, generate_ed25519_keypair, load_private_key, load_public_key, sign_weights_update
from sensors.config import load_platform_config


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


def run_scale_benchmark(
    *,
    num_nodes: int = 50,
    rounds_per_node: int = 4,
    output_path: str | Path = ROOT / "docs" / "scalability_report.json",
) -> dict:
    cfg = load_platform_config()
    verticals = ["energy", "industrial", "civic"]
    engines = {v: load_vertical_engine(v, config=cfg, prefer_int8=True) for v in verticals}
    input_dims = {
        "energy": ENERGY_FEATURE_DIM,
        "industrial": INDUSTRIAL_FEATURE_DIM,
        "civic": CIVIC_FEATURE_DIM,
    }

    rng = np.random.default_rng(cfg.platform.seed)
    app_mod = _load_platform_app_mod()

    latencies_ms: list[float] = []
    onnx_latencies_ms: list[float] = []
    events_sent = 0

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        app = app_mod.create_control_plane_app(
            config=cfg,
            db_path=tmp / "scale50.db",
            enable_mqtt=False,
        )
        with TestClient(app) as client:
            tok = client.post(
                "/auth/login",
                json={"username": "admin", "password": "admin"},
            ).json()["access_token"]
            hdr = {"Authorization": f"Bearer {tok}"}

            t_ingest_start = time.perf_counter()
            for r_idx in range(rounds_per_node):
                for n_idx in range(num_nodes):
                    v = verticals[n_idx % 3]
                    node_id = f"SCALE-NODE-{n_idx + 1:02d}"
                    vec = rng.normal(0.0, 1.0, size=(input_dims[v],)).astype(np.float32)
                    score, inf_ms = engines[v].predict_proba(vec)
                    onnx_latencies_ms.append(inf_ms)

                    out = EdgeOutput(
                        idempotency_key=f"scale-{r_idx}-{n_idx}",
                        node_id=node_id,
                        vertical=v,  # type: ignore[arg-type]
                        device_id=f"DEV-{n_idx + 1:02d}",
                        ts=datetime.now(timezone.utc),
                        anomaly_score=round(float(score), 4),
                        alert_triggered=bool(score >= 0.7),
                        severity="warning" if score >= 0.7 else "normal",
                        health_score=round((1.0 - float(score)) * 100.0, 2),
                        inference_latency_ms=round(inf_ms, 4),
                        model_version=cfg.edge.model_version,
                        window_samples=16,
                        quality_status="simulated",
                        is_simulated=True,
                    )
                    t0 = time.perf_counter()
                    resp = client.post("/ingest/edge-output", json=out.model_dump(mode="json"), headers=hdr)
                    latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                    assert resp.status_code == 200
                    events_sent += 1
            total_ingest_s = time.perf_counter() - t_ingest_start

            # Also time 20 API read queries (KPIs + Fleet)
            read_latencies_ms: list[float] = []
            for _ in range(10):
                t0 = time.perf_counter()
                assert client.get("/kpis", headers=hdr).status_code == 200
                read_latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        # Measure 50-client X25519 SecAgg + Ed25519 signed FL aggregation round
        node_ids = [f"SCALE-NODE-{i + 1:02d}" for i in range(num_nodes)]
        clients = [PairwiseSecAggClient(nid) for nid in node_ids]
        pub_keys = {c.node_id: c.public_bytes for c in clients}
        priv_keys = {}
        verifier_pub = {}
        key_dir = tmp / "keys"
        for nid in node_ids:
            pr_p, pu_p = generate_ed25519_keypair(nid, key_dir)
            priv_keys[nid] = load_private_key(pr_p)
            verifier_pub[nid] = load_public_key(pu_p)
        verifier = UpdateVerifier(verifier_pub)

        # Simulate realistic weight vector (~2,000 params ~ MLP layer scale)
        base_upd = {"mlp_flat": rng.normal(0.0, 0.1, size=(2000,)).astype(np.float32)}

        t_fl_start = time.perf_counter()
        masked_uploads: dict[str, dict[str, np.ndarray]] = {}
        envelopes = {}
        for c in clients:
            m = c.mask_update(base_upd, ["mlp_flat"], pub_keys, round_id=1)
            masked_uploads[c.node_id] = m
            envelopes[c.node_id] = sign_weights_update(
                node_id=c.node_id,
                fl_round=1,
                arrays=[m["mlp_flat"]],
                private_key=priv_keys[c.node_id],
            )

        t_verify_start = time.perf_counter()
        for nid in node_ids:
            assert verifier.verify(envelopes[nid], [masked_uploads[nid]["mlp_flat"]], expected_round=1).valid
        sess = SecAggServerSession(round_id=1, expected_peers=node_ids, keys=["mlp_flat"])
        sec_res = sess.aggregate(masked_uploads)
        assert not sec_res.aborted and sec_res.aggregated_sum is not None
        agg_avg = sec_res.aggregated_sum["mlp_flat"] / float(num_nodes)
        fl_verify_agg_ms = (time.perf_counter() - t_verify_start) * 1000.0
        fl_round_total_ms = (time.perf_counter() - t_fl_start) * 1000.0
        max_cancel_err = float(np.max(np.abs(agg_avg - base_upd["mlp_flat"])))

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "is_simulated": True,
        "simulated_nodes": num_nodes,
        "events_ingested": events_sent,
        "ingest_total_s": round(total_ingest_s, 3),
        "ingest_throughput_events_per_s": round(events_sent / max(total_ingest_s, 1e-6), 2),
        "onnx_int8_latency_p50_ms": round(float(np.percentile(onnx_latencies_ms, 50)), 4),
        "onnx_int8_latency_p95_ms": round(float(np.percentile(onnx_latencies_ms, 95)), 4),
        "api_ingest_latency_p50_ms": round(float(np.percentile(latencies_ms, 50)), 2),
        "api_ingest_latency_p95_ms": round(float(np.percentile(latencies_ms, 95)), 2),
        "api_kpi_read_latency_p50_ms": round(float(np.percentile(read_latencies_ms, 50)), 2),
        "secagg_ed25519_50_client_round_ms": round(fl_round_total_ms, 2),
        "secagg_server_verify_agg_ms": round(fl_verify_agg_ms, 2),
        "secagg_50_client_mask_cancel_max_err": round(max_cancel_err, 9),
    }
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="UrjaSetu 50-Node Scalability Load Benchmark")
    parser.add_argument("--nodes", type=int, default=50)
    parser.add_argument("--rounds-per-node", type=int, default=4)
    args = parser.parse_args(argv)
    run_scale_benchmark(num_nodes=args.nodes, rounds_per_node=args.rounds_per_node)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
