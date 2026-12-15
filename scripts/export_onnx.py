"""
ONNX FP32 + INT8 Dynamic Quantization Exporter & Latency Benchmarker for UrjaSetu.
Exports trained ElectricityAnomalyModel MLPs (PyTorch or NumPy weights path) for:
  - energy (30 dims, trained via DP-FedAvg on src/fl_pipeline/dataset.py)
  - industrial (16 dims, trained on simulated Amravati MIDC normal vs fault windows)
  - civic (12 dims, trained on simulated Amravati traffic/utility normal vs fault windows)

Produces:
  edge/models/{vertical}_anomaly_fp32.onnx
  edge/models/{vertical}_anomaly_int8.onnx
  edge/benchmarks.json
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
import warnings
import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper
from onnxruntime.quantization import QuantType, quantize_dynamic

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from edge.features import (
    CIVIC_FEATURE_DIM,
    ENERGY_FEATURE_DIM,
    INDUSTRIAL_FEATURE_DIM,
    extract_civic_features,
    extract_industrial_features,
)
from edge.inference import OnnxInferenceEngine
from sensors.civic import CivicSimulator
from sensors.config import PlatformConfig, load_platform_config
from sensors.control import FaultRegistry
from sensors.industrial import IndustrialSimulator
from sensors.schemas import FaultInjectionRequest
from src.fl_pipeline.client import DiscomClient
from src.fl_pipeline.dataset import CLIENT_PROFILES, create_federated_splits
from src.fl_pipeline.models import ElectricityAnomalyModel
from src.fl_pipeline.server import FederatedServer


def export_mlp_weights_to_onnx(
    weights: dict[str, np.ndarray],
    input_dim: int,
    output_path: Path,
    model_name: str,
) -> Path:
    """
    Build an ONNX (opset 14) inference graph from either PyTorch state_dict weights
    or pure-NumPy MLP weights, ending with Sigmoid probabilities in [0, 1].
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    initializers: list[onnx.TensorProto] = []
    nodes: list[onnx.NodeProto] = []

    is_torch_weights = "net.0.weight" in weights
    if is_torch_weights:
        w1 = weights["net.0.weight"].T.astype(np.float32)
        b1 = weights["net.0.bias"].astype(np.float32)
        ln_gamma = weights["net.1.weight"].astype(np.float32)
        ln_beta = weights["net.1.bias"].astype(np.float32)
        w2 = weights["net.4.weight"].T.astype(np.float32)
        b2 = weights["net.4.bias"].astype(np.float32)
        w3 = weights["net.6.weight"].T.astype(np.float32)
        b3 = weights["net.6.bias"].astype(np.float32)
    else:
        w1 = weights["w1"].astype(np.float32)
        b1 = weights["b1"].astype(np.float32)
        ln_gamma = None
        ln_beta = None
        w2 = weights["w2"].astype(np.float32)
        b2 = weights["b2"].astype(np.float32)
        w3 = weights["w3"].astype(np.float32)
        b3 = weights["b3"].astype(np.float32)

    initializers.extend(
        [
            numpy_helper.from_array(w1, name="w1"),
            numpy_helper.from_array(b1, name="b1"),
            numpy_helper.from_array(w2, name="w2"),
            numpy_helper.from_array(b2, name="b2"),
            numpy_helper.from_array(w3, name="w3"),
            numpy_helper.from_array(b3, name="b3"),
        ]
    )

    nodes.append(helper.make_node("MatMul", inputs=["features", "w1"], outputs=["mm1"]))
    nodes.append(helper.make_node("Add", inputs=["mm1", "b1"], outputs=["z1"]))

    layer1_out = "z1"
    if ln_gamma is not None and ln_beta is not None:
        initializers.extend(
            [
                numpy_helper.from_array(ln_gamma, name="ln_gamma"),
                numpy_helper.from_array(ln_beta, name="ln_beta"),
                numpy_helper.from_array(np.array([1e-5], dtype=np.float32), name="ln_eps"),
            ]
        )
        nodes.append(helper.make_node("ReduceMean", inputs=["z1"], outputs=["ln_mean"], axes=[-1], keepdims=1))
        nodes.append(helper.make_node("Sub", inputs=["z1", "ln_mean"], outputs=["ln_diff"]))
        nodes.append(helper.make_node("Mul", inputs=["ln_diff", "ln_diff"], outputs=["ln_sq"]))
        nodes.append(helper.make_node("ReduceMean", inputs=["ln_sq"], outputs=["ln_var"], axes=[-1], keepdims=1))
        nodes.append(helper.make_node("Add", inputs=["ln_var", "ln_eps"], outputs=["ln_var_eps"]))
        nodes.append(helper.make_node("Sqrt", inputs=["ln_var_eps"], outputs=["ln_std"]))
        nodes.append(helper.make_node("Div", inputs=["ln_diff", "ln_std"], outputs=["ln_norm"]))
        nodes.append(helper.make_node("Mul", inputs=["ln_norm", "ln_gamma"], outputs=["ln_scaled"]))
        nodes.append(helper.make_node("Add", inputs=["ln_scaled", "ln_beta"], outputs=["ln_out"]))
        layer1_out = "ln_out"

    nodes.append(helper.make_node("Relu", inputs=[layer1_out], outputs=["a1"]))
    nodes.append(helper.make_node("MatMul", inputs=["a1", "w2"], outputs=["mm2"]))
    nodes.append(helper.make_node("Add", inputs=["mm2", "b2"], outputs=["z2"]))
    nodes.append(helper.make_node("Relu", inputs=["z2"], outputs=["a2"]))
    nodes.append(helper.make_node("MatMul", inputs=["a2", "w3"], outputs=["mm3"]))
    nodes.append(helper.make_node("Add", inputs=["mm3", "b3"], outputs=["logits"]))
    nodes.append(helper.make_node("Sigmoid", inputs=["logits"], outputs=["anomaly_prob"]))

    graph = helper.make_graph(
        nodes=nodes,
        name=model_name,
        inputs=[helper.make_tensor_value_info("features", TensorProto.FLOAT, ["batch", input_dim])],
        outputs=[helper.make_tensor_value_info("anomaly_prob", TensorProto.FLOAT, ["batch", 1])],
        initializer=initializers,
    )
    model_proto = helper.make_model(
        graph,
        producer_name="urjasetu-edge-exporter",
        opset_imports=[helper.make_opsetid("", 14)],
    )
    model_proto.ir_version = 8
    onnx.checker.check_model(model_proto)
    onnx.save(model_proto, str(output_path))
    return output_path


