"""Shared Industrial 13-feature contract and vibration-block calculations."""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np


INDUSTRIAL_RAW_METADATA_KEY = "industrial_raw_v2"
INDUSTRIAL_SAMPLE_COUNT = 1024
INDUSTRIAL_SAMPLE_RATE_HZ = 1000
INDUSTRIAL_COUNTS_PER_G = 8192
INDUSTRIAL_SPECTRAL_LOW_HZ = 5.0
INDUSTRIAL_SPECTRAL_HIGH_HZ = 150.0
INDUSTRIAL_HIGH_BAND_LOW_HZ = 75.0
INDUSTRIAL_NOMINAL_VIBRATION_G = 2.0
INDUSTRIAL_NOMINAL_TEMPERATURE_C = 55.0
INDUSTRIAL_NOMINAL_RPM = 1600.0


@dataclass(frozen=True)
class IndustrialFeatureDefinition:
    """Human-readable semantics for one position in the Industrial model vector."""

    name: str
    meaning: str
    unit: str
    normalization: str
    calculation: str


INDUSTRIAL_FEATURE_CONTRACT: tuple[IndustrialFeatureDefinition, ...] = (
    IndustrialFeatureDefinition(
        "vib_mean_norm",
        "Window mean of block three-axis AC RMS acceleration.",
        "dimensionless (input in g)",
        "divide by 2.0 g",
        "mean(sqrt(mean_n(sum_xyz(centered_g**2)))) / 2.0",
    ),
    IndustrialFeatureDefinition(
        "vib_std_norm",
        "Window mean of block pooled per-axis AC standard deviation.",
        "dimensionless (input in g)",
        "divide by 2.0 g",
        "mean(sqrt(mean_xyz(mean_n(centered_g**2)))) / 2.0",
    ),
    IndustrialFeatureDefinition(
        "vib_max_norm",
        "Largest centered XYZ vector peak in the window.",
        "dimensionless (input in g)",
        "divide by 2.0 g",
        "max_blocks(max_n(sqrt(sum_xyz(centered_g**2)))) / 2.0",
    ),
    IndustrialFeatureDefinition(
        "kurt_mean_norm",
        "Mean block/axis population Pearson kurtosis, excluding zero-variance axes.",
        "dimensionless",
        "divide by Gaussian Pearson kurtosis 3.0",
        "mean(mean_axis(mean_n(x**4) / mean_n(x**2)**2)) / 3.0",
    ),
    IndustrialFeatureDefinition(
        "temp_mean_norm",
        "Mean of valid DS18B20 temperature measurements.",
        "dimensionless (input in degC)",
        "divide by 55.0 degC",
        "mean(valid_temperature_degC) / 55.0",
    ),
    IndustrialFeatureDefinition(
        "temp_slope",
        "Least-squares trend over reconstructed estimated measurement timestamps, "
        "affected by queue, broker, and network latency.",
        "degC/second",
        "none",
        "OLS(valid_temperature_degC, elapsed_measurement_time_seconds)",
    ),
    IndustrialFeatureDefinition(
        "rpm_mean_norm",
        "Mean of valid tachometer RPM measurements.",
        "dimensionless (input in RPM)",
        "divide by 1600 RPM",
        "mean(valid_rpm) / 1600.0",
    ),
    IndustrialFeatureDefinition(
        "dropout_frac",
        "Fraction of expected blocks with a sensor/statistic dropout or missing block.",
        "fraction [0, 1]",
        "dropouts / (received_blocks + sequence_gap_blocks)",
        "invalid_received_blocks + sequence_gap_blocks, divided by expected blocks",
    ),
    IndustrialFeatureDefinition(
        "vib_x_temp",
        "Interaction of normalized vibration RMS and normalized temperature.",
        "dimensionless",
        "product of features 1 and 5",
        "vib_mean_norm * temp_mean_norm",
    ),
    IndustrialFeatureDefinition(
        "spectral_energy",
        "Log-scaled three-axis mean-square acceleration in the 5-150 Hz band.",
        "dimensionless (input energy in g^2)",
        "divide band mean-square by (2.0 g)^2 before log1p",
        "log1p(band_mean_square_g2 / 4.0)",
    ),
    IndustrialFeatureDefinition(
        "dom_bin_ratio",
        "Dominant frequency within the 5-150 Hz band.",
        "fraction [0, 1]",
        "divide dominant frequency by 150 Hz",
        "dominant_frequency_hz / 150.0",
    ),
    IndustrialFeatureDefinition(
        "high_freq_ratio",
        "Fraction of 5-150 Hz acceleration power in the upper 75-150 Hz band.",
        "fraction [0, 1]",
        "divide 75-150 Hz power by 5-150 Hz power",
        "power_75_150_hz / power_5_150_hz",
    ),
    IndustrialFeatureDefinition(
        "spectral_entropy",
        "Normalized Shannon entropy of the 5-150 Hz three-axis power distribution.",
        "fraction [0, 1]",
        "divide Shannon entropy by log(number of in-band bins)",
        "-sum(p * log(p)) / log(in_band_bin_count)",
    ),
)

