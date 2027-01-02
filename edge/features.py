"""
Per-Vertical Edge Feature Extraction over Sliding Device Windows.
- Energy: reuses extract_domain_features from src/fl_pipeline/dataset.py (30 dims)
- Industrial: statistical + FFT spectral features from vibration/temp/rpm (13 dims)
- Civic: queue/flow/speed/congestion + utility features (12 dims)
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import numpy as np

from .industrial_contract import (
    INDUSTRIAL_FEATURE_DIM,
    INDUSTRIAL_NOMINAL_RPM,
    INDUSTRIAL_NOMINAL_TEMPERATURE_C,
    INDUSTRIAL_NOMINAL_VIBRATION_G,
    INDUSTRIAL_RAW_METADATA_KEY,
)
from sensors.schemas import SensorReading

from src.fl_pipeline.dataset import extract_domain_features


ENERGY_FEATURE_DIM = 30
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


def _linear_slope_seconds(values: list[float], timestamps_s: list[float]) -> float:
    if len(values) < 2 or len(values) != len(timestamps_s):
        return 0.0
    x = np.asarray(timestamps_s, dtype=np.float64)
    y = np.asarray(values, dtype=np.float64)
    x -= x[0]
    x_mean = float(np.mean(x))
    y_mean = float(np.mean(y))
    denom = float(np.sum((x - x_mean) ** 2))
    if denom <= 1e-12:
        return 0.0
    return float(np.sum((x - x_mean) * (y - y_mean)) / denom)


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
) -> ExtractedFeatures:
    """Extract the hardware contract from a window of decoded raw-v2 blocks."""
    if not window:
        return ExtractedFeatures(
            vector=np.zeros(INDUSTRIAL_FEATURE_DIM, dtype=np.float32),
            window_samples=0,
            dropout_fraction=0.0,
        )

    raw_metadata_by_reading: list[dict[str, object]] = []
    for reading in window:
        raw_metadata = reading.metadata.get(INDUSTRIAL_RAW_METADATA_KEY)
        if (
            reading.vertical != "industrial"
            or reading.is_simulated
            or not isinstance(raw_metadata, dict)
        ):
            raise ValueError(
                "Hardware Industrial features require decoded raw-v2 waveform blocks"
            )
        raw_metadata_by_reading.append(raw_metadata)

    vibration_rms: list[float] = []
    vibration_std: list[float] = []
    vibration_peak: list[float] = []
    kurtosis_values: list[float] = []
    spectral_values: list[tuple[float, float, float, float]] = []
    temperatures: list[float] = []
    estimated_temperature_times_s: list[float] = []
    rpms: list[float] = []
    invalid_blocks = 0
    sequence_gaps = 0

    for reading, raw_metadata in zip(window, raw_metadata_by_reading):
        metrics = reading.metrics
        gap_before = raw_metadata.get("sequence_gap_before", 0)
        if type(gap_before) is not int or gap_before < 0:
            gap_before = 0
        sequence_gaps += gap_before

        vibration_metrics = (
            metrics.get("vibration_rms"),
            metrics.get("vibration_std"),
            metrics.get("vibration_max"),
            metrics.get("vibration_spectral_energy"),
            metrics.get("vibration_dominant_bin_ratio"),
            metrics.get("vibration_high_frequency_ratio"),
            metrics.get("vibration_spectral_entropy"),
        )
        vibration_valid = all(value is not None for value in vibration_metrics)
        kurtosis = metrics.get("vibration_kurtosis")
        temperature = metrics.get("temperature")
        rpm = metrics.get("rpm")
        temperature_valid = (
            raw_metadata.get("temperature_valid") is True
            and temperature is not None
        )
        rpm_valid = raw_metadata.get("rpm_valid") is True and rpm is not None

        block_invalid = (
            not vibration_valid
            or kurtosis is None
            or not temperature_valid
            or not rpm_valid
            or reading.quality_flag == "missing"
        )
        invalid_blocks += int(block_invalid)

        if vibration_valid:
            vibration_rms.append(float(vibration_metrics[0]))
            vibration_std.append(float(vibration_metrics[1]))
            vibration_peak.append(float(vibration_metrics[2]))
            spectral_values.append(
                (
                    float(vibration_metrics[3]),
                    float(vibration_metrics[4]),
                    float(vibration_metrics[5]),
                    float(vibration_metrics[6]),
                )
            )
        if kurtosis is not None:
            kurtosis_values.append(float(kurtosis))

        if temperature_valid:
            temperatures.append(float(temperature))
            age_ms = raw_metadata.get("temperature_age_ms")
            age_s = age_ms / 1000.0 if type(age_ms) is int and age_ms >= 0 else 0.0
            estimated_temperature_times_s.append(reading.ts.timestamp() - age_s)
        if rpm_valid:
            rpms.append(float(rpm))

    expected_blocks = len(window) + sequence_gaps
    dropout_frac = (
        min(1.0, (invalid_blocks + sequence_gaps) / expected_blocks)
        if expected_blocks
        else 0.0
    )
    if vibration_rms:
        vib_mean_norm = float(np.mean(vibration_rms)) / INDUSTRIAL_NOMINAL_VIBRATION_G
        vib_std_norm = float(np.mean(vibration_std)) / INDUSTRIAL_NOMINAL_VIBRATION_G
        vib_max_norm = float(np.max(vibration_peak)) / INDUSTRIAL_NOMINAL_VIBRATION_G
    else:
        vib_mean_norm = vib_std_norm = vib_max_norm = 0.0

    kurt_mean_norm = (
        float(np.mean(kurtosis_values)) / 3.0 if kurtosis_values else 0.0
    )
    temp_mean_norm = (
        float(np.mean(temperatures)) / INDUSTRIAL_NOMINAL_TEMPERATURE_C
        if temperatures
        else 0.0
    )
    temp_slope = _linear_slope_seconds(
        temperatures, estimated_temperature_times_s
    )
    rpm_mean_norm = (
        float(np.mean(rpms)) / INDUSTRIAL_NOMINAL_RPM if rpms else 0.0
    )
    vib_x_temp = vib_mean_norm * temp_mean_norm
    if spectral_values:
        spectral_energy, dom_bin_ratio, high_freq_ratio, spectral_entropy = (
            float(value)
            for value in np.mean(np.asarray(spectral_values, dtype=np.float64), axis=0)
        )
    else:
        spectral_energy = dom_bin_ratio = high_freq_ratio = spectral_entropy = 0.0

    vector = np.asarray(
        [
            vib_mean_norm,
            vib_std_norm,
            vib_max_norm,
            kurt_mean_norm,
            temp_mean_norm,
            temp_slope,
            rpm_mean_norm,
            dropout_frac,
            vib_x_temp,
            spectral_energy,
            dom_bin_ratio,
            high_freq_ratio,
            spectral_entropy,
        ],
        dtype=np.float32,
    )
    diagnostic_hint = (
        "industrial_sensor_dropout"
        if dropout_frac > 0.2
        else "bearing_wear_or_imbalance"
        if vib_mean_norm > 1.7 and kurt_mean_norm > 1.4
        else "motor_overheating"
        if temp_mean_norm > 1.15
        else None
    )
    return ExtractedFeatures(
        vector=vector,
        window_samples=len(window),
        dropout_fraction=dropout_frac,
        diagnostic_hint=diagnostic_hint,
    )


def extract_simulated_industrial_features(
    window: deque[SensorReading],
) -> ExtractedFeatures:
    """Create simulation-only features from synthetic scalar sensor readings.

    These vectors are not compatible with the hardware waveform training contract.
    """
    if any(not reading.is_simulated for reading in window):
        raise ValueError("Simulation-only Industrial features require simulated readings")

    vibration: list[float] = []
    kurtosis: list[float] = []
    temperatures: list[float] = []
    temperature_times_s: list[float] = []
    rpms: list[float] = []
    dropouts = 0

    for reading in window:
        metrics = reading.metrics
        vibration_value = metrics.get("vibration_rms")
        temperature = metrics.get("temperature")
        rpm = metrics.get("rpm")
        kurtosis_value = metrics.get("vibration_kurtosis")
        missing = (
            vibration_value is None
            or temperature is None
            or rpm is None
            or kurtosis_value is None
            or reading.quality_flag in ("sensor_dropout", "missing")
        )
        dropouts += int(missing)
        if vibration_value is not None:
            vibration.append(float(vibration_value))
        if kurtosis_value is not None:
            kurtosis.append(float(kurtosis_value))
        if temperature is not None:
            temperatures.append(float(temperature))
            temperature_times_s.append(reading.ts.timestamp())
        if rpm is not None:
            rpms.append(float(rpm))

    dropout_frac = dropouts / max(1, len(window))
    vibration_array = np.asarray(vibration, dtype=np.float32)
    if len(vibration_array) >= 4:
        centered = vibration_array - float(np.mean(vibration_array))
        power = np.abs(np.fft.rfft(centered)) ** 2
        total_power = float(np.sum(power))
        spectral_energy = float(np.log1p(total_power))
        dom_bin_ratio = float(np.argmax(power)) / max(1, len(power) - 1)
        high_index = max(1, len(power) // 2)
        high_freq_ratio = float(np.sum(power[high_index:]) / max(total_power, 1e-12))
        probabilities = power / max(total_power, 1e-12)
        nonzero = probabilities[probabilities > 0]
        spectral_entropy = (
            float(-np.sum(nonzero * np.log(nonzero)) / np.log(len(power)))
            if len(power) > 1
            else 0.0
        )
    else:
        spectral_energy = dom_bin_ratio = high_freq_ratio = spectral_entropy = 0.0

    vib_mean_norm = (
        float(np.mean(vibration_array)) / INDUSTRIAL_NOMINAL_VIBRATION_G
        if len(vibration_array)
        else 0.0
    )
    vib_std_norm = (
        float(np.std(vibration_array)) / INDUSTRIAL_NOMINAL_VIBRATION_G
        if len(vibration_array)
        else 0.0
    )
    vib_max_norm = (
        float(np.max(vibration_array)) / INDUSTRIAL_NOMINAL_VIBRATION_G
        if len(vibration_array)
        else 0.0
    )
    kurt_mean_norm = float(np.mean(kurtosis)) / 3.0 if kurtosis else 0.0
    temp_mean_norm = (
        float(np.mean(temperatures)) / INDUSTRIAL_NOMINAL_TEMPERATURE_C
        if temperatures
        else 0.0
    )
    temp_slope = _linear_slope_seconds(temperatures, temperature_times_s)
    rpm_mean_norm = (
        float(np.mean(rpms)) / INDUSTRIAL_NOMINAL_RPM if rpms else 0.0
    )
    vector = np.asarray(
        [
            vib_mean_norm,
            vib_std_norm,
            vib_max_norm,
            kurt_mean_norm,
            temp_mean_norm,
            temp_slope,
            rpm_mean_norm,
            dropout_frac,
            vib_mean_norm * temp_mean_norm,
            spectral_energy,
            dom_bin_ratio,
            high_freq_ratio,
            spectral_entropy,
        ],
        dtype=np.float32,
    )
    return ExtractedFeatures(
        vector=vector,
        window_samples=len(window),
        dropout_fraction=dropout_frac,
        diagnostic_hint=(
            "industrial_sensor_dropout" if dropout_frac > 0.2 else None
        ),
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