def _train_energy_model(seed: int) -> ElectricityAnomalyModel:
    splits = create_federated_splits(seed=seed)
    clients = [
        DiscomClient(
            client_id=cid,
            region_name=CLIENT_PROFILES[cid]["name"],
            profile_type=CLIENT_PROFILES[cid]["profile_type"],
            train_data=splits["clients_train"][cid],
            val_data=splits["clients_val"][cid],
            input_dim=ENERGY_FEATURE_DIM,
            lr=0.005,
            seed=seed,
        )
        for cid in CLIENT_PROFILES
    ]
    server = FederatedServer(
        clients=clients,
        global_test_data=splits["global_test"],
        input_dim=ENERGY_FEATURE_DIM,
        seed=seed,
    )
    server.run_training_loop(total_rounds=15, local_epochs=2, mu=0.0, dp_sigma=0.5, l2_clip_norm=1.0)
    return server.global_model


def _train_industrial_model(cfg: PlatformConfig, seed: int) -> ElectricityAnomalyModel:
    x_rows: list[np.ndarray] = []
    y_rows: list[int] = []
    reg = FaultRegistry(cfg)
    sim = IndustrialSimulator(config=cfg, fault_registry=reg, seed=seed)
    windows: dict[str, deque] = {}

    for step_idx in range(180):
        t_s = step_idx * 60.0
        if step_idx == 60:
            for node_id, dev_id in sim.device_ids[:3]:
                reg.inject(FaultInjectionRequest(vertical="industrial", node_id=node_id, device_id=dev_id, fault="bearing_wear", duration=1800), now_s=t_s)
        elif step_idx == 100:
            for node_id, dev_id in sim.device_ids[3:6]:
                reg.inject(FaultInjectionRequest(vertical="industrial", node_id=node_id, device_id=dev_id, fault="overload", duration=1800), now_s=t_s)
        elif step_idx == 140:
            for node_id, dev_id in sim.device_ids[6:]:
                reg.inject(FaultInjectionRequest(vertical="industrial", node_id=node_id, device_id=dev_id, fault="imbalance", duration=1800), now_s=t_s)

        for r in sim.step(t_s, 60.0, fault_clock_s=t_s):
            win = windows.setdefault(r.device_id, deque(maxlen=cfg.edge.industrial_window_size))
            win.append(r)
            if len(win) >= 4:
                feats = extract_industrial_features(win)
                x_rows.append(feats.vector)
                y_rows.append(1 if r.fault_active is not None else 0)

    x_arr = np.vstack(x_rows).astype(np.float32)
    y_arr = np.array(y_rows, dtype=np.int64)
    model = ElectricityAnomalyModel(input_dim=INDUSTRIAL_FEATURE_DIM, lr=0.01, seed=seed)
    for _ in range(25):
        model.train_epoch(x_arr, y_arr, batch_size=32)
    return model