INDUSTRIAL_FEATURE_SCHEMA: tuple[str, ...] = tuple(
    definition.name for definition in INDUSTRIAL_FEATURE_CONTRACT
)
INDUSTRIAL_FEATURE_DIM = len(INDUSTRIAL_FEATURE_SCHEMA)


@dataclass(frozen=True)
class IndustrialVibrationBlock:
    """Physical features calculated from one complete XYZ accelerometer block."""

    rms_g: float
    std_g: float
    peak_g: float
    pearson_kurtosis: float | None
    spectral_energy: float
    dominant_bin_ratio: float
    high_frequency_ratio: float
    spectral_entropy: float


def calculate_industrial_vibration_block(samples_g: np.ndarray) -> IndustrialVibrationBlock:
    """Calculate the shared block metrics from an N-by-3 array of acceleration in g."""
    if samples_g.ndim != 2 or samples_g.shape[1] != 3 or samples_g.shape[0] < 2:
        raise ValueError("Industrial vibration block must be an N-by-3 array")
    if not np.isfinite(samples_g).all():
        raise ValueError("Industrial vibration samples must all be finite")

    centered = samples_g - np.mean(samples_g, axis=0)
    axis_variances = np.mean(centered**2, axis=0)
    rms_g = float(np.sqrt(np.mean(np.sum(centered**2, axis=1))))
    std_g = float(np.sqrt(np.mean(axis_variances)))
    peak_g = float(np.max(np.linalg.norm(centered, axis=1)))

    axis_kurtosis = [
        float(np.mean(centered[:, axis] ** 4) / (variance**2))
        for axis, variance in enumerate(axis_variances)
        if variance > np.finfo(np.float64).eps
    ]
    pearson_kurtosis = float(np.mean(axis_kurtosis)) if axis_kurtosis else None

    sample_count = samples_g.shape[0]
    window = np.hanning(sample_count)
    window_energy = float(np.sum(window**2))
    spectrum = np.fft.rfft(centered * window[:, None], axis=0)
    power = np.sum(np.abs(spectrum) ** 2, axis=1)
    one_sided_power = power.copy()
    if sample_count % 2 == 0:
        one_sided_power[1:-1] *= 2.0
    else:
        one_sided_power[1:] *= 2.0

    frequencies = np.fft.rfftfreq(
        sample_count,
        d=1.0 / INDUSTRIAL_SAMPLE_RATE_HZ,
    )
    band_mask = (
        (frequencies >= INDUSTRIAL_SPECTRAL_LOW_HZ)
        & (frequencies <= INDUSTRIAL_SPECTRAL_HIGH_HZ)
    )
    high_band_mask = (
        band_mask & (frequencies >= INDUSTRIAL_HIGH_BAND_LOW_HZ)
    )
    band_power = one_sided_power[band_mask]
    band_power_sum = float(np.sum(band_power))
    band_mean_square_g2 = band_power_sum / (
        sample_count * max(window_energy, np.finfo(np.float64).eps)
    )
    spectral_energy = math.log1p(
        band_mean_square_g2 / (INDUSTRIAL_NOMINAL_VIBRATION_G**2)
    )

    if band_power_sum <= np.finfo(np.float64).eps:
        dominant_bin_ratio = 0.0
        high_frequency_ratio = 0.0
        spectral_entropy = 0.0
    else:
        band_frequencies = frequencies[band_mask]
        dominant_frequency = float(band_frequencies[int(np.argmax(band_power))])
        dominant_bin_ratio = dominant_frequency / INDUSTRIAL_SPECTRAL_HIGH_HZ
        high_frequency_ratio = float(
            np.sum(one_sided_power[high_band_mask]) / band_power_sum
        )
        probabilities = band_power / band_power_sum
        nonzero_probabilities = probabilities[probabilities > 0.0]
        entropy = float(
            -np.sum(nonzero_probabilities * np.log(nonzero_probabilities))
        )
        spectral_entropy = entropy / math.log(len(band_power))

    return IndustrialVibrationBlock(
        rms_g=rms_g,
        std_g=std_g,
        peak_g=peak_g,
        pearson_kurtosis=pearson_kurtosis,
        spectral_energy=spectral_energy,
        dominant_bin_ratio=dominant_bin_ratio,
        high_frequency_ratio=high_frequency_ratio,
        spectral_entropy=spectral_entropy,
    )
