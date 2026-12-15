"""Tests for civic traffic splits, optimizers, and verticalResults.json integrity."""

import json
from pathlib import Path
import numpy as np

from sensors.config import load_platform_config
from src.fl_pipeline.civic_fl import (
    create_civic_forecast_splits,
    simulate_streetlight_dimming,
    simulate_water_pump_scheduler,
    simulate_webster_signal_optimizer,
)


def test_civic_splits_shapes_and_no_leakage() -> None:
    s1 = create_civic_forecast_splits(seed=42)
    s2 = create_civic_forecast_splits(seed=42)

    assert s1["global_test"]["X"].shape[1] == 12
    assert np.array_equal(s1["global_test"]["X"], s2["global_test"]["X"])

    test_rows = {tuple(np.round(row, 6)) for row in s1["global_test"]["X"]}
    for cid in s1["clients_train"]:
        train_rows = {tuple(np.round(row, 6)) for row in s1["clients_train"][cid]["X"]}
        val_rows = {tuple(np.round(row, 6)) for row in s1["clients_val"][cid]["X"]}
        assert train_rows.isdisjoint(test_rows)
        assert val_rows.isdisjoint(test_rows)


def test_civic_optimizers_achieve_positive_gains() -> None:
    cfg = load_platform_config()
    webster = simulate_webster_signal_optimizer(42, cfg)
    assert webster["adaptive_avg_delay_s"] < webster["fixed_avg_delay_s"]
    assert webster["delay_reduction_pct"] > 0.0

    lights = simulate_streetlight_dimming(42, cfg)
    assert lights["optimized_kwh_per_night"] < lights["baseline_kwh_per_night"]
    assert lights["energy_saved_pct"] > 0.0

    pump = simulate_water_pump_scheduler(42, cfg)
    assert pump["scheduled_peak_kwh"] < pump["baseline_peak_kwh"]
    assert pump["peak_energy_saved_pct"] > 0.0
    assert pump["tariff_cost_saved_pct"] > 0.0


def test_vertical_results_json_structure_and_calibrated_headline() -> None:
    cfg = load_platform_config()
    vr_path = Path(cfg.phase3.output_path)
    assert vr_path.exists(), "Run 'make bench-all' to generate src/data/verticalResults.json"

    data = json.loads(vr_path.read_text(encoding="utf-8"))
    assert data["metadata"]["is_simulated"] is True
    assert data["metadata"]["seeds"] == cfg.phase3.seeds

    # Energy calibrated headline > raw before-calibration F1
    headline = data["energy"]["headline_dp_fedavg"]
    assert headline["primary_calibrated_f1"] > headline["before_calibration_raw_f1"]
    assert 0.25 <= headline["before_calibration_raw_f1"] <= 0.35

    # Industrial 4-way comparisons for Task A & Task B
    for task_key in ("task_a_fault_classification", "task_b_rul_regression"):
        task = data["industrial"][task_key]
        for paradigm in ("centralized", "local_only", "dp_fedavg", "dp_fedprox"):
            assert paradigm in task

    # Civic optimization gains
    assert data["civic"]["adaptive_signal_optimization"]["delay_reduction_pct"]["mean"] > 0.0
    assert data["civic"]["resource_optimization"]["streetlight_dimming"]["energy_saved_pct"]["mean"] > 0.0
    assert data["civic"]["resource_optimization"]["water_pump_scheduler"]["peak_energy_saved_pct"]["mean"] > 0.0
