"""
UrjaSetu Flower (flwr) Server & Custom DP-FedAvg / DP-FedProx Strategy (Phase 4).
Replaces in-process simulation with real gRPC federated transport while reusing
the L2-clipping, Gaussian DP noise, moments-accountant epsilon tracker, and
round_history schema from src/fl_pipeline/server.py.

Note: Kept in platform/ without platform/__init__.py so Python's stdlib
`platform` module is never shadowed.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import sqlite3
import sys
import threading
from typing import Any, Literal
import warnings

import flwr as fl
from flwr.common import FitIns, FitRes, Parameters, Scalar, ndarrays_to_parameters, parameters_to_ndarrays
from flwr.server import ServerConfig, start_server
from flwr.server.client_manager import ClientManager
from flwr.server.client_proxy import ClientProxy
from flwr.server.strategy import FedAvg
import numpy as np
import paho.mqtt.client as mqtt
from onnxruntime.quantization import QuantType, quantize_dynamic

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from edge.features import CIVIC_FEATURE_DIM, ENERGY_FEATURE_DIM, INDUSTRIAL_FEATURE_DIM
from edge.schemas import ModelAvailableManifest
from scripts.export_onnx import export_mlp_weights_to_onnx
from security.audit import AuditLogger
from security.secagg import SecAggServerSession
from security.signing import SignedUpdateEnvelope, UpdateVerifier, compute_weights_sha256
from sensors.config import PlatformConfig, load_platform_config
from sensors.schemas import Vertical
from src.fl_pipeline.civic_fl import create_civic_forecast_splits
from src.fl_pipeline.client import compute_binary_metrics, compute_regression_metrics
from src.fl_pipeline.dataset import create_federated_splits
from src.fl_pipeline.industrial_fl import create_industrial_splits
from src.fl_pipeline.models import ElectricityAnomalyModel

logger = logging.getLogger("urjasetu.fl_server")


def weights_dict_to_ndarrays(weights: dict[str, np.ndarray], keys: list[str]) -> list[np.ndarray]:
    """Serialize ordered weight dict into Flower NDArrays."""
    return [np.asarray(weights[k], dtype=np.float32) for k in keys]


def ndarrays_to_weights_dict(arrays: list[np.ndarray], keys: list[str]) -> dict[str, np.ndarray]:
    """Reconstruct named weight dict from Flower NDArrays."""
    if len(arrays) != len(keys):
        raise ValueError(f"Expected {len(keys)} weight tensors, got {len(arrays)}")
    return {k: np.asarray(arr, dtype=np.float32) for k, arr in zip(keys, arrays)}


@dataclass
class PrivacyBudgetLedger:
    """Per-vertical monotonic moments-accountant epsilon ledger with budget pause alert."""

    vertical: Vertical
    sigma: float
    clip_norm_C: float
    delta: float
    budget_threshold: float = 10.0
    pause_on_exceeded: bool = True
    rounds_completed: int = 0
    cumulative_epsilon: float = 0.0
    budget_alert_triggered: bool = False
    paused: bool = False
    history: list[dict[str, float | int]] = field(default_factory=list)

    def record_round(self, round_num: int, participating_clients: int) -> float:
        """Advance privacy accounting monotonically using moments-accountant composition."""
        self.rounds_completed = max(self.rounds_completed, round_num)
        if self.sigma <= 0.0:
            eps = float("inf")
        else:
            k_eff = max(1, participating_clients)
            raw_eps = float(
                np.sqrt(2.0 * np.log(1.25 / max(self.delta, 1e-12)))
                * (round_num / (self.sigma * np.sqrt(k_eff) + 1e-5))
            )
            step_floor = self.cumulative_epsilon + (1e-4 if round_num > 1 else 0.0)
            eps = float(max(raw_eps, step_floor))
        self.cumulative_epsilon = eps
        if self.budget_threshold > 0.0 and eps >= self.budget_threshold:
            self.budget_alert_triggered = True
            if self.pause_on_exceeded:
                self.paused = True
        self.history.append(
            {
                "round": round_num,
                "participating_clients": participating_clients,
                "cumulative_epsilon": round(eps, 6),
                "budget_threshold": self.budget_threshold,
                "budget_alert": self.budget_alert_triggered,
            }
        )
        return eps


class RoundHistoryStore:
    """SQLite + JSON persistence for FL rounds (matches round_history schema)."""

    def __init__(self, db_path: str | Path, json_dir: str | Path) -> None:
        self.db_path = Path(db_path)
        self.json_dir = Path(json_dir)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.json_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS fl_rounds (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    vertical TEXT NOT NULL,
                    round_num INTEGER NOT NULL,
                    algorithm TEXT NOT NULL,
                    estimated_dp_epsilon REAL,
                    record_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def save_round(self, vertical: Vertical, record: dict[str, Any], clear_existing_round_one: bool = False) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            if clear_existing_round_one and record.get("round") == 1:
                self._conn.execute("DELETE FROM fl_rounds WHERE vertical = ?;", (vertical,))
            self._conn.execute(
                """
                INSERT INTO fl_rounds (vertical, round_num, algorithm, estimated_dp_epsilon, record_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    vertical,
                    int(record["round"]),
                    str(record["algorithm"]),
                    record.get("estimated_dp_epsilon"),
                    json.dumps(record),
                    now_iso,
                ),
            )
            self._conn.commit()
        self._write_json(vertical)

    def get_rounds(self, vertical: Vertical) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT record_json FROM fl_rounds WHERE vertical = ? ORDER BY id ASC;",
                (vertical,),
            ).fetchall()
        return [json.loads(r[0]) for r in rows]

    def _write_json(self, vertical: Vertical) -> None:
        rounds = self.get_rounds(vertical)
        out_path = self.json_dir / f"fl_rounds_{vertical}.json"
        payload = {
            "vertical": vertical,
            "is_simulated": True,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "rounds_history": rounds,
        }
        out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def _vertical_task_and_eval_data(
    vertical: Vertical,
    cfg: PlatformConfig,
) -> tuple[Literal["binary", "regression"], int, np.ndarray, np.ndarray]:
    """Load vertical task type, feature dimension, and held-out global test set."""
    seed = cfg.platform.seed
    if vertical == "energy":
        splits = create_federated_splits(seed=seed)
        return "binary", ENERGY_FEATURE_DIM, splits["global_test"]["X"], splits["global_test"]["y"]
    if vertical == "industrial":
        splits = create_industrial_splits(seed=seed, target="fault", config=cfg)
        return "binary", INDUSTRIAL_FEATURE_DIM, splits["global_test"]["X"], splits["global_test"]["y"]
    splits = create_civic_forecast_splits(seed=seed, config=cfg)
    return "regression", CIVIC_FEATURE_DIM, splits["global_test"]["X"], splits["global_test"]["y"]


