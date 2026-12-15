"""
UrjaSetu Edge Flower (flwr) NumPyClient (Phase 4).
Runs inside each edge node, training locally on the node's SQLite window store,
L2-clipping the weight update delta, and returning only bounded weights + sample count.
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
from pathlib import Path
import time
from typing import Any, Literal

import flwr as fl
from flwr.client import NumPyClient, start_client
import numpy as np

from edge.buffer import LocalSQLiteBuffer
from edge.features import CIVIC_FEATURE_DIM, ENERGY_FEATURE_DIM, INDUSTRIAL_FEATURE_DIM
from edge.node import resolve_node_subscription
from security.secagg import PairwiseSecAggClient
from security.signing import load_private_key, sign_weights_update
from sensors.config import PlatformConfig, load_platform_config
from sensors.schemas import Vertical
from src.fl_pipeline.civic_fl import create_civic_forecast_splits
from src.fl_pipeline.client import compute_binary_metrics, compute_regression_metrics
from src.fl_pipeline.dataset import create_federated_splits
from src.fl_pipeline.industrial_fl import create_industrial_splits
from src.fl_pipeline.models import ElectricityAnomalyModel

logger = logging.getLogger("urjasetu.fl_client")


def _load_or_bootstrap_local_data(
    node_id: str,
    vertical: Vertical,
    buffer: LocalSQLiteBuffer,
    cfg: PlatformConfig,
    *,
    bootstrap_if_empty: bool = True,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, Literal["binary", "regression"], int]:
    """
    Load local training data from the edge node's SQLite window store.
    If SQLite has fewer than `min_local_samples` and `bootstrap_if_empty=True`,
    deterministically seeds the SQLite store from that node's simulated regional partition.
    """
    if vertical == "energy":
        task_type: Literal["binary", "regression"] = "binary"
        input_dim = ENERGY_FEATURE_DIM
    elif vertical == "industrial":
        task_type = "binary"
        input_dim = INDUSTRIAL_FEATURE_DIM
    else:
        task_type = "regression"
        input_dim = CIVIC_FEATURE_DIM

    x_all, y_all = buffer.load_training_samples(limit=1000, binary_labels=(task_type == "binary"))

    if len(x_all) < cfg.phase4.min_local_samples and bootstrap_if_empty:
        seed = cfg.platform.seed
        if vertical == "energy":
            splits = create_federated_splits(seed=seed)
            cid = node_id if node_id in splits["clients_train"] else "NR"
        elif vertical == "industrial":
            splits = create_industrial_splits(seed=seed, target="fault", config=cfg)
            cid = node_id if node_id in splits["clients_train"] else next(iter(splits["clients_train"]))
        else:
            splits = create_civic_forecast_splits(seed=seed, config=cfg)
            cid_map = {"JNC-RAJKAMAL": "CIV-CORE", "JNC-IRWIN": "CIV-CORE"}
            cid = cid_map.get(node_id, next(iter(splits["clients_train"])))

        boot_x = splits["clients_train"][cid]["X"]
        boot_y = splits["clients_train"][cid]["y"]
        for row_x, row_y in zip(boot_x, boot_y):
            buffer.record_training_sample(row_x, float(row_y))
        x_all, y_all = buffer.load_training_samples(limit=1000, binary_labels=(task_type == "binary"))

    if len(x_all) == 0:
        raise RuntimeError(f"No local SQLite training samples available for node '{node_id}'.")

    split_idx = max(1, int(len(x_all) * 0.8))
    train_x, val_x = x_all[:split_idx], x_all[split_idx:]
    train_y, val_y = y_all[:split_idx], y_all[split_idx:]
    if len(val_x) == 0:
        val_x, val_y = train_x, train_y

    return train_x, train_y, val_x, val_y, task_type, input_dim


class UrjaSetuFlowerClient(NumPyClient):
    """Flower NumPyClient training on a node's SQLite window store with L2 delta clipping."""

    def __init__(
        self,
        *,
        node_id: str,
        vertical: Vertical,
        train_X: np.ndarray,
        train_y: np.ndarray,
        val_X: np.ndarray,
        val_y: np.ndarray,
        task_type: Literal["binary", "regression"],
        input_dim: int,
        lr: float = 0.005,
        seed: int = 42,
        simulate_dropout: bool = False,
        force_straggler_s: float = 0.0,
        signing_key_path: str | Path | None = None,
        mask_scale: float = 1.0,
    ) -> None:
        self.node_id = node_id
        self.vertical = vertical
        self.train_X = train_X
        self.train_y = train_y
        self.val_X = val_X
        self.val_y = val_y
        self.task_type = task_type
        self.input_dim = input_dim
        self.simulate_dropout = simulate_dropout
        self.force_straggler_s = force_straggler_s
        self.rng = np.random.default_rng(seed + abs(hash(node_id)) % 10000)

        self.model = ElectricityAnomalyModel(input_dim=input_dim, lr=lr, seed=seed, task=task_type)
        self.weight_keys = list(self.model.get_weights().keys())
        self.secagg = PairwiseSecAggClient(node_id=node_id, mask_scale=mask_scale)
        self._signing_key = None
        if signing_key_path is not None and Path(signing_key_path).exists():
            self._signing_key = load_private_key(signing_key_path)

    def get_parameters(self, config: dict[str, Any]) -> list[np.ndarray]:
        del config
        w = self.model.get_weights()
        return [np.asarray(w[k], dtype=np.float32) for k in self.weight_keys]

    def fit(
        self,
        parameters: list[np.ndarray],
        config: dict[str, Any],
    ) -> tuple[list[np.ndarray], int, dict[str, Any]]:
        if self.simulate_dropout:
            raise RuntimeError(f"Client {self.node_id} simulated dropout.")

        dropout_prob = float(config.get("dropout_prob", 0.0))
        if dropout_prob > 0.0 and float(self.rng.random()) < dropout_prob:
            raise RuntimeError(f"Client {self.node_id} probabilistic dropout triggered.")

        delay_s = max(self.force_straggler_s, float(config.get("straggler_delay_s", 0.0)))
        if delay_s > 0.0:
            time.sleep(delay_s)

        local_epochs = int(config.get("local_epochs", 2))
        batch_size = int(config.get("batch_size", 32))
        mu = float(config.get("mu", 0.0))
        l2_clip_norm = float(config.get("l2_clip_norm", 1.0))

        global_weights = {
            k: np.asarray(arr, dtype=np.float32) for k, arr in zip(self.weight_keys, parameters)
        }
        self.model.set_weights(global_weights)

        losses: list[float] = []
        for _ in range(local_epochs):
            ep_loss = self.model.train_epoch(
                self.train_X,
                self.train_y,
                batch_size=batch_size,
                mu=mu,
                global_weights=global_weights,
            )
            losses.append(ep_loss)

        local_weights = self.model.get_weights()

        # Compute update delta & L2-clip (matching src/fl_pipeline/client.py)
        deltas: dict[str, np.ndarray] = {}
        sq_norm = 0.0
        for k in self.weight_keys:
            diff = local_weights[k] - global_weights[k]
            deltas[k] = diff
            sq_norm += float(np.sum(diff**2))
        l2_norm = float(np.sqrt(sq_norm))

        clipped = False
        if l2_clip_norm > 0.0 and l2_norm > l2_clip_norm:
            clipped = True
            scale = l2_clip_norm / (l2_norm + 1e-9)
            for k in self.weight_keys:
                deltas[k] = deltas[k] * scale

        bounded_arrays = [
            (global_weights[k] + deltas[k]).astype(np.float32) for k in self.weight_keys
        ]
        n_examples = int(len(self.train_X))
        secagg_masked = False
        secagg_peers_json = ""

        # Apply pairwise-mask Secure Aggregation when enabled and peer public keys are available
        use_secagg = bool(config.get("secure_aggregation", False))
        peer_keys_raw = str(config.get("peer_secagg_keys_json", "{}"))
        peer_b64_map: dict[str, str] = json.loads(peer_keys_raw) if peer_keys_raw else {}
        if use_secagg and len(peer_b64_map) >= 2 and self.node_id in peer_b64_map:
            peer_bytes = {pid: base64.b64decode(b.encode("ascii")) for pid, b in peer_b64_map.items()}
            weighted_deltas = {k: deltas[k] * float(n_examples) for k in self.weight_keys}
            masked_dict = self.secagg.mask_update(
                weighted_deltas,
                self.weight_keys,
                peer_bytes,
                round_id=int(config.get("server_round", 1)),
            )
            bounded_arrays = [masked_dict[k].astype(np.float32) for k in self.weight_keys]
            secagg_masked = True
            secagg_peers_json = json.dumps(sorted(peer_bytes.keys()))

        metrics: dict[str, Any] = {
            "node_id": self.node_id,
            "train_loss": float(np.mean(losses)),
            "raw_l2_norm": l2_norm,
            "clipped": clipped,
            "secagg_pub_b64": base64.b64encode(self.secagg.public_bytes).decode("ascii"),
            "secagg_masked": secagg_masked,
            "secagg_peers_json": secagg_peers_json,
        }
        if self._signing_key is not None:
            env = sign_weights_update(
                node_id=self.node_id,
                fl_round=int(config.get("server_round", 1)),
                arrays=bounded_arrays,
                private_key=self._signing_key,
            )
            metrics["signed_envelope_json"] = env.model_dump_json()

        return bounded_arrays, n_examples, metrics

    def evaluate(
        self,
        parameters: list[np.ndarray],
        config: dict[str, Any],
    ) -> tuple[float, int, dict[str, Any]]:
        del config
        w = {k: np.asarray(arr, dtype=np.float32) for k, arr in zip(self.weight_keys, parameters)}
        self.model.set_weights(w)
        if self.task_type == "regression":
            preds = self.model.predict_values(self.val_X)
            mse = float(np.mean((preds - self.val_y) ** 2))
            m = compute_regression_metrics(self.val_y, preds)
            return mse, int(len(self.val_X)), {"mae": m["mae"]}

        probs = self.model.predict_proba(self.val_X)
        eps = 1e-7
        bce = float(-np.mean(self.val_y * np.log(probs + eps) + (1.0 - self.val_y) * np.log(1.0 - probs + eps)))
        m = compute_binary_metrics(self.val_y, probs)
        return bce, int(len(self.val_X)), {"roc_auc": m["roc_auc"], "f1_score": m["f1_score"]}


