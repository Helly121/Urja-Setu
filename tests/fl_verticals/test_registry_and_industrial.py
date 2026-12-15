"""Tests for model registry, industrial splits, RUL regression, and ONNX export."""

from pathlib import Path
import numpy as np

from edge.inference import OnnxInferenceEngine
from scripts.export_onnx import export_mlp_weights_to_onnx
from src.fl_pipeline.client import compute_regression_metrics
from src.fl_pipeline.industrial_fl import create_industrial_splits
from src.fl_pipeline.models import ElectricityAnomalyModel
from src.fl_pipeline.registry import get_vertical_spec, list_registered_models


def test_model_registry_declarations() -> None:
    registered = set(list_registered_models())
    assert {"energy_theft", "industrial_fault", "industrial_rul", "civic_traffic_forecast"}.issubset(registered)

    ind_rul = get_vertical_spec("industrial_rul")
    assert ind_rul.task_type == "regression"
    assert len(ind_rul.feature_schema) == 16
    m = ind_rul.model_factory(seed=42)
    assert m.task == "regression"


def test_industrial_splits_determinism_and_no_leakage() -> None:
    s1 = create_industrial_splits(seed=42, target="rul")
    s2 = create_industrial_splits(seed=42, target="rul")

    assert s1["is_simulated"] is True
    assert s1["global_test"]["X"].shape[1] == 16
    assert np.array_equal(s1["global_test"]["X"], s2["global_test"]["X"])
    assert np.array_equal(s1["global_test"]["y"], s2["global_test"]["y"])

    # Verify strict disjointness of train, val, and global test feature vectors
    test_rows = {tuple(np.round(row, 6)) for row in s1["global_test"]["X"]}
    for cid in s1["clients_train"]:
        train_rows = {tuple(np.round(row, 6)) for row in s1["clients_train"][cid]["X"]}
        val_rows = {tuple(np.round(row, 6)) for row in s1["clients_val"][cid]["X"]}
        assert train_rows.isdisjoint(test_rows)
        assert val_rows.isdisjoint(test_rows)
        assert train_rows.isdisjoint(val_rows)


def test_rul_regression_asymmetric_penalty_and_onnx_export(tmp_path: Path) -> None:
    y_true = np.array([20.0, 20.0], dtype=np.float32)
    late_pred = np.array([40.0, 40.0], dtype=np.float32)   # over-estimates RUL (dangerous late warning)
    early_pred = np.array([0.0, 0.0], dtype=np.float32)    # conservative early warning

    m_late = compute_regression_metrics(y_true, late_pred)
    m_early = compute_regression_metrics(y_true, early_pred)
    assert m_late["mae"] == m_early["mae"] == 20.0
    assert m_late["asymmetric_late_penalty"] > m_early["asymmetric_late_penalty"]

    model = ElectricityAnomalyModel(input_dim=16, lr=0.01, seed=42, task="regression")
    onnx_path = tmp_path / "rul_test.onnx"
    export_mlp_weights_to_onnx(model.get_weights(), 16, onnx_path, "rul_test")
    engine = OnnxInferenceEngine(onnx_path)
    pred, lat = engine.predict_proba(np.ones(16, dtype=np.float32))
    assert 0.0 <= pred <= 1.0
    assert lat < 20.0
