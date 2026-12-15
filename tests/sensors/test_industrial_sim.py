"""Unit tests for sensors/industrial.py."""

from datetime import datetime, timezone

from sensors.control import FaultRegistry
from sensors.industrial import IndustrialSimulator
from sensors.schemas import FaultInjectionRequest


REQUIRED_METRICS = {
    "vibration_rms",
    "vibration_kurtosis",
    "motor_current",
    "temperature",
    "rpm",
    "power_factor",
}


def test_industrial_simulator_deterministic_and_hidden_rul() -> None:
    ts = datetime(2026, 1, 1, 8, 0, 0, tzinfo=timezone.utc)
    sim_a = IndustrialSimulator(seed=7)
    sim_b = IndustrialSimulator(seed=7)

    init_rul = sim_a.get_hidden_rul("MTR-TEX-01")
    out_a = sim_a.step(0.0, 3600.0, ts=ts, fault_clock_s=0.0)
    out_b = sim_b.step(0.0, 3600.0, ts=ts, fault_clock_s=0.0)

    assert len(out_a) == 9  # 3 factories * 3 devices
    assert [r.model_dump() for r in out_a] == [r.model_dump() for r in out_b]
    assert REQUIRED_METRICS.issubset(out_a[0].metrics.keys())
    assert "true_rul_hours" not in out_a[0].metrics
    assert sim_a.get_hidden_rul("MTR-TEX-01") < init_rul


def test_industrial_faults_and_dropout() -> None:
    ts = datetime(2026, 1, 1, 8, 0, 0, tzinfo=timezone.utc)
    reg_clean = FaultRegistry()
    reg_wear = FaultRegistry()
    reg_drop = FaultRegistry()

    reg_wear.inject(
        FaultInjectionRequest(
            vertical="industrial",
            node_id="IND-AMR-TEX01",
            device_id="MTR-TEX-01",
            fault="bearing_wear",
            duration=7200.0,
        ),
        now_s=0.0,
    )
    reg_drop.inject(
        FaultInjectionRequest(
            vertical="industrial",
            node_id="IND-AMR-TEX01",
            device_id="MTR-TEX-01",
            fault="sensor_dropout",
            duration=120.0,
        ),
        now_s=0.0,
    )

    sim_clean = IndustrialSimulator(fault_registry=reg_clean, seed=42)
    sim_wear = IndustrialSimulator(fault_registry=reg_wear, seed=42)
    sim_drop = IndustrialSimulator(fault_registry=reg_drop, seed=42)

    clean_out = {r.device_id: r for r in sim_clean.step(0.0, 3600.0, ts=ts, fault_clock_s=10.0)}
    wear_out = {r.device_id: r for r in sim_wear.step(0.0, 3600.0, ts=ts, fault_clock_s=10.0)}
    drop_out = {r.device_id: r for r in sim_drop.step(0.0, 60.0, ts=ts, fault_clock_s=10.0)}

    assert wear_out["MTR-TEX-01"].quality_flag == "fault_injected"
    assert (
        wear_out["MTR-TEX-01"].metrics["vibration_rms"]
        > clean_out["MTR-TEX-01"].metrics["vibration_rms"]  # type: ignore[operator]
    )
    assert sim_wear.get_hidden_rul("MTR-TEX-01") < sim_clean.get_hidden_rul("MTR-TEX-01")

    assert drop_out["MTR-TEX-01"].quality_flag == "sensor_dropout"
    assert drop_out["MTR-TEX-01"].metrics["vibration_rms"] is None
