"""Unit tests for edge/features.py across energy, industrial, and civic verticals."""

from collections import deque
from datetime import datetime, timezone
import numpy as np

from edge.features import (
    CIVIC_FEATURE_DIM,
    ENERGY_FEATURE_DIM,
    INDUSTRIAL_FEATURE_DIM,
    extract_civic_features,
    extract_energy_features,
    extract_industrial_features,
    extract_simulated_industrial_features,
)
from edge.industrial_contract import INDUSTRIAL_FEATURE_CONTRACT, INDUSTRIAL_FEATURE_SCHEMA
from sensors.civic import CivicSimulator
from sensors.control import FaultRegistry
from sensors.energy import EnergySimulator
from sensors.industrial import IndustrialSimulator
from sensors.schemas import FaultInjectionRequest, SensorReading


def test_energy_features_reuse_domain_features() -> None:
    sim = EnergySimulator(seed=42)
    win: deque = deque(maxlen=24)
    for h in range(10):
        readings = sim.step(h * 3600.0, 60.0, ts=datetime(2026, 1, 1, h, 0, tzinfo=timezone.utc))
        win.append(next(r for r in readings if r.device_id == "MTR-NR-001"))

    feats = extract_energy_features(win, window_size=24)
    assert feats.vector.shape == (ENERGY_FEATURE_DIM,)
    assert feats.window_samples == 10
    assert feats.dropout_fraction == 0.0


def test_industrial_statistical_and_spectral_features() -> None:
    reg = FaultRegistry()
    sim = IndustrialSimulator(fault_registry=reg, seed=42)
    win: deque = deque(maxlen=16)

    for step in range(8):
        for r in sim.step(step * 60.0, 60.0, fault_clock_s=step * 60.0):
            if r.device_id == "MTR-TEX-01":
                win.append(r)
    clean_feats = extract_simulated_industrial_features(win)
    assert clean_feats.vector.shape == (INDUSTRIAL_FEATURE_DIM,)

    reg.inject(
        FaultInjectionRequest(
            vertical="industrial",
            node_id="IND-AMR-TEX01",
            device_id="MTR-TEX-01",
            fault="bearing_wear",
            duration=1800.0,
        ),
        now_s=500.0,
    )
    for step in range(9, 17):
        t_s = step * 60.0
        for r in sim.step(t_s, 60.0, fault_clock_s=t_s):
            if r.device_id == "MTR-TEX-01":
                win.append(r)
    fault_feats = extract_simulated_industrial_features(win)
    # Vibration mean & kurtosis features increase under bearing_wear
    assert fault_feats.vector[0] > clean_feats.vector[0]
    assert fault_feats.vector[3] > clean_feats.vector[3]


def test_industrial_scalar_readings_are_simulation_only() -> None:
    reading = SensorReading(
        node_id="IND-TEST",
        vertical="industrial",
        device_id="MTR-TEST",
        metrics={
            "vibration_rms": 2.0,
            "vibration_kurtosis": 3.0,
            "temperature": 55.0,
            "rpm": 1600.0,
        },
        quality_flag="ok",
    )

    features = extract_simulated_industrial_features(deque([reading]))

    assert features.vector.shape == (INDUSTRIAL_FEATURE_DIM,) == (13,)
    with np.testing.assert_raises_regex(
        ValueError, "decoded raw-v2 waveform blocks"
    ):
        extract_industrial_features(deque([reading]))


def test_industrial_contract_defines_all_registered_features() -> None:
    assert tuple(definition.name for definition in INDUSTRIAL_FEATURE_CONTRACT) == (
        INDUSTRIAL_FEATURE_SCHEMA
    )
    assert len(INDUSTRIAL_FEATURE_CONTRACT) == INDUSTRIAL_FEATURE_DIM == 13
    assert INDUSTRIAL_FEATURE_SCHEMA[5] == "temp_slope"
    assert INDUSTRIAL_FEATURE_CONTRACT[5].unit == "degC/second"


def test_civic_queue_and_flow_features() -> None:
    reg = FaultRegistry()
    sim = CivicSimulator(fault_registry=reg, seed=42)
    win: deque = deque(maxlen=12)
    reg.inject(
        FaultInjectionRequest(
            vertical="civic",
            node_id=sim.node_id,
            device_id="JNC-RAJKAMAL",
            fault="accident",
            duration=1800.0,
        ),
        now_s=0.0,
    )
    for step in range(6):
        t_s = 10 * 3600.0 + step * 60.0
        for r in sim.step(t_s, 60.0, fault_clock_s=10.0):
            if r.device_id == "JNC-RAJKAMAL":
                win.append(r)

    feats = extract_civic_features(win)
    assert feats.vector.shape == (CIVIC_FEATURE_DIM,)
    assert feats.diagnostic_hint == "traffic_incident_or_gridlock"
