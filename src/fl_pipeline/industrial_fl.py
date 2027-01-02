"""Industrial FL tasks and explicitly simulation-only legacy benchmark data."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal, Sequence
import numpy as np

from edge.features import (
    INDUSTRIAL_FEATURE_DIM,
    extract_industrial_features,
    extract_simulated_industrial_features,
)
from edge.industrial_contract import INDUSTRIAL_RAW_METADATA_KEY
from scripts.export_onnx import export_mlp_weights_to_onnx
from sensors.config import PlatformConfig, load_platform_config
from sensors.schemas import SensorReading

from .client import DiscomClient, compute_binary_metrics, compute_regression_metrics
from .models import ElectricityAnomalyModel
from .server import FederatedServer


def _mean_std(vals: list[float]) -> dict[str, float]:
    arr = np.asarray(vals, dtype=np.float64)
    return {
        "mean": round(float(np.mean(arr)), 4),
        "std": round(float(np.std(arr)), 4),
    }


def _tune_binary_threshold(
    val_y: np.ndarray,
    val_probs: np.ndarray,
) -> float:
    best_thr = 0.5
    best_f1 = -1.0
    for q in np.linspace(0.05, 0.95, 19):
        thr = float(np.quantile(val_probs, 1.0 - q))
        m = compute_binary_metrics(val_y, val_probs, threshold=thr)
        if m["f1_score"] > best_f1:
            best_f1 = m["f1_score"]
            best_thr = thr
    return best_thr


class IndustrialTrainingDataUnavailable(RuntimeError):
    """Raised when hardware-compatible Industrial waveform data is unavailable."""


def build_industrial_training_features(
    readings: Sequence[SensorReading],
) -> np.ndarray:
    """Build a training vector only from decoded, non-simulated raw-v2 readings."""
    if not readings:
        raise ValueError("Industrial training windows cannot be empty")
    first = readings[0]
    first_metadata = first.metadata.get(INDUSTRIAL_RAW_METADATA_KEY)
    if not isinstance(first_metadata, dict):
        raise IndustrialTrainingDataUnavailable(
            "Industrial hardware training requires decoded raw-v2 waveform blocks"
        )
    first_session = first_metadata.get("session_epoch", first_metadata.get("boot_id"))
    for reading in readings:
        raw_metadata = reading.metadata.get(INDUSTRIAL_RAW_METADATA_KEY)
        if (
            reading.vertical != "industrial"
            or reading.is_simulated
            or not isinstance(raw_metadata, dict)
        ):
            raise IndustrialTrainingDataUnavailable(
                "Industrial hardware training requires decoded raw-v2 waveform blocks"
            )
        if (
            reading.node_id != first.node_id
            or reading.device_id != first.device_id
            or raw_metadata.get("session_epoch", raw_metadata.get("boot_id"))
            != first_session
        ):
            raise ValueError(
                "Industrial training windows must contain one device and boot session"
            )
    return extract_industrial_features(deque(readings)).vector.copy()


def create_industrial_splits(
    seed: int = 42,
    target: Literal["fault", "rul"] = "fault",
    config: PlatformConfig | None = None,
) -> dict[str, Any]:
    """Refuse to train hardware models from scalar-only synthetic observations."""
    del seed, target, config
    raise IndustrialTrainingDataUnavailable(
        "No measured Industrial waveform-and-label dataset is configured. "
        "The scalar simulator is available only through "
        "create_simulated_industrial_splits(); hardware training requires "
        "labeled raw-v2 waveform windows processed by "
        "build_industrial_training_features()."
    )


def create_simulated_industrial_splits(
    seed: int = 42,
    target: Literal["fault", "rul"] = "fault",
    config: PlatformConfig | None = None,
) -> dict[str, Any]:
    """
    Generate legacy scalar-only data for simulation demonstrations, not hardware training.
    """
    cfg = config or load_platform_config()
    p3 = cfg.phase3.industrial
    icfg = cfg.verticals.industrial
    rng = np.random.default_rng(seed)

    clients_train: dict[str, dict[str, np.ndarray]] = {}
    clients_val: dict[str, dict[str, np.ndarray]] = {}
    test_x_parts: list[np.ndarray] = []
    test_y_parts: list[np.ndarray] = []
    summaries: dict[str, dict[str, Any]] = {}

    base_ts = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    fault_choices = ["bearing_wear", "overload", "imbalance"]

    for fac_idx, (fac_id, fprof) in enumerate(p3.factories.items()):
        prof = icfg.machine_profiles[fprof.machine_type]
        n_samples = p3.samples_per_factory
        x_list: list[np.ndarray] = []
        y_list: list[float] = []

        # Generate independent machine degradation windows to prevent window-overlap leakage
        for sample_idx in range(n_samples):
            is_fault = bool(rng.random() < fprof.failure_rate)
            fault_mode = str(rng.choice(fault_choices)) if is_fault else None

            if is_fault:
                true_rul = float(rng.uniform(4.0, p3.max_rul_hours * 0.35))
            else:
                true_rul = float(rng.uniform(p3.max_rul_hours * 0.40, p3.max_rul_hours))

            wear = float(np.clip(1.0 - (true_rul / p3.max_rul_hours), 0.0, 1.0))
            win: deque[SensorReading] = deque(maxlen=cfg.edge.industrial_window_size)

            for step in range(8):
                phys = icfg.physics
                vib = (prof.vibration_rms * fprof.load_scale) + wear * phys.wear_vib_gain
                kurt = prof.vibration_kurtosis + wear * phys.wear_kurtosis_gain
                curr = (prof.motor_current * fprof.load_scale) * (1.0 + 0.08 * wear)
                temp = prof.temperature + wear * phys.wear_temp_gain
                rpm = prof.rpm * (1.0 - 0.015 * wear)
                pf = prof.power_factor - 0.02 * wear

                if fault_mode == "bearing_wear":
                    vib *= phys.bearing_wear_vib_mult
                    kurt += phys.bearing_wear_kurtosis_add
                    temp += phys.bearing_wear_temp_add
                elif fault_mode == "overload":
                    curr *= phys.overload_current_mult
                    temp += phys.overload_temp_add
                    rpm *= phys.overload_rpm_mult
                    pf -= phys.overload_pf_drop
                elif fault_mode == "imbalance":
                    vib *= phys.imbalance_vib_mult * (1.0 + 0.35 * np.sin(step * 0.9))
                    kurt += phys.imbalance_kurtosis_add

                ns = fprof.noise_scale
                vib = max(0.05, vib + float(rng.normal(0.0, ns * prof.vibration_rms)))
                kurt = max(1.0, kurt + float(rng.normal(0.0, ns * prof.vibration_kurtosis)))
                curr = max(0.1, curr + float(rng.normal(0.0, ns * prof.motor_current)))
                temp = max(icfg.ambient_temp_c, temp + float(rng.normal(0.0, ns * 12.0)))
                rpm = max(10.0, rpm + float(rng.normal(0.0, ns * 0.25 * prof.rpm)))
                pf = float(np.clip(pf + float(rng.normal(0.0, 0.01)), 0.1, 1.0))

                win.append(
                    SensorReading(
                        node_id=fac_id,
                        vertical="industrial",
                        device_id=f"{fac_id}-M{sample_idx % 3}",
                        ts=base_ts + timedelta(minutes=step),
                        metrics={
                            "vibration_rms": vib,
                            "vibration_kurtosis": kurt,
                            "motor_current": curr,
                            "temperature": temp,
                            "rpm": rpm,
                            "power_factor": pf,
                        },
                        quality_flag="fault_injected" if is_fault else "simulated",
                        is_simulated=True,
                        fault_active=fault_mode,
                    )
                )

            feats = extract_simulated_industrial_features(win)
            x_list.append(feats.vector)
            if target == "fault":
                y_list.append(1.0 if is_fault else 0.0)
            else:
                y_list.append(true_rul / p3.max_rul_hours)

        x_arr = np.vstack(x_list).astype(np.float32)
        y_dtype = np.int64 if target == "fault" else np.float32
        y_arr = np.asarray(y_list, dtype=y_dtype)

        indices = np.arange(n_samples)
        rng.shuffle(indices)
        n_test = int(n_samples * p3.global_test_ratio)
        test_idx = indices[:n_test]
        train_val_idx = indices[n_test:]
        n_val = int(len(train_val_idx) * p3.client_val_ratio)
        val_idx = train_val_idx[:n_val]
        train_idx = train_val_idx[n_val:]

        clients_train[fac_id] = {"X": x_arr[train_idx], "y": y_arr[train_idx]}
        clients_val[fac_id] = {"X": x_arr[val_idx], "y": y_arr[val_idx]}
        test_x_parts.append(x_arr[test_idx])
        test_y_parts.append(y_arr[test_idx])

        summaries[fac_id] = {
            "client_id": fac_id,
            "region_name": fprof.name,
            "profile_type": fprof.machine_type,
            "load_scale": fprof.load_scale,
            "noise_scale": fprof.noise_scale,
            "failure_rate": fprof.failure_rate,
            "train_samples": int(len(train_idx)),
            "val_samples": int(len(val_idx)),
            "test_samples_contributed": int(len(test_idx)),
            "feature_dim": INDUSTRIAL_FEATURE_DIM,
        }

    return {
        "clients_train": clients_train,
        "clients_val": clients_val,
        "global_test": {
            "X": np.concatenate(test_x_parts, axis=0),
            "y": np.concatenate(test_y_parts, axis=0),
        },
        "client_summaries": summaries,
        "max_rul_hours": p3.max_rul_hours,
        "is_simulated": True,
        "feature_compatibility": "simulation_only_scalar_vibration",
    }


def _run_industrial_task_a_single_seed(seed: int, cfg: PlatformConfig) -> dict[str, Any]:
    p3_all = cfg.phase3
    dp = cfg.differential_privacy
    splits = create_industrial_splits(seed=seed, target="fault", config=cfg)
    c_train = splits["clients_train"]
    c_val = splits["clients_val"]
    g_test = splits["global_test"]
    summaries = splits["client_summaries"]

    # Pooled validation for threshold tuning (zero test leakage)
    val_x = np.concatenate([d["X"] for d in c_val.values()], axis=0)
    val_y = np.concatenate([d["y"] for d in c_val.values()], axis=0)

    # 1. Centralized
    pooled_x = np.concatenate([d["X"] for d in c_train.values()], axis=0)
    pooled_y = np.concatenate([d["y"] for d in c_train.values()], axis=0)
    c_model = ElectricityAnomalyModel(input_dim=INDUSTRIAL_FEATURE_DIM, lr=p3_all.lr, seed=seed, task="binary")
    for _ in range(p3_all.fl_rounds):
        c_model.train_epoch(pooled_x, pooled_y, batch_size=p3_all.batch_size)
    c_thr = _tune_binary_threshold(val_y, c_model.predict_proba(val_x))
    c_metrics = compute_binary_metrics(g_test["y"], c_model.predict_proba(g_test["X"]), threshold=c_thr)

    # 2. Local-only
    local_aucs, local_f1s = [], []
    for cid, data in c_train.items():
        lm = ElectricityAnomalyModel(input_dim=INDUSTRIAL_FEATURE_DIM, lr=p3_all.lr, seed=seed, task="binary")
        for _ in range(p3_all.fl_rounds):
            lm.train_epoch(data["X"], data["y"], batch_size=p3_all.batch_size)
        l_thr = _tune_binary_threshold(c_val[cid]["y"], lm.predict_proba(c_val[cid]["X"]))
        m = compute_binary_metrics(g_test["y"], lm.predict_proba(g_test["X"]), threshold=l_thr)
        local_aucs.append(m["roc_auc"])
        local_f1s.append(m["f1_score"])

    # 3 & 4. DP-FedAvg and DP-FedProx
    def _run_fl(mu: float) -> dict[str, float]:
        clients = [
            DiscomClient(
                client_id=cid,
                region_name=summaries[cid]["region_name"],
                profile_type=summaries[cid]["profile_type"],
                train_data=c_train[cid],
                val_data=c_val[cid],
                input_dim=INDUSTRIAL_FEATURE_DIM,
                lr=p3_all.lr,
                seed=seed,
                task="binary",
            )
            for cid in c_train
        ]
        server = FederatedServer(
            clients=clients,
            global_test_data=g_test,
            input_dim=INDUSTRIAL_FEATURE_DIM,
            seed=seed,
            task="binary",
        )
        server.run_training_loop(
            total_rounds=p3_all.fl_rounds,
            local_epochs=p3_all.local_epochs,
            mu=mu,
            dp_sigma=p3_all.regression_dp_sigma,
            l2_clip_norm=p3_all.regression_clip_norm_C,
        )
        raw_probs = server.global_model.predict_proba(g_test["X"])
        raw_m = compute_binary_metrics(g_test["y"], raw_probs, threshold=0.5)
        tuned_thr = _tune_binary_threshold(val_y, server.global_model.predict_proba(val_x))
        tuned_m = compute_binary_metrics(g_test["y"], raw_probs, threshold=tuned_thr)
        return {
            "roc_auc": tuned_m["roc_auc"],
            "f1_score": tuned_m["f1_score"],
            "raw_f1_before_tuning": raw_m["f1_score"],
            "precision": tuned_m["precision"],
            "recall": tuned_m["recall"],
        }

    return {
        "centralized": {"roc_auc": c_metrics["roc_auc"], "f1_score": c_metrics["f1_score"]},
        "local_only": {"roc_auc": float(np.mean(local_aucs)), "f1_score": float(np.mean(local_f1s))},
        "dp_fedavg": _run_fl(mu=0.0),
        "dp_fedprox": _run_fl(mu=dp.fedprox_mu),
    }


def _run_industrial_task_b_single_seed(
    seed: int,
    cfg: PlatformConfig,
    export_rul_onnx_path: Path | None = None,
) -> dict[str, Any]:
    p3_all = cfg.phase3
    p3_ind = p3_all.industrial
    dp = cfg.differential_privacy
    splits = create_industrial_splits(seed=seed, target="rul", config=cfg)
    c_train = splits["clients_train"]
    c_val = splits["clients_val"]
    g_test = splits["global_test"]
    summaries = splits["client_summaries"]
    scale = p3_ind.max_rul_hours

    def _eval_rul(y_true_norm: np.ndarray, y_pred_norm: np.ndarray) -> dict[str, float]:
        return compute_regression_metrics(
            y_true_norm * scale,
            np.clip(y_pred_norm, 0.0, 1.5) * scale,
            late_alpha=p3_ind.late_warning_alpha,
            early_beta=p3_ind.early_warning_beta,
        )

    # 1. Centralized
    pooled_x = np.concatenate([d["X"] for d in c_train.values()], axis=0)
    pooled_y = np.concatenate([d["y"] for d in c_train.values()], axis=0)
    c_model = ElectricityAnomalyModel(input_dim=INDUSTRIAL_FEATURE_DIM, lr=p3_all.lr, seed=seed, task="regression")
    for _ in range(p3_all.fl_rounds):
        c_model.train_epoch(pooled_x, pooled_y, batch_size=p3_all.batch_size)
    c_m = _eval_rul(g_test["y"], c_model.predict_values(g_test["X"]))

    # 2. Local-only
    local_maes, local_penalties = [], []
    for data in c_train.values():
        lm = ElectricityAnomalyModel(input_dim=INDUSTRIAL_FEATURE_DIM, lr=p3_all.lr, seed=seed, task="regression")
        for _ in range(p3_all.fl_rounds):
            lm.train_epoch(data["X"], data["y"], batch_size=p3_all.batch_size)
        m = _eval_rul(g_test["y"], lm.predict_values(g_test["X"]))
        local_maes.append(m["mae"])
        local_penalties.append(m["asymmetric_late_penalty"])

    # 3 & 4. DP-FedAvg & DP-FedProx
    def _run_fl(mu: float, export_onnx: bool = False) -> dict[str, float]:
        clients = [
            DiscomClient(
                client_id=cid,
                region_name=summaries[cid]["region_name"],
                profile_type=summaries[cid]["profile_type"],
                train_data=c_train[cid],
                val_data=c_val[cid],
                input_dim=INDUSTRIAL_FEATURE_DIM,
                lr=p3_all.lr,
                seed=seed,
                task="regression",
            )
            for cid in c_train
        ]
        server = FederatedServer(
            clients=clients,
            global_test_data=g_test,
            input_dim=INDUSTRIAL_FEATURE_DIM,
            seed=seed,
            task="regression",
        )
        server.run_training_loop(
            total_rounds=p3_all.fl_rounds,
            local_epochs=p3_all.local_epochs,
            mu=mu,
            dp_sigma=p3_all.regression_dp_sigma,
            l2_clip_norm=p3_all.regression_clip_norm_C,
        )
        if export_onnx and export_rul_onnx_path is not None:
            export_mlp_weights_to_onnx(
                weights=server.global_model.get_weights(),
                input_dim=INDUSTRIAL_FEATURE_DIM,
                output_path=export_rul_onnx_path,
                model_name="urjasetu_industrial_rul",
            )
        return _eval_rul(g_test["y"], server.global_model.predict_values(g_test["X"]))

    return {
        "centralized": c_m,
        "local_only": {
            "mae": float(np.mean(local_maes)),
            "asymmetric_late_penalty": float(np.mean(local_penalties)),
        },
        "dp_fedavg": _run_fl(mu=0.0, export_onnx=export_rul_onnx_path is not None),
        "dp_fedprox": _run_fl(mu=dp.fedprox_mu),
    }


def run_industrial_benchmarks(config: PlatformConfig | None = None) -> dict[str, Any]:
    """Run 5-seed Industrial Task A (fault classification) and Task B (RUL regression)."""
    cfg = config or load_platform_config()
    seeds = cfg.phase3.seeds
    rul_onnx_path = Path(cfg.edge.models_dir) / "industrial_rul_v2_fp32.onnx"

    task_a_runs = [_run_industrial_task_a_single_seed(s, cfg) for s in seeds]
    task_b_runs = [
        _run_industrial_task_b_single_seed(s, cfg, export_rul_onnx_path=(rul_onnx_path if i == 0 else None))
        for i, s in enumerate(seeds)
    ]

    def _agg_a(paradigm: str) -> dict[str, Any]:
        out = {
            "roc_auc": _mean_std([r[paradigm]["roc_auc"] for r in task_a_runs]),
            "f1_score": _mean_std([r[paradigm]["f1_score"] for r in task_a_runs]),
        }
        if "raw_f1_before_tuning" in task_a_runs[0][paradigm]:
            out["raw_f1_before_tuning"] = _mean_std([r[paradigm]["raw_f1_before_tuning"] for r in task_a_runs])
        return out

    def _agg_b(paradigm: str) -> dict[str, Any]:
        return {
            "mae_hours": _mean_std([r[paradigm]["mae"] for r in task_b_runs]),
            "asymmetric_late_penalty": _mean_std([r[paradigm]["asymmetric_late_penalty"] for r in task_b_runs]),
        }

    return {
        "is_simulated": True,
        "seeds": seeds,
        "factory_count": len(cfg.phase3.industrial.factories),
        "factories": {
            fid: prof.model_dump() for fid, prof in cfg.phase3.industrial.factories.items()
        },
        "task_a_fault_classification": {
            "centralized": _agg_a("centralized"),
            "local_only": _agg_a("local_only"),
            "dp_fedavg": _agg_a("dp_fedavg"),
            "dp_fedprox": _agg_a("dp_fedprox"),
        },
        "task_b_rul_regression": {
            "onnx_exported": rul_onnx_path.exists(),
            "onnx_path": str(rul_onnx_path).replace("\\", "/"),
            "centralized": _agg_b("centralized"),
            "local_only": _agg_b("local_only"),
            "dp_fedavg": _agg_b("dp_fedavg"),
            "dp_fedprox": _agg_b("dp_fedprox"),
        },
    }
