"""
Civic Traffic Forecasting & Resource Optimization Suite (Phase 3).
- Short-horizon (15-min ahead) queue/flow forecaster using FederatedServer regression
- Webster adaptive signal-timing optimizer vs fixed-time baseline (average delay reduction)
- Streetlight dimming schedule driven by predicted traffic/occupancy (% energy saved)
- Water-tank pump scheduler minimizing peak-tariff energy (% energy/cost saved)
All data is SIMULATED.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
import math
from typing import Any
import numpy as np

from edge.features import CIVIC_FEATURE_DIM, extract_civic_features
from sensors.config import PlatformConfig, load_platform_config
from sensors.schemas import SensorReading

from .client import DiscomClient, compute_regression_metrics
from .models import ElectricityAnomalyModel
from .server import FederatedServer


QUEUE_SCALE_VEHICLES = 60.0


def _mean_std(vals: list[float]) -> dict[str, float]:
    arr = np.asarray(vals, dtype=np.float64)
    return {"mean": round(float(np.mean(arr)), 4), "std": round(float(np.std(arr)), 4)}


def _rush_flow(hour_float: float, cfg: PlatformConfig, weight: float) -> float:
    tp = cfg.verticals.civic.traffic_params
    morning = tp.morning_peak_amp * math.exp(
        -((hour_float - tp.morning_peak_hour) ** 2) / (2.0 * tp.morning_peak_width**2)
    )
    evening = tp.evening_peak_amp * math.exp(
        -((hour_float - tp.evening_peak_hour) ** 2) / (2.0 * tp.evening_peak_width**2)
    )
    return max(2.0, (tp.base_vehicles_per_lane + morning + evening) * weight)


def create_civic_forecast_splits(
    seed: int = 42,
    config: PlatformConfig | None = None,
) -> dict[str, Any]:
    """
    Create non-IID 15-min ahead queue/flow forecasting splits across 3 civic junction clusters.
    Zero train/test leakage.
    """
    cfg = config or load_platform_config()
    p3c = cfg.phase3.civic
    tp = cfg.verticals.civic.traffic_params
    rng = np.random.default_rng(seed)
    base_ts = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    horizon_h = p3c.horizon_minutes / 60.0

    clients_train: dict[str, dict[str, np.ndarray]] = {}
    clients_val: dict[str, dict[str, np.ndarray]] = {}
    test_x_parts: list[np.ndarray] = []
    test_y_parts: list[np.ndarray] = []
    summaries: dict[str, dict[str, Any]] = {}

    for cid, cl_cfg in p3c.clusters.items():
        n_samples = p3c.samples_per_cluster
        x_rows: list[np.ndarray] = []
        y_rows: list[float] = []

        for s_idx in range(n_samples):
            start_h = float(rng.uniform(0.0, 24.0))
            win: deque[SensorReading] = deque(maxlen=cfg.edge.civic_window_size)
            for step in range(6):
                h = (start_h + step * (5.0 / 60.0)) % 24.0
                veh = max(1.0, _rush_flow(h, cfg, cl_cfg.demand_scale) + float(rng.normal(0.0, 1.5)))
                cong = float(np.clip(veh / 55.0, 0.0, 1.0))
                spd = max(tp.min_speed_kmph, tp.free_flow_speed_kmph * (1.0 - 0.75 * cong))
                q_len = max(0.5, veh * 0.5 * (0.6 + 0.8 * cong))
                win.append(
                    SensorReading(
                        node_id=cid,
                        vertical="civic",
                        device_id=f"{cid}-J{s_idx % 3}",
                        ts=base_ts + timedelta(minutes=step * 5),
                        metrics={
                            "vehicles_per_lane": veh,
                            "queue_length": q_len,
                            "avg_speed_kmph": spd,
                            "signal_phase": "NS_GREEN",
                        },
                        quality_flag="simulated",
                        is_simulated=True,
                    )
                )

            feats = extract_civic_features(win, free_flow_speed_kmph=tp.free_flow_speed_kmph)
            future_h = (start_h + (5 * 5.0) / 60.0 + horizon_h) % 24.0
            future_veh = _rush_flow(future_h, cfg, cl_cfg.demand_scale)
            future_cong = float(np.clip(future_veh / 55.0, 0.0, 1.0))
            future_queue = max(0.5, future_veh * 0.5 * (0.6 + 0.8 * future_cong))

            x_rows.append(feats.vector)
            y_rows.append(future_queue / QUEUE_SCALE_VEHICLES)

        x_arr = np.vstack(x_rows).astype(np.float32)
        y_arr = np.asarray(y_rows, dtype=np.float32)

        idx = np.arange(n_samples)
        rng.shuffle(idx)
        n_test = int(n_samples * p3c.global_test_ratio)
        test_idx = idx[:n_test]
        tv_idx = idx[n_test:]
        n_val = int(len(tv_idx) * p3c.client_val_ratio)
        val_idx = tv_idx[:n_val]
        train_idx = tv_idx[n_val:]

        clients_train[cid] = {"X": x_arr[train_idx], "y": y_arr[train_idx]}
        clients_val[cid] = {"X": x_arr[val_idx], "y": y_arr[val_idx]}
        test_x_parts.append(x_arr[test_idx])
        test_y_parts.append(y_arr[test_idx])
        summaries[cid] = {
            "client_id": cid,
            "region_name": cl_cfg.name,
            "profile_type": "urban-traffic-cluster",
            "train_samples": int(len(train_idx)),
            "val_samples": int(len(val_idx)),
            "test_samples_contributed": int(len(test_idx)),
            "feature_dim": CIVIC_FEATURE_DIM,
        }

    return {
        "clients_train": clients_train,
        "clients_val": clients_val,
        "global_test": {
            "X": np.concatenate(test_x_parts, axis=0),
            "y": np.concatenate(test_y_parts, axis=0),
        },
        "client_summaries": summaries,
        "is_simulated": True,
    }


def _webster_delay_s(flow_vph: float, green_s: float, cycle_s: float, sat_flow_vph: float) -> float:
    """Webster uniform + overflow vehicle delay model (seconds/vehicle)."""
    lam = float(np.clip(green_s / max(cycle_s, 1.0), 0.1, 0.9))
    capacity_vph = max(lam * sat_flow_vph, 1.0)
    x = float(np.clip(flow_vph / capacity_vph, 0.05, 0.96))
    uniform = (cycle_s * (1.0 - lam) ** 2) / (2.0 * max(1.0 - lam * x, 0.05))
    q_vps = max(flow_vph / 3600.0, 0.01)
    overflow = (x**2) / (2.0 * q_vps * max(1.0 - x, 0.04))
    return float(uniform + min(overflow, 180.0))


def simulate_webster_signal_optimizer(seed: int, config: PlatformConfig) -> dict[str, float]:
    """Compare fixed-time signal plan vs Webster adaptive green split driven by predicted flows."""
    wcfg = config.phase3.civic.webster
    rng = np.random.default_rng(seed)
    fixed_delays: list[float] = []
    adaptive_delays: list[float] = []

    for junc in config.verticals.civic.junctions:
        j_weight = junc.traffic_weight or 1.0
        for hour in range(wcfg.sim_hours):
            # Asymmetric directional demand (NS corridor heavier in morning, EW in evening)
            ns_bias = 1.45 if 7 <= hour <= 13 else 0.72
            ew_bias = 0.72 if 7 <= hour <= 13 else 1.45
            base = _rush_flow(float(hour), config, j_weight) * 18.0
            q_ns = max(120.0, base * ns_bias * float(rng.uniform(0.92, 1.08)))
            q_ew = max(120.0, base * ew_bias * float(rng.uniform(0.92, 1.08)))

            # Fixed-time baseline
            g_ns_fix = wcfg.fixed_ns_green_s
            g_ew_fix = wcfg.cycle_seconds - wcfg.lost_time_s - g_ns_fix
            d_fix = (
                q_ns * _webster_delay_s(q_ns, g_ns_fix, wcfg.cycle_seconds, wcfg.saturation_flow_veh_per_hr)
                + q_ew * _webster_delay_s(q_ew, g_ew_fix, wcfg.cycle_seconds, wcfg.saturation_flow_veh_per_hr)
            ) / (q_ns + q_ew)
            fixed_delays.append(d_fix)

            # Webster adaptive green split driven by predicted flow ratios (with realistic forecast noise)
            pred_ns = q_ns * float(rng.normal(1.0, 0.04))
            pred_ew = q_ew * float(rng.normal(1.0, 0.04))
            y_ns = pred_ns / wcfg.saturation_flow_veh_per_hr
            y_ew = pred_ew / wcfg.saturation_flow_veh_per_hr
            avail_green = wcfg.cycle_seconds - wcfg.lost_time_s
            g_ns_opt = float(
                np.clip(
                    avail_green * (y_ns / max(y_ns + y_ew, 1e-6)),
                    wcfg.min_green_s,
                    wcfg.max_green_s,
                )
            )
            g_ew_opt = avail_green - g_ns_opt
            d_opt = (
                q_ns * _webster_delay_s(q_ns, g_ns_opt, wcfg.cycle_seconds, wcfg.saturation_flow_veh_per_hr)
                + q_ew * _webster_delay_s(q_ew, g_ew_opt, wcfg.cycle_seconds, wcfg.saturation_flow_veh_per_hr)
            ) / (q_ns + q_ew)
            adaptive_delays.append(d_opt)

    mean_fix = float(np.mean(fixed_delays))
    mean_opt = float(np.mean(adaptive_delays))
    reduction_pct = ((mean_fix - mean_opt) / max(mean_fix, 1e-6)) * 100.0
    return {
        "fixed_avg_delay_s": round(mean_fix, 3),
        "adaptive_avg_delay_s": round(mean_opt, 3),
        "delay_reduction_pct": round(reduction_pct, 2),
    }


def simulate_streetlight_dimming(seed: int, config: PlatformConfig) -> dict[str, float]:
    """Compare always-on night streetlights vs traffic-predicted adaptive dimming."""
    scfg = config.phase3.civic.streetlight
    nom_kw = config.verticals.civic.streetlight_params.nominal_power_kw
    rng = np.random.default_rng(seed)

    baseline_kwh = 0.0
    optimized_kwh = 0.0
    for _ in range(scfg.corridor_count):
        for hr in scfg.night_hours:
            flow = _rush_flow(float(hr), config, 1.0) + float(rng.normal(0.0, 1.0))
            baseline_kwh += nom_kw
            if flow < scfg.low_traffic_threshold_veh_per_lane:
                optimized_kwh += nom_kw * scfg.dimmed_power_ratio
            else:
                optimized_kwh += nom_kw

    saved_pct = ((baseline_kwh - optimized_kwh) / max(baseline_kwh, 1e-6)) * 100.0
    return {
        "baseline_kwh_per_night": round(baseline_kwh, 2),
        "optimized_kwh_per_night": round(optimized_kwh, 2),
        "energy_saved_pct": round(saved_pct, 2),
    }


def simulate_water_pump_scheduler(seed: int, config: PlatformConfig) -> dict[str, float]:
    """Schedule reservoir pumping outside peak-tariff hours while keeping tank bounds safe."""
    wpcfg = config.phase3.civic.water_pump
    wp = config.verticals.civic.water_params
    rng = np.random.default_rng(seed)

    # Naive baseline: pumps run proportionally every hour to match demand
    level_base = wpcfg.initial_tank_pct
    level_opt = wpcfg.initial_tank_pct
    base_cost = 0.0
    opt_cost = 0.0
    base_peak_kwh = 0.0
    opt_peak_kwh = 0.0
    base_total_kwh = 0.0
    opt_total_kwh = 0.0

    for hr in range(24):
        is_peak = hr in wpcfg.peak_tariff_hours
        tariff = wpcfg.peak_tariff_inr_per_kwh if is_peak else wpcfg.offpeak_tariff_inr_per_kwh
        demand_lph = wp.nominal_outflow_lpm * 60.0 * (1.25 if is_peak else 0.85) * float(rng.uniform(0.95, 1.05))
        max_pump_lph = wpcfg.pump_flow_lpm * 60.0

        # Baseline: match hourly demand (steady 55% duty cycle all day)
        base_duty = float(np.clip(demand_lph / max_pump_lph, 0.2, 0.9))
        base_kwh = wpcfg.pump_power_kw * base_duty
        base_total_kwh += base_kwh
        base_cost += base_kwh * tariff
        if is_peak:
            base_peak_kwh += base_kwh
        level_base = float(np.clip(level_base + ((base_duty * max_pump_lph - demand_lph) / wp.tank_capacity_liters) * 100.0, 5.0, 99.0))

        # Optimizer: pre-fill off-peak up to max_tank_pct, coast during peak unless below min_tank_pct
        if is_peak and level_opt > wpcfg.min_tank_pct + 4.0:
            opt_duty = 0.0
        elif not is_peak and level_opt < wpcfg.max_tank_pct:
            opt_duty = float(np.clip((demand_lph + 0.12 * wp.tank_capacity_liters) / max_pump_lph, 0.0, 1.0))
        else:
            opt_duty = float(np.clip(demand_lph / max_pump_lph, 0.0, 0.6))

        opt_kwh = wpcfg.pump_power_kw * opt_duty
        opt_total_kwh += opt_kwh
        opt_cost += opt_kwh * tariff
        if is_peak:
            opt_peak_kwh += opt_kwh
        level_opt = float(np.clip(level_opt + ((opt_duty * max_pump_lph - demand_lph) / wp.tank_capacity_liters) * 100.0, 5.0, 99.0))

    peak_saved_pct = ((base_peak_kwh - opt_peak_kwh) / max(base_peak_kwh, 1e-6)) * 100.0
    cost_saved_pct = ((base_cost - opt_cost) / max(base_cost, 1e-6)) * 100.0
    return {
        "baseline_peak_kwh": round(base_peak_kwh, 2),
        "scheduled_peak_kwh": round(opt_peak_kwh, 2),
        "peak_energy_saved_pct": round(peak_saved_pct, 2),
        "tariff_cost_saved_pct": round(cost_saved_pct, 2),
        "baseline_total_kwh": round(base_total_kwh, 2),
        "scheduled_total_kwh": round(opt_total_kwh, 2),
    }


def run_civic_benchmarks(config: PlatformConfig | None = None) -> dict[str, Any]:
    """Run 5-seed civic 15-min queue forecast + Webster + streetlight + water pump benchmarks."""
    cfg = config or load_platform_config()
    seeds = cfg.phase3.seeds
    p3 = cfg.phase3
    dp = cfg.differential_privacy

    fedavg_maes: list[float] = []
    cent_maes: list[float] = []
    local_maes: list[float] = []
    webster_runs: list[dict[str, float]] = []
    light_runs: list[dict[str, float]] = []
    pump_runs: list[dict[str, float]] = []

    for seed in seeds:
        splits = create_civic_forecast_splits(seed=seed, config=cfg)
        c_train = splits["clients_train"]
        c_val = splits["clients_val"]
        g_test = splits["global_test"]
        summaries = splits["client_summaries"]

        # Centralized forecast
        px = np.concatenate([d["X"] for d in c_train.values()], axis=0)
        py = np.concatenate([d["y"] for d in c_train.values()], axis=0)
        cm = ElectricityAnomalyModel(input_dim=CIVIC_FEATURE_DIM, lr=p3.lr, seed=seed, task="regression")
        for _ in range(p3.fl_rounds):
            cm.train_epoch(px, py, batch_size=p3.batch_size)
        cm_m = compute_regression_metrics(g_test["y"] * QUEUE_SCALE_VEHICLES, cm.predict_values(g_test["X"]) * QUEUE_SCALE_VEHICLES)
        cent_maes.append(cm_m["mae"])

        # Local-only forecast
        l_maes = []
        for data in c_train.values():
            lm = ElectricityAnomalyModel(input_dim=CIVIC_FEATURE_DIM, lr=p3.lr, seed=seed, task="regression")
            for _ in range(p3.fl_rounds):
                lm.train_epoch(data["X"], data["y"], batch_size=p3.batch_size)
            m = compute_regression_metrics(g_test["y"] * QUEUE_SCALE_VEHICLES, lm.predict_values(g_test["X"]) * QUEUE_SCALE_VEHICLES)
            l_maes.append(m["mae"])
        local_maes.append(float(np.mean(l_maes)))

        # DP-FedAvg forecast
        clients = [
            DiscomClient(
                client_id=cid,
                region_name=summaries[cid]["region_name"],
                profile_type=summaries[cid]["profile_type"],
                train_data=c_train[cid],
                val_data=c_val[cid],
                input_dim=CIVIC_FEATURE_DIM,
                lr=p3.lr,
                seed=seed,
                task="regression",
            )
            for cid in c_train
        ]
        server = FederatedServer(clients=clients, global_test_data=g_test, input_dim=CIVIC_FEATURE_DIM, seed=seed, task="regression")
        server.run_training_loop(
            total_rounds=p3.fl_rounds,
            local_epochs=p3.local_epochs,
            mu=0.0,
            dp_sigma=p3.regression_dp_sigma,
            l2_clip_norm=p3.regression_clip_norm_C,
        )
        fl_m = compute_regression_metrics(
            g_test["y"] * QUEUE_SCALE_VEHICLES,
            server.global_model.predict_values(g_test["X"]) * QUEUE_SCALE_VEHICLES,
        )
        fedavg_maes.append(fl_m["mae"])

        webster_runs.append(simulate_webster_signal_optimizer(seed, cfg))
        light_runs.append(simulate_streetlight_dimming(seed, cfg))
        pump_runs.append(simulate_water_pump_scheduler(seed, cfg))

    return {
        "is_simulated": True,
        "seeds": seeds,
        "horizon_minutes": cfg.phase3.civic.horizon_minutes,
        "junction_count": len(cfg.verticals.civic.junctions),
        "traffic_queue_forecast_mae_vehicles": {
            "centralized": _mean_std(cent_maes),
            "local_only": _mean_std(local_maes),
            "dp_fedavg": _mean_std(fedavg_maes),
        },
        "adaptive_signal_optimization": {
            "method": "Webster Optimal Green Split (Predicted 15-min Flow)",
            "fixed_avg_delay_s": _mean_std([r["fixed_avg_delay_s"] for r in webster_runs]),
            "adaptive_avg_delay_s": _mean_std([r["adaptive_avg_delay_s"] for r in webster_runs]),
            "delay_reduction_pct": _mean_std([r["delay_reduction_pct"] for r in webster_runs]),
        },
        "resource_optimization": {
            "streetlight_dimming": {
                "baseline_kwh_per_night": _mean_std([r["baseline_kwh_per_night"] for r in light_runs]),
                "optimized_kwh_per_night": _mean_std([r["optimized_kwh_per_night"] for r in light_runs]),
                "energy_saved_pct": _mean_std([r["energy_saved_pct"] for r in light_runs]),
            },
            "water_pump_scheduler": {
                "baseline_peak_kwh": _mean_std([r["baseline_peak_kwh"] for r in pump_runs]),
                "scheduled_peak_kwh": _mean_std([r["scheduled_peak_kwh"] for r in pump_runs]),
                "peak_energy_saved_pct": _mean_std([r["peak_energy_saved_pct"] for r in pump_runs]),
                "tariff_cost_saved_pct": _mean_std([r["tariff_cost_saved_pct"] for r in pump_runs]),
            },
        },
    }
