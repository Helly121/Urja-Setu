"""Tests for model registry, industrial splits, RUL regression, and ONNX export."""

from pathlib import Path
import numpy as np
import pytest

from edge.features import INDUSTRIAL_FEATURE_DIM
from edge.industrial_contract import INDUSTRIAL_FEATURE_CONTRACT
from edge.inference import OnnxInferenceEngine
import scripts.export_onnx as export_onnx
from scripts.export_onnx import export_mlp_weights_to_onnx
from sensors.config import load_platform_config
from src.fl_pipeline.client import compute_regression_metrics
from src.fl_pipeline.industrial_fl import (
    IndustrialTrainingDataUnavailable,
    create_industrial_splits,
    create_simulated_industrial_splits,
)
from src.fl_pipeline.models import ElectricityAnomalyModel
from src.fl_pipeline.registry import (
    INDUSTRIAL_FEATURE_SCHEMA,
    get_vertical_spec,
    list_registered_models,
)


def test_model_registry_declarations() -> None:
    registered = set(list_registered_models())
    assert {"energy_theft", "industrial_fault", "industrial_rul", "civic_traffic_forecast"}.issubset(registered)

    ind_rul = get_vertical_spec("industrial_rul")
    assert ind_rul.task_type == "regression"
    assert INDUSTRIAL_FEATURE_SCHEMA == (
        "vib_mean_norm",
        "vib_std_norm",
        "vib_max_norm",
        "kurt_mean_norm",
        "temp_mean_norm",
        "temp_slope",
        "rpm_mean_norm",
        "dropout_frac",
        "vib_x_temp",
        "spectral_energy",
        "dom_bin_ratio",
        "high_freq_ratio",
        "spectral_entropy",
    )
    assert ind_rul.feature_schema == INDUSTRIAL_FEATURE_SCHEMA
    assert len(ind_rul.feature_schema) == INDUSTRIAL_FEATURE_DIM == 13
    assert tuple(item.name for item in INDUSTRIAL_FEATURE_CONTRACT) == (
        ind_rul.feature_schema
    )
    m = ind_rul.model_factory(seed=42)
    assert m.task == "regression"
    assert m.input_dim == INDUSTRIAL_FEATURE_DIM
    fault_model = get_vertical_spec("industrial_fault").model_factory(seed=42)
    assert fault_model.input_dim == INDUSTRIAL_FEATURE_DIM


def test_industrial_splits_determinism_and_no_leakage() -> None:
    s1 = create_simulated_industrial_splits(seed=42, target="rul")
    s2 = create_simulated_industrial_splits(seed=42, target="rul")

    assert s1["is_simulated"] is True
    assert s1["feature_compatibility"] == "simulation_only_scalar_vibration"
    assert s1["global_test"]["X"].shape[1] == INDUSTRIAL_FEATURE_DIM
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

    with pytest.raises(
        IndustrialTrainingDataUnavailable,
        match="No measured Industrial waveform-and-label dataset",
    ):
        create_industrial_splits(seed=42, target="rul")


def test_unavailable_industrial_training_does_not_block_other_exports(
    monkeypatch,
) -> None:
    energy_model = object()
    civic_model = object()

    monkeypatch.setattr(
        export_onnx, "_train_energy_model", lambda seed: energy_model
    )

    def unavailable_industrial(config, seed):
        raise IndustrialTrainingDataUnavailable("measured waveform data unavailable")

    monkeypatch.setattr(
        export_onnx, "_train_industrial_model", unavailable_industrial
    )
    monkeypatch.setattr(
        export_onnx, "_train_civic_model", lambda config, seed: civic_model
    )

    with pytest.warns(RuntimeWarning, match="Skipping Industrial ONNX export"):
        specs, skipped = export_onnx._train_available_model_specs(
            load_platform_config(), 42
        )

    assert [(vertical, dim) for vertical, dim, _ in specs] == [
        ("energy", 30),
        ("civic", 12),
    ]
    assert specs[0][2] is energy_model
    assert specs[1][2] is civic_model
    assert skipped == {"industrial": "measured waveform data unavailable"}


def test_industrial_export_requires_measured_waveform_data() -> None:
    with pytest.raises(
        IndustrialTrainingDataUnavailable,
        match="No measured Industrial waveform-and-label dataset",
    ):
        export_onnx._train_industrial_model(load_platform_config(), 42)


def test_rul_regression_asymmetric_penalty_and_onnx_export(tmp_path: Path) -> None:
    y_true = np.array([20.0, 20.0], dtype=np.float32)
    late_pred = np.array([40.0, 40.0], dtype=np.float32)   # over-estimates RUL (dangerous late warning)
    early_pred = np.array([0.0, 0.0], dtype=np.float32)    # conservative early warning

    m_late = compute_regression_metrics(y_true, late_pred)
    m_early = compute_regression_metrics(y_true, early_pred)
    assert m_late["mae"] == m_early["mae"] == 20.0
    assert m_late["asymmetric_late_penalty"] > m_early["asymmetric_late_penalty"]

    model = ElectricityAnomalyModel(
        input_dim=INDUSTRIAL_FEATURE_DIM,
        lr=0.01,
        seed=42,
        task="regression",
    )
    onnx_path = tmp_path / "rul_test.onnx"
    export_mlp_weights_to_onnx(
        model.get_weights(),
        INDUSTRIAL_FEATURE_DIM,
        onnx_path,
        "rul_test",
    )
    engine = OnnxInferenceEngine(onnx_path, expected_input_dim=INDUSTRIAL_FEATURE_DIM)
    pred, lat = engine.predict_proba(np.ones(INDUSTRIAL_FEATURE_DIM, dtype=np.float32))
    assert 0.0 <= pred <= 1.0
    assert lat < 20.0