def _train_civic_model(cfg: PlatformConfig, seed: int) -> ElectricityAnomalyModel:
    x_rows: list[np.ndarray] = []
    y_rows: list[int] = []
    reg = FaultRegistry(cfg)
    sim = CivicSimulator(config=cfg, fault_registry=reg, seed=seed)
    windows: dict[str, deque] = {}

    for step_idx in range(180):
        t_s = (8 * 3600.0) + step_idx * 60.0
        if step_idx == 50:
            reg.inject(FaultInjectionRequest(vertical="civic", node_id=sim.node_id, device_id="JNC-RAJKAMAL", fault="accident", duration=1800), now_s=t_s)
            reg.inject(FaultInjectionRequest(vertical="civic", node_id=sim.node_id, device_id="WTR-WADALI-01", fault="water_leak", duration=1800), now_s=t_s)
        elif step_idx == 100:
            reg.inject(FaultInjectionRequest(vertical="civic", node_id=sim.node_id, device_id="JNC-IRWIN", fault="road_block", duration=1800), now_s=t_s)
            reg.inject(FaultInjectionRequest(vertical="civic", node_id=sim.node_id, device_id="STR-AMR-EAST01", fault="streetlight_fault", duration=1800), now_s=t_s)

        for r in sim.step(t_s, 60.0, fault_clock_s=t_s):
            win = windows.setdefault(r.device_id, deque(maxlen=cfg.edge.civic_window_size))
            win.append(r)
            if len(win) >= 4:
                feats = extract_civic_features(win)
                x_rows.append(feats.vector)
                y_rows.append(1 if r.fault_active is not None else 0)

    x_arr = np.vstack(x_rows).astype(np.float32)
    y_arr = np.array(y_rows, dtype=np.int64)
    model = ElectricityAnomalyModel(input_dim=CIVIC_FEATURE_DIM, lr=0.01, seed=seed)
    for _ in range(25):
        model.train_epoch(x_arr, y_arr, batch_size=32)
    return model


def _benchmark_onnx_model(
    model_path: Path,
    input_dim: int,
    warmup_runs: int,
    timed_runs: int,
    threads: int,
    seed: int,
) -> dict[str, float]:
    engine = OnnxInferenceEngine(model_path, intra_op_threads=threads)
    rng = np.random.default_rng(seed)
    sample = rng.normal(0.5, 0.2, size=(1, input_dim)).astype(np.float32)

    for _ in range(warmup_runs):
        engine.predict_proba(sample)

    latencies_ms: list[float] = []
    for _ in range(timed_runs):
        t0 = time.perf_counter()
        engine.predict_proba(sample)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    arr = np.asarray(latencies_ms, dtype=np.float64)
    return {
        "size_kb": round(model_path.stat().st_size / 1024.0, 2),
        "p50_ms": round(float(np.percentile(arr, 50)), 4),
        "p95_ms": round(float(np.percentile(arr, 95)), 4),
        "mean_ms": round(float(np.mean(arr)), 4),
    }