class UrjaSetuDPStrategy(FedAvg):
    """
    Custom Flower strategy implementing:
      - Clip-aware sample-weighted FedAvg / FedProx
      - Server-side Gaussian DP noise + moments-accountant PrivacyBudgetLedger
      - Held-out global test evaluation after each round
      - Server-side ONNX FP32 export + INT8 dynamic quantization + SHA-256 manifest push
      - SQLite + JSON persistence + MQTT round telemetry
    """

    def __init__(
        self,
        *,
        vertical: Vertical,
        config: PlatformConfig,
        task_type: Literal["binary", "regression"],
        input_dim: int,
        weight_keys: list[str],
        initial_weights: dict[str, np.ndarray],
        test_X: np.ndarray,
        test_y: np.ndarray,
        algorithm: Literal["fedavg", "fedprox"] = "fedavg",
        mu: float = 0.0,
        dp_sigma: float | None = None,
        l2_clip_norm: float | None = None,
        local_epochs: int | None = None,
        batch_size: int | None = None,
        lr: float | None = None,
        min_fit_clients: int | None = None,
        min_available_clients: int | None = None,
        dropout_prob: float = 0.0,
        straggler_delay_s: float = 0.0,
        straggler_client_idx: int | None = None,
        secure_aggregation: bool = False,
        require_signatures: bool = False,
        store: RoundHistoryStore | None = None,
        audit_logger: AuditLogger | None = None,
        verifier: UpdateVerifier | None = None,
        mqtt_publisher: mqtt.Client | None = None,
    ) -> None:
        self.vertical = vertical
        self.config = config
        self.task_type = task_type
        self.input_dim = input_dim
        self.weight_keys = weight_keys
        self.current_weights = {k: v.copy() for k, v in initial_weights.items()}
        self.test_X = test_X
        self.test_y = test_y
        self.algorithm = algorithm
        self.mu = config.differential_privacy.fedprox_mu if (algorithm == "fedprox" and mu == 0.0) else mu
        self.dp_sigma = config.differential_privacy.noise_multiplier_sigma if dp_sigma is None else dp_sigma
        self.l2_clip_norm = config.differential_privacy.clipping_norm_C if l2_clip_norm is None else l2_clip_norm
        self.local_epochs = config.phase4.local_epochs if local_epochs is None else local_epochs
        self.batch_size = config.phase4.batch_size if batch_size is None else batch_size
        self.lr = config.phase4.lr if lr is None else lr
        self.dropout_prob = dropout_prob
        self.straggler_delay_s = straggler_delay_s
        self.straggler_client_idx = straggler_client_idx
        self.secure_aggregation = secure_aggregation
        self.require_signatures = require_signatures
        self.rng = np.random.default_rng(config.platform.seed)

        self.eval_model = ElectricityAnomalyModel(
            input_dim=input_dim, lr=self.lr, seed=config.platform.seed, task=task_type
        )
        p5 = config.phase5
        budget_thr = float(p5.privacy_ledger.budget_thresholds.get(vertical, 10.0))
        self.ledger = PrivacyBudgetLedger(
            vertical=vertical,
            sigma=self.dp_sigma,
            clip_norm_C=self.l2_clip_norm,
            delta=config.differential_privacy.target_delta,
            budget_threshold=budget_thr,
            pause_on_exceeded=p5.privacy_ledger.pause_on_budget_exceeded,
        )
        self.store = store or RoundHistoryStore(
            db_path=config.phase4.round_db_path,
            json_dir=config.phase4.round_json_dir,
        )
        self.audit = audit_logger or AuditLogger(p5.audit_log.path)
        self.verifier = verifier or UpdateVerifier.from_keys_dir(p5.signing.keys_dir)
        self.mqtt_publisher = mqtt_publisher
        self.round_history: list[dict[str, Any]] = []
        self.latest_manifest: ModelAvailableManifest | None = None
        self.rejected_updates: list[dict[str, Any]] = []
        self._peer_secagg_pub_b64: dict[str, str] = {}

        init_params = ndarrays_to_parameters(weights_dict_to_ndarrays(initial_weights, weight_keys))
        super().__init__(
            fraction_fit=1.0,
            fraction_evaluate=0.0,
            min_fit_clients=min_fit_clients or config.phase4.min_fit_clients,
            min_evaluate_clients=0,
            min_available_clients=min_available_clients or config.phase4.min_available_clients,
            accept_failures=True,
            initial_parameters=init_params,
        )

    def configure_fit(
        self,
        server_round: int,
        parameters: Parameters,
        client_manager: ClientManager,
    ) -> list[tuple[ClientProxy, FitIns]]:
        fit_cfg = super().configure_fit(server_round, parameters, client_manager)
        configured: list[tuple[ClientProxy, FitIns]] = []
        for idx, (proxy, fit_ins) in enumerate(fit_cfg):
            cfg_dict: dict[str, Scalar] = {
                "server_round": server_round,
                "local_epochs": self.local_epochs,
                "batch_size": self.batch_size,
                "lr": self.lr,
                "mu": self.mu,
                "l2_clip_norm": self.l2_clip_norm,
                "dropout_prob": self.dropout_prob,
                "secure_aggregation": self.secure_aggregation,
                "mask_scale": self.config.phase5.secure_aggregation.mask_scale,
                "peer_secagg_keys_json": json.dumps(self._peer_secagg_pub_b64),
                "straggler_delay_s": (
                    self.straggler_delay_s
                    if (self.straggler_client_idx is not None and idx == self.straggler_client_idx)
                    else 0.0
                ),
            }
            configured.append((proxy, FitIns(fit_ins.parameters, cfg_dict)))
        return configured

    def aggregate_fit(
        self,
        server_round: int,
        results: list[tuple[ClientProxy, FitRes]],
        failures: list[tuple[ClientProxy, FitRes] | BaseException],
    ) -> tuple[Parameters | None, dict[str, Scalar]]:
        if self.ledger.paused:
            logger.warning("[PRIVACY-BUDGET] vertical=%s paused; skipping round %d", self.vertical, server_round)
            return ndarrays_to_parameters(weights_dict_to_ndarrays(self.current_weights, self.weight_keys)), {}

        if failures:
            logger.warning(
                "[ROUND %d] vertical=%s tolerated %d client failure(s); aggregating %d survivors",
                server_round,
                self.vertical,
                len(failures),
                len(results),
            )
        if not results:
            logger.error("[ROUND %d] No surviving clients; retaining previous global weights", server_round)
            return ndarrays_to_parameters(weights_dict_to_ndarrays(self.current_weights, self.weight_keys)), {}

        # Step 1: Verify Ed25519 signatures & anti-replay before accepting any update
        verified_results: list[tuple[ClientProxy, FitRes]] = []
        for proxy, fit_res in results:
            raw_arrays = parameters_to_ndarrays(fit_res.parameters)
            cid = str(fit_res.metrics.get("node_id", proxy.cid))
            env_json = fit_res.metrics.get("signed_envelope_json")
            if env_json:
                try:
                    env = SignedUpdateEnvelope.model_validate_json(str(env_json))
                    ver = self.verifier.verify(env, raw_arrays, expected_round=server_round)
                except Exception as exc:
                    ver = type("V", (), {"valid": False, "reason": str(exc)})()
                if not ver.valid:
                    self.rejected_updates.append({"round": server_round, "node_id": cid, "reason": ver.reason})
                    self.audit.append(
                        actor=cid,
                        action="update_rejected",
                        fl_round=server_round,
                        checksum=compute_weights_sha256(raw_arrays),
                        details={"vertical": self.vertical, "reason": ver.reason},
                    )
                    logger.warning("[SECURITY] Rejected update from %s in round %d: %s", cid, server_round, ver.reason)
                    continue
            elif self.require_signatures:
                self.rejected_updates.append({"round": server_round, "node_id": cid, "reason": "missing_signature"})
                self.audit.append(
                    actor=cid,
                    action="update_rejected",
                    fl_round=server_round,
                    checksum=compute_weights_sha256(raw_arrays),
                    details={"vertical": self.vertical, "reason": "missing_signature"},
                )
                continue

            sec_pub = fit_res.metrics.get("secagg_pub_b64")
            if sec_pub:
                self._peer_secagg_pub_b64[cid] = str(sec_pub)
            verified_results.append((proxy, fit_res))

        if not verified_results:
            logger.error("[ROUND %d] All client updates rejected or empty", server_round)
            return ndarrays_to_parameters(weights_dict_to_ndarrays(self.current_weights, self.weight_keys)), {}

        total_samples = sum(max(1, fit_res.num_examples) for _, fit_res in verified_results)
        k_clients = len(verified_results)

        accum = {k: np.zeros_like(arr, dtype=np.float32) for k, arr in self.current_weights.items()}
        client_reports: list[dict[str, Any]] = []
        participating_ids: list[str] = []

        secagg_masked_updates: dict[str, dict[str, np.ndarray]] = {}
        secagg_expected_peers: list[str] = []

        for proxy, fit_res in verified_results:
            n_k = max(1, fit_res.num_examples)
            factor = float(n_k) / float(total_samples)
            client_w = ndarrays_to_weights_dict(parameters_to_ndarrays(fit_res.parameters), self.weight_keys)
            cid = str(fit_res.metrics.get("node_id", proxy.cid))

            is_masked = bool(fit_res.metrics.get("secagg_masked", False))
            if is_masked:
                secagg_masked_updates[cid] = client_w
                sec_peers_raw = fit_res.metrics.get("secagg_peers_json")
                if sec_peers_raw and not secagg_expected_peers:
                    secagg_expected_peers = list(json.loads(str(sec_peers_raw)))
                l2_norm = float(fit_res.metrics.get("raw_l2_norm", 0.0))
            else:
                sq_norm = sum(float(np.sum((client_w[k] - self.current_weights[k]) ** 2)) for k in self.weight_keys)
                l2_norm = float(np.sqrt(sq_norm))
                if self.l2_clip_norm > 0.0 and l2_norm > self.l2_clip_norm:
                    clip_scale = self.l2_clip_norm / (l2_norm + 1e-9)
                    for k in self.weight_keys:
                        client_w[k] = self.current_weights[k] + (client_w[k] - self.current_weights[k]) * clip_scale

                for k in self.weight_keys:
                    accum[k] += factor * client_w[k]

            participating_ids.append(cid)
            client_reports.append(
                {
                    "client_id": cid,
                    "sample_count": n_k,
                    "train_loss": float(fit_res.metrics.get("train_loss", 0.0)),
                    "raw_l2_norm": float(fit_res.metrics.get("raw_l2_norm", l2_norm)),
                    "clipped": bool(fit_res.metrics.get("clipped", False)),
                    "secagg_masked": is_masked,
                }
            )

        if secagg_masked_updates:
            expected = secagg_expected_peers or list(secagg_masked_updates.keys())
            session = SecAggServerSession(
                round_id=server_round,
                expected_peers=expected,
                keys=self.weight_keys,
                min_survivors=self.min_fit_clients,
                mask_scale=self.config.phase5.secure_aggregation.mask_scale,
                dropout_policy=self.config.phase5.secure_aggregation.dropout_policy,
            )
            sec_res = session.aggregate(secagg_masked_updates)
            if sec_res.aborted or sec_res.aggregated_sum is None:
                self.audit.append(
                    actor="fl-server",
                    action="secagg_aborted",
                    fl_round=server_round,
                    checksum=compute_weights_sha256(weights_dict_to_ndarrays(self.current_weights, self.weight_keys)),
                    details={"vertical": self.vertical, "reason": sec_res.reason},
                )
                return ndarrays_to_parameters(weights_dict_to_ndarrays(self.current_weights, self.weight_keys)), {}
            for k in self.weight_keys:
                accum[k] = self.current_weights[k] + (sec_res.aggregated_sum[k] / float(total_samples))

        # Server-side Gaussian DP noise injection
        if self.dp_sigma > 0.0:
            noise_scale = (self.dp_sigma * self.l2_clip_norm) / float(k_clients)
            for k in self.weight_keys:
                noise = self.rng.normal(0.0, noise_scale, size=accum[k].shape).astype(np.float32)
                accum[k] += noise

        self.current_weights = accum
        dp_epsilon = self.ledger.record_round(server_round, k_clients)
        if self.ledger.budget_alert_triggered:
            self.audit.append(
                actor="privacy-ledger",
                action="privacy_budget_exceeded",
                fl_round=server_round,
                checksum=compute_weights_sha256(weights_dict_to_ndarrays(self.current_weights, self.weight_keys)),
                details={"vertical": self.vertical, "epsilon": dp_epsilon, "threshold": self.ledger.budget_threshold},
            )

        # Evaluate on vertical's held-out global test set
        round_record = self._evaluate_and_record(
            server_round=server_round,
            participating_ids=participating_ids,
            client_reports=client_reports,
            dp_epsilon=dp_epsilon,
        )

        # Export + INT8 quantize ONNX model and push manifest
        manifest = self._export_quantize_and_push(server_round)
        self.latest_manifest = manifest
        round_record["model_sha256"] = manifest.sha256
        round_record["onnx_int8_path"] = manifest.onnx_path
        round_record["budget_alert"] = self.ledger.budget_alert_triggered

        self.audit.append(
            actor="fl-server",
            action="round_aggregated",
            fl_round=server_round,
            checksum=manifest.sha256,
            details={
                "vertical": self.vertical,
                "clients": participating_ids,
                "epsilon": round(dp_epsilon, 6),
                "secagg": bool(secagg_masked_updates),
            },
        )

        self.round_history.append(round_record)
        self.store.save_round(
            self.vertical,
            round_record,
            clear_existing_round_one=(server_round == 1),
        )
        self._publish_round_metrics(round_record)

        agg_params = ndarrays_to_parameters(weights_dict_to_ndarrays(self.current_weights, self.weight_keys))
        agg_metrics: dict[str, Scalar] = {
            "estimated_dp_epsilon": float(dp_epsilon),
            "test_loss": float(round_record["test_loss"]),
        }
        return agg_params, agg_metrics

    def _evaluate_and_record(
        self,
        *,
        server_round: int,
        participating_ids: list[str],
        client_reports: list[dict[str, Any]],
        dp_epsilon: float,
    ) -> dict[str, Any]:
        self.eval_model.set_weights(self.current_weights)
        base: dict[str, Any] = {
            "round": server_round,
            "participating_clients": participating_ids,
            "client_count": len(participating_ids),
            "algorithm": "FedProx" if self.algorithm == "fedprox" or self.mu > 0.0 else "FedAvg",
            "mu": self.mu,
            "dp_sigma": self.dp_sigma,
            "l2_clip_norm": self.l2_clip_norm,
            "estimated_dp_epsilon": dp_epsilon,
            "client_reports": client_reports,
            "is_simulated": True,
        }

        if self.task_type == "regression":
            preds = self.eval_model.predict_values(self.test_X)
            mse = float(np.mean((preds - self.test_y) ** 2))
            reg_m = compute_regression_metrics(self.test_y, preds)
            base.update(
                {
                    "test_loss": mse,
                    "test_mae": reg_m["mae"],
                    "test_rmse": reg_m["rmse"],
                    "test_asymmetric_late_penalty": reg_m["asymmetric_late_penalty"],
                }
            )
            return base

        probs = self.eval_model.predict_proba(self.test_X)
        eps = 1e-7
        bce = float(-np.mean(self.test_y * np.log(probs + eps) + (1.0 - self.test_y) * np.log(1.0 - probs + eps)))
        m = compute_binary_metrics(self.test_y, probs)
        base.update(
            {
                "test_loss": bce,
                "test_accuracy": m["accuracy"],
                "test_precision": m["precision"],
                "test_recall": m["recall"],
                "test_f1": m["f1_score"],
                "test_roc_auc": m["roc_auc"],
                "confusion_matrix": {"tp": m["tp"], "fp": m["fp"], "fn": m["fn"], "tn": m["tn"]},
            }
        )
        return base

    def _export_quantize_and_push(self, server_round: int) -> ModelAvailableManifest:
        live_dir = ROOT / self.config.phase4.live_models_dir
        live_dir.mkdir(parents=True, exist_ok=True)
        fp32_path = live_dir / f"{self.vertical}_round_{server_round}_fp32.onnx"
        int8_path = live_dir / f"{self.vertical}_round_{server_round}_int8.onnx"

        export_mlp_weights_to_onnx(
            weights=self.current_weights,
            input_dim=self.input_dim,
            output_path=fp32_path,
            model_name=f"urjasetu_{self.vertical}_r{server_round}",
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            quantize_dynamic(
                model_input=str(fp32_path),
                model_output=str(int8_path),
                weight_type=QuantType.QUInt8,
            )

        sha = hashlib.sha256(int8_path.read_bytes()).hexdigest()
        manifest = ModelAvailableManifest(
            schema_version=self.config.platform.schema_version,
            vertical=self.vertical,
            fl_round=server_round,
            onnx_path=str(int8_path),
            sha256=sha,
            model_version=f"{self.config.edge.model_version}-r{server_round}",
            is_simulated=True,
        )

        if self.mqtt_publisher is not None:
            topic = self.config.phase4.model_available_topic_template.format(
                prefix=self.config.mqtt.topic_prefix, vertical=self.vertical
            )
            self.mqtt_publisher.publish(topic, manifest.model_dump_json(), qos=self.config.mqtt.qos)

        return manifest

    def _publish_round_metrics(self, round_record: dict[str, Any]) -> None:
        if self.mqtt_publisher is None:
            return
        topic = self.config.phase4.round_metrics_topic_template.format(
            prefix=self.config.mqtt.topic_prefix, vertical=self.vertical
        )
        self.mqtt_publisher.publish(topic, json.dumps(round_record), qos=self.config.mqtt.qos)


def _try_connect_mqtt(cfg: PlatformConfig, client_id: str) -> mqtt.Client | None:
    try:
        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
        )
        client.username_pw_set(cfg.mqtt.username, cfg.mqtt.password)
        client.connect(cfg.mqtt.host, cfg.mqtt.port, keepalive=cfg.mqtt.keepalive_s)
        client.loop_start()
        return client
    except Exception:
        return None


