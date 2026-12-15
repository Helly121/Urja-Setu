"""
Unified Multi-Vertical Benchmark Runner for UrjaSetu (Phase 3).
Executes:
  1. Energy decision support (calibrated DP-FedAvg headline, top-K feeder ranking, demand forecast)
  2. Industrial predictive maintenance (Task A fault classification + Task B RUL regression)
  3. Civic traffic forecasting & resource optimization (Webster signals, streetlights, water pumps)
Serializes all results into src/data/verticalResults.json (without modifying existing energy artifacts).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from sensors.config import PlatformConfig, load_platform_config

from .civic_fl import run_civic_benchmarks
from .energy_decision import run_energy_decision_support
from .industrial_fl import run_industrial_benchmarks
from .registry import list_registered_models


def run_all_vertical_benchmarks(config: PlatformConfig | None = None) -> dict[str, Any]:
    """Run all Phase 3 multi-vertical benchmarks across 5 seeds and save verticalResults.json."""
    cfg = config or load_platform_config()
    p3 = cfg.phase3

    print("=" * 72)
    print(" UrjaSetu Phase 3 — Multi-Vertical Federated & Optimization Suite")
    print(f" Seeds: {p3.seeds} | Rounds: {p3.fl_rounds} | DP sigma={cfg.differential_privacy.noise_multiplier_sigma}")
    print("=" * 72)

    print("\n[1/3] Running Energy Decision Support (Calibration, Top-K Feeders, Demand Forecast)...")
    energy_res = run_energy_decision_support(cfg)

    print("[2/3] Running Industrial Predictive Maintenance (Task A Classification + Task B RUL)...")
    industrial_res = run_industrial_benchmarks(cfg)

    print("[3/3] Running Civic Traffic Forecasting & Resource Optimization...")
    civic_res = run_civic_benchmarks(cfg)

    payload: dict[str, Any] = {
        "metadata": {
            "suite": "UrjaSetu PS-06 Multi-Vertical Benchmarks",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "is_simulated": True,
            "seeds": p3.seeds,
            "fl_rounds": p3.fl_rounds,
            "local_epochs": p3.local_epochs,
            "dp_sigma": cfg.differential_privacy.noise_multiplier_sigma,
            "dp_clip_norm_C": cfg.differential_privacy.clipping_norm_C,
            "registered_models": list_registered_models(),
        },
        "energy": energy_res,
        "industrial": industrial_res,
        "civic": civic_res,
    }

    out_path = Path(p3.output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"\n[OK] Saved multi-vertical results to {out_path}")
    return payload


if __name__ == "__main__":
    run_all_vertical_benchmarks()