def export_all_models(config: PlatformConfig | None = None) -> dict[str, object]:
    """Train, export FP32 + INT8 ONNX models, benchmark them, and write edge/benchmarks.json."""
    cfg = config or load_platform_config()
    seed = cfg.platform.seed
    models_dir = ROOT / cfg.edge.models_dir
    models_dir.mkdir(parents=True, exist_ok=True)
    bench_cfg = cfg.edge.benchmark
    threads = cfg.edge.resource_budget.soft_cpu_threads

    specs: list[tuple[str, int, ElectricityAnomalyModel]] = [
        ("energy", ENERGY_FEATURE_DIM, _train_energy_model(seed)),
        ("industrial", INDUSTRIAL_FEATURE_DIM, _train_industrial_model(cfg, seed)),
        ("civic", CIVIC_FEATURE_DIM, _train_civic_model(cfg, seed)),
    ]

    results: dict[str, object] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "is_simulated": True,
        "resource_profile": cfg.edge.resource_budget.model_dump(),
        "latency_budget_ms_p95": bench_cfg.latency_budget_ms_p95,
        "timed_runs_per_model": bench_cfg.timed_runs,
        "models": {},
    }

    for vertical, input_dim, model in specs:
        fp32_path = models_dir / f"{vertical}_anomaly_fp32.onnx"
        int8_path = models_dir / f"{vertical}_anomaly_int8.onnx"

        export_mlp_weights_to_onnx(
            weights=model.get_weights(),
            input_dim=input_dim,
            output_path=fp32_path,
            model_name=f"urjasetu_{vertical}_mlp",
        )

        # Verify FP32 ONNX output matches source model
        rng = np.random.default_rng(seed + input_dim)
        probe = rng.uniform(0.0, 1.0, size=(8, input_dim)).astype(np.float32)
        src_probs = model.predict_proba(probe)
        fp32_engine = OnnxInferenceEngine(fp32_path, intra_op_threads=threads)
        ort_probs, _ = fp32_engine.predict_batch(probe)
        max_diff = float(np.max(np.abs(src_probs - ort_probs)))

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            quantize_dynamic(
                model_input=str(fp32_path),
                model_output=str(int8_path),
                weight_type=QuantType.QUInt8,
            )

        fp32_stats = _benchmark_onnx_model(
            fp32_path, input_dim, bench_cfg.warmup_runs, bench_cfg.timed_runs, threads, seed
        )
        int8_stats = _benchmark_onnx_model(
            int8_path, input_dim, bench_cfg.warmup_runs, bench_cfg.timed_runs, threads, seed
        )
        size_delta_pct = round(
            ((fp32_stats["size_kb"] - int8_stats["size_kb"]) / max(fp32_stats["size_kb"], 1e-6)) * 100.0,
            2,
        )

        results["models"][vertical] = {  # type: ignore[index]
            "input_dim": input_dim,
            "fp32_path": str(fp32_path.relative_to(ROOT)).replace("\\", "/"),
            "int8_path": str(int8_path.relative_to(ROOT)).replace("\\", "/"),
            "fp32_max_abs_diff_vs_source": round(max_diff, 6),
            "fp32": fp32_stats,
            "int8": int8_stats,
            "size_reduction_pct": size_delta_pct,
            "passes_latency_budget": int8_stats["p95_ms"] < bench_cfg.latency_budget_ms_p95,
        }

    bench_path = ROOT / cfg.edge.benchmarks_path
    bench_path.parent.mkdir(parents=True, exist_ok=True)
    bench_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    return results


if __name__ == "__main__":
    summary = export_all_models()
    print(json.dumps(summary, indent=2))