def build_strategy_for_vertical(
    vertical: Vertical,
    *,
    config: PlatformConfig | None = None,
    algorithm: Literal["fedavg", "fedprox"] = "fedavg",
    mu: float = 0.0,
    dp_sigma: float | None = None,
    l2_clip_norm: float | None = None,
    local_epochs: int | None = None,
    min_fit_clients: int | None = None,
    min_available_clients: int | None = None,
    dropout_prob: float = 0.0,
    straggler_delay_s: float = 0.0,
    straggler_client_idx: int | None = None,
    secure_aggregation: bool = False,
    require_signatures: bool = False,
    enable_mqtt: bool = True,
) -> UrjaSetuDPStrategy:
    """Create a configured UrjaSetuDPStrategy for any vertical."""
    cfg = config or load_platform_config()
    task_type, input_dim, test_X, test_y = _vertical_task_and_eval_data(vertical, cfg)
    template = ElectricityAnomalyModel(input_dim=input_dim, lr=cfg.phase4.lr, seed=cfg.platform.seed, task=task_type)
    init_weights = template.get_weights()
    keys = list(init_weights.keys())
    mqtt_pub = _try_connect_mqtt(cfg, f"urjasetu-fl-srv-{vertical}") if enable_mqtt else None

    return UrjaSetuDPStrategy(
        vertical=vertical,
        config=cfg,
        task_type=task_type,
        input_dim=input_dim,
        weight_keys=keys,
        initial_weights=init_weights,
        test_X=test_X,
        test_y=test_y,
        algorithm=algorithm,
        mu=mu,
        dp_sigma=dp_sigma,
        l2_clip_norm=l2_clip_norm,
        local_epochs=local_epochs,
        min_fit_clients=min_fit_clients,
        min_available_clients=min_available_clients,
        dropout_prob=dropout_prob,
        straggler_delay_s=straggler_delay_s,
        straggler_client_idx=straggler_client_idx,
        secure_aggregation=secure_aggregation,
        require_signatures=require_signatures,
        mqtt_publisher=mqtt_pub,
    )