def build_flower_client(
    node_id: str,
    *,
    vertical: Vertical | None = None,
    config: PlatformConfig | None = None,
    db_path: str | Path | None = None,
    bootstrap_if_empty: bool = True,
    simulate_dropout: bool = False,
    straggler_delay_s: float = 0.0,
) -> tuple[UrjaSetuFlowerClient, LocalSQLiteBuffer]:
    """Instantiate a Flower NumPyClient backed by the node's local SQLite buffer."""
    cfg = config or load_platform_config()
    resolved_vertical, _ = resolve_node_subscription(node_id, cfg, vertical_override=vertical)
    buf = LocalSQLiteBuffer(db_path or (Path(cfg.edge.sqlite_dir) / f"{node_id}.db"))
    train_x, train_y, val_x, val_y, task_type, input_dim = _load_or_bootstrap_local_data(
        node_id,
        resolved_vertical,
        buf,
        cfg,
        bootstrap_if_empty=bootstrap_if_empty,
    )
    key_path = Path(cfg.phase5.signing.keys_dir) / f"{node_id}_priv.pem"
    client = UrjaSetuFlowerClient(
        node_id=node_id,
        vertical=resolved_vertical,
        train_X=train_x,
        train_y=train_y,
        val_X=val_x,
        val_y=val_y,
        task_type=task_type,
        input_dim=input_dim,
        lr=cfg.phase4.lr,
        seed=cfg.platform.seed,
        simulate_dropout=simulate_dropout,
        force_straggler_s=straggler_delay_s,
        signing_key_path=key_path if key_path.exists() else None,
        mask_scale=cfg.phase5.secure_aggregation.mask_scale,
    )
    return client, buf


