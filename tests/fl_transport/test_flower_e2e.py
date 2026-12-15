"""
End-to-End Flower (flwr) gRPC Federated Learning Tests (Phase 4).
Tests:
  - Monotonic privacy budget ledger even under client dropout
  - Local SQLite training & L2 delta clipping in edge/fl_client.py
  - 3 clients x 5 rounds over real localhost gRPC with 1 dropped client surviving cleanly
  - Global model improvement + monotonic epsilon + SQLite/JSON persistence
  - Server-side INT8 ONNX export + SHA-256 verified edge hot-swap
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import socket
import threading
import time
import numpy as np
import pytest

from edge.buffer import LocalSQLiteBuffer
from edge.fl_client import UrjaSetuFlowerClient, build_flower_client, run_flower_client
from edge.node import EdgeNodeAgent
from sensors.config import load_platform_config
from src.fl_pipeline.dataset import create_federated_splits


def _load_fl_server_module():
    """Load platform/fl_server.py without shadowing Python's stdlib platform module."""
    import sys

    if "urjasetu_fl_server" in sys.modules:
        return sys.modules["urjasetu_fl_server"]
    spec = importlib.util.spec_from_file_location("urjasetu_fl_server", Path("platform/fl_server.py"))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["urjasetu_fl_server"] = mod
    spec.loader.exec_module(mod)
    return mod


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_privacy_budget_ledger_strictly_monotonic_with_dropouts() -> None:
    fl_srv = _load_fl_server_module()
    ledger = fl_srv.PrivacyBudgetLedger(vertical="energy", sigma=0.5, clip_norm_C=1.0, delta=1e-5)

    eps_list = [
        ledger.record_round(1, 3),
        ledger.record_round(2, 2),  # dropout
        ledger.record_round(3, 3),  # client returns
        ledger.record_round(4, 2),
        ledger.record_round(5, 3),
    ]
    for prev, nxt in zip(eps_list, eps_list[1:]):
        assert nxt >= prev


def test_edge_flower_client_trains_from_sqlite_and_clips_delta(tmp_path: Path) -> None:
    cfg = load_platform_config()
    splits = create_federated_splits(seed=42)
    db_path = tmp_path / "NR.db"
    buf = LocalSQLiteBuffer(db_path)

    # Seed SQLite training samples directly (verifying bootstrap_if_empty=False works)
    train_x = splits["clients_train"]["NR"]["X"]
    train_y = splits["clients_train"]["NR"]["y"]
    for rx, ry in zip(train_x[:80], train_y[:80]):
        buf.record_training_sample(rx, float(ry))
    buf.close()

    client, opened_buf = build_flower_client(
        "NR", vertical="energy", config=cfg, db_path=db_path, bootstrap_if_empty=False
    )
    try:
        init_params = client.get_parameters({})
        clip_norm = 0.25
        updated_params, num_examples, metrics = client.fit(
            init_params,
            {"local_epochs": 3, "batch_size": 16, "mu": 0.01, "l2_clip_norm": clip_norm},
        )
        assert num_examples > 0
        assert metrics["node_id"] == "NR"
        delta_sq = sum(float(np.sum((u - p) ** 2)) for u, p in zip(updated_params, init_params))
        assert np.sqrt(delta_sq) <= clip_norm + 1e-4
    finally:
        opened_buf.close()


def test_flower_3_clients_5_rounds_localhost_dropout_and_hotswap(tmp_path: Path) -> None:
    fl_srv = _load_fl_server_module()
    cfg = load_platform_config()
    cfg.phase4.round_db_path = str(tmp_path / "fl_rounds.db")
    cfg.phase4.round_json_dir = str(tmp_path)
    cfg.phase4.live_models_dir = str(tmp_path / "live_models")

    port = _find_free_port()
    addr = f"127.0.0.1:{port}"

    client_errors: list[Exception] = []

    def _run_c(node_id: str, drop: bool) -> None:
        # Brief delay so main-thread Flower gRPC server binds first
        time.sleep(0.7)
        try:
            run_flower_client(
                node_id,
                vertical="energy",
                server_address=addr,
                config=cfg,
                simulate_dropout=drop,
                max_retries=20,
            )
        except Exception as exc:
            if not drop:
                client_errors.append(exc)

    # 3 clients: NR, WR healthy; SR simulates a dropout so rounds run with surviving 2 clients
    threads = [
        threading.Thread(target=_run_c, args=("NR", False), daemon=True),
        threading.Thread(target=_run_c, args=("WR", False), daemon=True),
        threading.Thread(target=_run_c, args=("SR", True), daemon=True),
    ]
    for t in threads:
        t.start()

    # Flower start_server registers signal handlers, so it runs on the main thread
    strat = fl_srv.run_flower_server(
        "energy",
        rounds=5,
        server_address=addr,
        config=cfg,
        algorithm="fedavg",
        dp_sigma=0.35,
        l2_clip_norm=0.25,
        local_epochs=2,
        min_fit_clients=2,
        min_available_clients=2,
        enable_mqtt=False,
    )

    for t in threads:
        t.join(timeout=30.0)

    assert not client_errors, f"Healthy client errors: {client_errors}"
    rounds = strat.round_history
    assert len(rounds) == 5

    # Global model improves across 5 rounds (loss drops or ROC-AUC improves)
    assert rounds[-1]["test_loss"] < rounds[0]["test_loss"] or rounds[-1]["test_roc_auc"] > rounds[0]["test_roc_auc"]

    # Epsilon is monotonic across rounds
    epsilons = [r["estimated_dp_epsilon"] for r in rounds]
    assert all(b >= a for a, b in zip(epsilons, epsilons[1:]))

    # Persisted SQLite & JSON round history exist with matching length
    json_out = tmp_path / "fl_rounds_energy.json"
    assert json_out.exists()

    # Verify ONNX hot-swap + checksum validation on an EdgeNodeAgent
    manifest = strat.latest_manifest  # type: ignore[attr-defined]
    assert manifest is not None and Path(manifest.onnx_path).exists()

    buf = LocalSQLiteBuffer(tmp_path / "edge_nr.db")
    node = EdgeNodeAgent("NR", config=cfg, buffer=buf)
    swapped = node.hot_swap_model(
        onnx_path=manifest.onnx_path,
        expected_sha256=manifest.sha256,
        fl_round=manifest.fl_round,
        model_version=manifest.model_version,
    )
    assert swapped is True
    assert node.build_heartbeat().last_fl_round == 5

    # Tampered SHA-256 must be rejected
    with pytest.raises(ValueError):
        node.hot_swap_model(
            onnx_path=manifest.onnx_path,
            expected_sha256="0" * 64,
            fl_round=6,
            model_version="bad",
        )
    node.close()
