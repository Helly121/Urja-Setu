"""Unit tests for sensors/civic.py."""

from datetime import datetime, timezone

from sensors.civic import CivicSimulator
from sensors.control import FaultRegistry
from sensors.schemas import FaultInjectionRequest


def test_civic_simulator_rush_hour_and_determinism() -> None:
    sim_a = CivicSimulator(seed=42)
    sim_b = CivicSimulator(seed=42)

    ts_night = datetime(2026, 1, 1, 3, 0, 0, tzinfo=timezone.utc)
    ts_rush = datetime(2026, 1, 1, 18, 30, 0, tzinfo=timezone.utc)

    night_a = sim_a.step(3 * 3600.0, 60.0, ts=ts_night, fault_clock_s=0.0)
    night_b = sim_b.step(3 * 3600.0, 60.0, ts=ts_night, fault_clock_s=0.0)
    assert len(night_a) == 12  # 8 junctions + 2 streetlights + 2 water tanks
    assert [r.model_dump() for r in night_a] == [r.model_dump() for r in night_b]

    rush_a = sim_a.step(18.5 * 3600.0, 60.0, ts=ts_rush, fault_clock_s=60.0)
    night_raj = next(r for r in night_a if r.device_id == "JNC-RAJKAMAL")
    rush_raj = next(r for r in rush_a if r.device_id == "JNC-RAJKAMAL")
    assert rush_raj.metrics["vehicles_per_lane"] > night_raj.metrics["vehicles_per_lane"]  # type: ignore[operator]
    assert rush_raj.metadata["locality"] == "Rajkamal Chowk"


def test_civic_fault_injection_traffic_and_water() -> None:
    ts = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
    reg_clean = FaultRegistry()
    reg_fault = FaultRegistry()
    reg_fault.inject(
        FaultInjectionRequest(
            vertical="civic",
            node_id="CIV-AMR-CITY01",
            device_id="JNC-IRWIN",
            fault="accident",
            duration=120.0,
        ),
        now_s=0.0,
    )
    reg_fault.inject(
        FaultInjectionRequest(
            vertical="civic",
            node_id="CIV-AMR-CITY01",
            device_id="WTR-WADALI-01",
            fault="water_leak",
            duration=120.0,
        ),
        now_s=0.0,
    )

    sim_clean = CivicSimulator(fault_registry=reg_clean, seed=42)
    sim_fault = CivicSimulator(fault_registry=reg_fault, seed=42)

    clean_map = {r.device_id: r for r in sim_clean.step(10 * 3600.0, 60.0, ts=ts, fault_clock_s=10.0)}
    fault_map = {r.device_id: r for r in sim_fault.step(10 * 3600.0, 60.0, ts=ts, fault_clock_s=10.0)}

    assert fault_map["JNC-IRWIN"].quality_flag == "fault_injected"
    assert fault_map["JNC-IRWIN"].metrics["avg_speed_kmph"] < clean_map["JNC-IRWIN"].metrics["avg_speed_kmph"]  # type: ignore[operator]
    assert fault_map["JNC-IRWIN"].metrics["queue_length"] > clean_map["JNC-IRWIN"].metrics["queue_length"]  # type: ignore[operator]

    assert fault_map["WTR-WADALI-01"].quality_flag == "fault_injected"
    assert fault_map["WTR-WADALI-01"].metrics["outflow_lpm"] > clean_map["WTR-WADALI-01"].metrics["outflow_lpm"]  # type: ignore[operator]
    assert fault_map["WTR-WADALI-01"].metrics["line_pressure_bar"] < clean_map["WTR-WADALI-01"].metrics["line_pressure_bar"]  # type: ignore[operator]