def run_flower_client(
    node_id: str,
    *,
    vertical: Vertical | None = None,
    server_address: str | None = None,
    config: PlatformConfig | None = None,
    bootstrap_if_empty: bool = True,
    simulate_dropout: bool = False,
    straggler_delay_s: float = 0.0,
    max_retries: int = 10,
    use_tls: bool | None = None,
) -> None:
    """Connect Flower NumPyClient to gRPC server (with startup retry and optional TLS)."""
    cfg = config or load_platform_config()
    client, buf = build_flower_client(
        node_id,
        vertical=vertical,
        config=cfg,
        bootstrap_if_empty=bootstrap_if_empty,
        simulate_dropout=simulate_dropout,
        straggler_delay_s=straggler_delay_s,
    )
    addr = server_address or f"{cfg.phase4.grpc_host}:{cfg.phase4.ports_by_vertical[client.vertical]}"
    tls_on = cfg.phase5.tls.enabled if use_tls is None else use_tls
    root_certs: bytes | None = None
    if tls_on and Path(cfg.phase5.tls.ca_cert).exists():
        root_certs = Path(cfg.phase5.tls.ca_cert).read_bytes()

    try:
        for attempt in range(max_retries):
            try:
                start_client(
                    server_address=addr,
                    client=client.to_client(),
                    root_certificates=root_certs,
                    insecure=(root_certs is None),
                )
                break
            except Exception as exc:
                if attempt == max_retries - 1:
                    raise
                logger.info("Client %s waiting for gRPC server %s (%s)...", node_id, addr, exc)
                time.sleep(0.5)
    finally:
        buf.close()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="UrjaSetu Edge Flower gRPC Client")
    parser.add_argument("--node-id", required=True)
    parser.add_argument("--vertical", choices=["energy", "industrial", "civic"], default=None)
    parser.add_argument("--server-address", default=None)
    parser.add_argument("--simulate-dropout", action="store_true")
    parser.add_argument("--straggler-delay", type=float, default=0.0)
    parser.add_argument("--no-bootstrap", action="store_true")
    args = parser.parse_args(argv)

    run_flower_client(
        args.node_id,
        vertical=args.vertical,
        server_address=args.server_address,
        bootstrap_if_empty=not args.no_bootstrap,
        simulate_dropout=args.simulate_dropout,
        straggler_delay_s=args.straggler_delay,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
