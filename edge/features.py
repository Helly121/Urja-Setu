"""
Per-Vertical Edge Feature Extraction over Sliding Device Windows.
- Energy: reuses extract_domain_features from src/fl_pipeline/dataset.py (30 dims)
- Industrial: statistical + FFT spectral features from vibration/current/temp/rpm/pf (16 dims)
- Civic: queue/flow/speed/congestion + utility features (12 dims)
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import numpy as np

from sensors.schemas import SensorReading
from src.fl_pipeline.dataset import extract_domain_features


ENERGY_FEATURE_DIM = 30
INDUSTRIAL_FEATURE_DIM = 16
CIVIC_FEATURE_DIM = 12


@dataclass(frozen=True)
class ExtractedFeatures:
    """Output of per-device sliding-window feature extraction."""

    vector: np.ndarray
    window_samples: int
    dropout_fraction: float
    diagnostic_hint: str | None = None


def _pad_or_tail(values: list[float], target_len: int) -> np.ndarray:
    if not values:
        return np.zeros(target_len, dtype=np.float32)
    arr = np.asarray(values[-target_len:], dtype=np.float32)
    if len(arr) < target_len:
        pad_count = target_len - len(arr)
        arr = np.pad(arr, (pad_count, 0), mode="edge")
    return arr


def _linear_slope(values: np.ndarray) -> float:
    if len(values) < 2:
        return 0.0
    x = np.arange(len(values), dtype=np.float32)
    x_mean = float(np.mean(x))
    y_mean = float(np.mean(values))
    denom = float(np.sum((x - x_mean) ** 2))
    if denom <= 1e-9:
        return 0.0
    return float(np.sum((x - x_mean) * (values - y_mean)) / denom)


def extract_energy_features(window: deque[SensorReading], window_size: int = 24) -> ExtractedFeatures:
    """Reuse extract_domain_features from src/fl_pipeline/dataset.py on sliding meter window."""
    loads: list[float] = []
    dropouts = 0
    for r in window:
        raw_val = r.metrics.get("load_kw")
        if raw_val is None or r.quality_flag in ("sensor_dropout", "missing"):
            dropouts += 1
        else:
            loads.append(float(raw_val))

    n = max(1, len(window))
    dropout_frac = dropouts / n
    series = _pad_or_tail(loads, window_size)
    peak = float(np.max(series)) + 1e-6
    normalized = np.clip(series / peak, 0.0, 2.5).astype(np.float32)
    domain_feats = extract_domain_features(normalized)
    vec = np.concatenate([normalized, domain_feats]).astype(np.float32)

    hint = None
    if dropout_frac > 0.2:
        hint = "meter_telemetry_dropout"
    elif float(domain_feats[5]) > 0.25:
        hint = "zero_tamper_pattern"
    elif float(domain_feats[3]) > 1.4:
        hint = "night_reverse_load_shift"
    return ExtractedFeatures(
        vector=vec,
        window_samples=len(window),
        dropout_fraction=dropout_frac,
        diagnostic_hint=hint,
    )


def extract_industrial_features(
    window: deque[SensorReading],
    *,
    nominal_vib: float = 2.0,
    nominal_current: float = 30.0,
    nominal_temp: float = 55.0,
    nominal_rpm: float = 1600.0,
) -> ExtractedFeatures:
    """Extract statistical + FFT spectral features for industrial machinery health."""
    vib_vals: list[float] = []
    kurt_vals: list[float] = []
    curr_vals: list[float] = []
    temp_vals: list[float] = []
    rpm_vals: list[float] = []
    pf_vals: list[float] = []
    dropouts = 0

    for r in window:
        v = r.metrics.get("vibration_rms")
        if v is None or r.quality_flag == "sensor_dropout":
            dropouts += 1
            continue
        vib_vals.append(float(v))
        kurt_vals.append(float(r.metrics.get("vibration_kurtosis") or 3.0))
        curr_vals.append(float(r.metrics.get("motor_current") or nominal_current))
        temp_vals.append(float(r.metrics.get("temperature") or nominal_temp))
        rpm_vals.append(float(r.metrics.get("rpm") or nominal_rpm))
        pf_vals.append(float(r.metrics.get("power_factor") or 0.88))

    n = max(1, len(window))
    dropout_frac = dropouts / n

    if not vib_vals:
        vec = np.zeros(INDUSTRIAL_FEATURE_DIM, dtype=np.float32)
        vec[10] = float(dropout_frac)
        return ExtractedFeatures(
            vector=vec,
            window_samples=len(window),
            dropout_fraction=dropout_frac,
            diagnostic_hint="industrial_sensor_dropout",
        )

    vib_arr = np.asarray(vib_vals, dtype=np.float32)
    kurt_arr = np.asarray(kurt_vals, dtype=np.float32)
    curr_arr = np.asarray(curr_vals, dtype=np.float32)
    temp_arr = np.asarray(temp_vals, dtype=np.float32)
    rpm_arr = np.asarray(rpm_vals, dtype=np.float32)
    pf_arr = np.asarray(pf_vals, dtype=np.float32)

    # Spectral FFT features on detrended vibration series
    vib_detrended = vib_arr - float(np.mean(vib_arr))
    if len(vib_detrended) >= 4:
        fft_mag = np.abs(np.fft.rfft(vib_detrended))
        power = fft_mag**2
        total_power = float(np.sum(power)) + 1e-9
        spectral_energy = float(np.log1p(total_power))
        dom_bin_ratio = float(np.argmax(power)) / max(1.0, float(len(power) - 1))
        half_idx = max(1, len(power) // 2)
        high_freq_ratio = float(np.sum(power[half_idx:]) / total_power)
        probs = power / total_power + 1e-12
        spectral_entropy = float(-np.sum(probs * np.log(probs)) / max(1.0, np.log(len(probs) + 1e-9)))
    else:
        spectral_energy = 0.0
        dom_bin_ratio = 0.0
        high_freq_ratio = 0.0
        spectral_entropy = 0.0

    vib_mean_norm = float(np.mean(vib_arr)) / max(nominal_vib, 1e-3)
    vib_std_norm = float(np.std(vib_arr)) / max(nominal_vib, 1e-3)
    vib_max_norm = float(np.max(vib_arr)) / max(nominal_vib, 1e-3)
    kurt_mean_norm = float(np.mean(kurt_arr)) / 3.0
    curr_mean_norm = float(np.mean(curr_arr)) / max(nominal_current, 1e-3)
    curr_std_norm = float(np.std(curr_arr)) / max(nominal_current, 1e-3)
    temp_mean_norm = float(np.mean(temp_arr)) / max(nominal_temp, 1e-3)
    temp_slope = _linear_slope(temp_arr)
    rpm_mean_norm = float(np.mean(rpm_arr)) / max(nominal_rpm, 1e-3)
    pf_mean = float(np.mean(pf_arr))
    vib_x_temp = vib_mean_norm * temp_mean_norm

    vec = np.array(
        [
            vib_mean_norm,
            vib_std_norm,
            vib_max_norm,
            kurt_mean_norm,
            curr_mean_norm,
            curr_std_norm,
            temp_mean_norm,
            temp_slope,
            rpm_mean_norm,
            pf_mean,
            dropout_frac,
            vib_x_temp,
            spectral_energy,
            dom_bin_ratio,
            high_freq_ratio,
            spectral_entropy,
        ],
        dtype=np.float32,
    )

    hint = None
    if dropout_frac > 0.2:
        hint = "industrial_sensor_dropout"
    elif vib_mean_norm > 1.7 and kurt_mean_norm > 1.4:
        hint = "bearing_wear_or_imbalance"
    elif curr_mean_norm > 1.35 and temp_mean_norm > 1.15:
        hint = "motor_overload_thermal"

    return ExtractedFeatures(
        vector=vec,
        window_samples=len(window),
        dropout_fraction=dropout_frac,
        diagnostic_hint=hint,
    )


def extract_civic_features(
    window: deque[SensorReading],
    *,
    free_flow_speed_kmph: float = 44.0,
    nominal_power_kw: float = 18.5,
    nominal_pressure_bar: float = 3.4,
) -> ExtractedFeatures:
    """Extract queue/flow/speed & utility features from civic device sliding window."""
    veh_vals: list[float] = []
    queue_vals: list[float] = []
    speed_vals: list[float] = []
    power_vals: list[float] = []
    inflow_vals: list[float] = []
    outflow_vals: list[float] = []
    pressure_vals: list[float] = []
    dropouts = 0

    for r in window:
        if r.quality_flag == "sensor_dropout":
            dropouts += 1
            continue
        m = r.metrics
        if "vehicles_per_lane" in m and m["vehicles_per_lane"] is not None:
            veh_vals.append(float(m["vehicles_per_lane"]))
            queue_vals.append(float(m.get("queue_length") or 0.0))
            speed_vals.append(float(m.get("avg_speed_kmph") or free_flow_speed_kmph))
        elif "power_draw_kw" in m and m["power_draw_kw"] is not None:
            power_vals.append(float(m["power_draw_kw"]))
        elif "outflow_lpm" in m and m["outflow_lpm"] is not None:
            inflow_vals.append(float(m.get("inflow_lpm") or 0.0))
            outflow_vals.append(float(m["outflow_lpm"]))
            pressure_vals.append(float(m.get("line_pressure_bar") or nominal_pressure_bar))

    n = max(1, len(window))
    dropout_frac = dropouts / n

    veh_arr = np.asarray(veh_vals, dtype=np.float32) if veh_vals else np.zeros(1, dtype=np.float32)
    q_arr = np.asarray(queue_vals, dtype=np.float32) if queue_vals else np.zeros(1, dtype=np.float32)
    spd_arr = (
        np.asarray(speed_vals, dtype=np.float32)
        if speed_vals
        else np.full(1, free_flow_speed_kmph, dtype=np.float32)
    )

    veh_mean = float(np.mean(veh_arr)) / 50.0
    veh_std = float(np.std(veh_arr)) / 50.0
    q_mean = float(np.mean(q_arr)) / 40.0
    q_max = float(np.max(q_arr)) / 40.0
    q_slope = _linear_slope(q_arr) / 10.0
    spd_mean = float(np.mean(spd_arr)) / max(free_flow_speed_kmph, 1.0)
    spd_min = float(np.min(spd_arr)) / max(free_flow_speed_kmph, 1.0)
    congestion_idx = float(np.mean(q_arr)) / max(float(np.mean(spd_arr)), 1.0)

    power_ratio = (float(np.mean(power_vals)) / max(nominal_power_kw, 1.0)) if power_vals else 1.0
    flow_imbalance = (
        (float(np.mean(outflow_vals)) - float(np.mean(inflow_vals))) / 400.0
        if outflow_vals and inflow_vals
        else 0.0
    )
    pressure_ratio = (
        float(np.mean(pressure_vals)) / max(nominal_pressure_bar, 0.1)
        if pressure_vals
        else 1.0
    )

    vec = np.array(
        [
            veh_mean,
            veh_std,
            q_mean,
            q_max,
            q_slope,
            spd_mean,
            spd_min,
            congestion_idx,
            power_ratio,
            flow_imbalance,
            pressure_ratio,
            dropout_frac,
        ],
        dtype=np.float32,
    )

    hint = None
    if dropout_frac > 0.2:
        hint = "civic_sensor_dropout"
    elif speed_vals and spd_min < 0.28 and q_max > 0.8:
        hint = "traffic_incident_or_gridlock"
    elif flow_imbalance > 0.35 and pressure_ratio < 0.75:
        hint = "water_distribution_leak"

    return ExtractedFeatures(
        vector=vec,
        window_samples=len(window),
        dropout_fraction=dropout_frac,
        diagnostic_hint=hint,
    )