def run_flower_server(
    vertical: Vertical,
    *,
    rounds: int | None = None,
    server_address: str | None = None,
    config: PlatformConfig | None = None,
    algorithm: Literal["fedavg", "fedprox"] = "fedavg",
    mu: float = 0.0,
    dp_sigma: float | None = None,
    l2_clip_norm: float | None = None,
    local_epochs: int | None = None,
    min_fit_clients: int | None = None,
    min_available_clients: int | None = None,
    dropout_prob: float = 0.0,
    straggler_delay_s: float = 0.0,
    straggler_client_idx: int | None = None,
    secure_aggregation: bool = False,
    require_signatures: bool = False,
    use_tls: bool | None = None,
    enable_mqtt: bool = True,
) -> UrjaSetuDPStrategy:
    """Start Flower gRPC server and run `rounds` federation rounds."""
    cfg = config or load_platform_config()
    num_rounds = rounds or cfg.phase4.default_rounds
    port = cfg.phase4.ports_by_vertical[vertical]
    addr = server_address or f"{cfg.phase4.grpc_host}:{port}"

    strategy = build_strategy_for_vertical(
        vertical,
        config=cfg,
        algorithm=algorithm,
        mu=mu,
        dp_sigma=dp_sigma,
        l2_clip_norm=l2_clip_norm,
        local_epochs=local_epochs,
        min_fit_clients=min_fit_clients,
        min_available_clients=min_available_clients,
        dropout_prob=dropout_prob,
        straggler_delay_s=straggler_delay_s,
        straggler_client_idx=straggler_client_idx,
        secure_aggregation=secure_aggregation,
        require_signatures=require_signatures,
        enable_mqtt=enable_mqtt,
    )

    certs: tuple[bytes, bytes, bytes] | None = None
    tls_on = cfg.phase5.tls.enabled if use_tls is None else use_tls
    if tls_on:
        ca_p = ROOT / cfg.phase5.tls.ca_cert
        srv_crt = ROOT / cfg.phase5.tls.server_cert
        srv_key = ROOT / cfg.phase5.tls.server_key
        if ca_p.exists() and srv_crt.exists() and srv_key.exists():
            certs = (ca_p.read_bytes(), srv_crt.read_bytes(), srv_key.read_bytes())

    try:
        start_server(
            server_address=addr,
            config=ServerConfig(num_rounds=num_rounds),
            strategy=strategy,
            certificates=certs,
        )
    finally:
        if strategy.mqtt_publisher is not None:
            strategy.mqtt_publisher.loop_stop()
            strategy.mqtt_publisher.disconnect()
        strategy.store.close()

    return strategy


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s %(message)s")
    cfg = load_platform_config()

    parser = argparse.ArgumentParser(description="UrjaSetu Flower gRPC FL Server")
    parser.add_argument("--vertical", required=True, choices=["energy", "industrial", "civic"])
    parser.add_argument("--rounds", type=int, default=cfg.phase4.default_rounds)
    parser.add_argument("--algorithm", choices=["fedavg", "fedprox"], default="fedavg")
    parser.add_argument("--mu", type=float, default=0.0)
    parser.add_argument("--dp-sigma", type=float, default=None)
    parser.add_argument("--clip-norm", type=float, default=None)
    parser.add_argument("--local-epochs", type=int, default=None)
    parser.add_argument("--min-clients", type=int, default=None)
    parser.add_argument("--dropout-prob", type=float, default=0.0)
    parser.add_argument("--straggler-delay", type=float, default=0.0)
    parser.add_argument("--straggler-idx", type=int, default=None)
    parser.add_argument("--server-address", default=None)
    parser.add_argument("--secagg", action="store_true")
    parser.add_argument("--require-signatures", action="store_true")
    parser.add_argument("--tls", action="store_true")
    parser.add_argument("--no-mqtt", action="store_true")
    args = parser.parse_args(argv)

    strat = run_flower_server(
        args.vertical,
        rounds=args.rounds,
        server_address=args.server_address,
        config=cfg,
        algorithm=args.algorithm,
        mu=args.mu,
        dp_sigma=args.dp_sigma,
        l2_clip_norm=args.clip_norm,
        local_epochs=args.local_epochs,
        min_fit_clients=args.min_clients,
        min_available_clients=args.min_clients,
        dropout_prob=args.dropout_prob,
        straggler_delay_s=args.straggler_delay,
        straggler_client_idx=args.straggler_idx,
        secure_aggregation=args.secagg,
        require_signatures=args.require_signatures,
        use_tls=True if args.tls else None,
        enable_mqtt=not args.no_mqtt,
    )
    print(f"[OK] Flower server finished {len(strat.round_history)} rounds for {args.vertical}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
