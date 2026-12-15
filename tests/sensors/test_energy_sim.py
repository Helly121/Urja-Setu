"""Unit tests for sensors/energy.py."""

from datetime import datetime, timezone

from sensors.control import FaultRegistry
from sensors.energy import EnergySimulator
from sensors.schemas import FaultInjectionRequest


def test_energy_simulator_deterministic_seed() -> None:
    ts = datetime(2026, 1, 1, 20, 0, 0, tzinfo=timezone.utc)
    sim_a = EnergySimulator(seed=42)
    sim_b = EnergySimulator(seed=42)

    out_a = sim_a.step(20 * 3600.0, 60.0, ts=ts, fault_clock_s=0.0)
    out_b = sim_b.step(20 * 3600.0, 60.0, ts=ts, fault_clock_s=0.0)

    assert len(out_a) == 20  # 5 regions * 4 meters_per_node
    assert [r.model_dump() for r in out_a] == [r.model_dump() for r in out_b]
    assert {r.node_id for r in out_a} == {"NR", "WR", "SR", "ER", "NER"}
    assert all(r.is_simulated for r in out_a)


def test_energy_fault_injection_changes_metrics() -> None:
    ts = datetime(2026, 1, 1, 20, 0, 0, tzinfo=timezone.utc)
    reg_clean = FaultRegistry()
    reg_fault = FaultRegistry()
    reg_fault.inject(
        FaultInjectionRequest(
            vertical="energy",
            node_id="NR",
            device_id="MTR-NR-001",
            fault="bypass",
            duration=120.0,
        ),
        now_s=0.0,
    )

    sim_clean = EnergySimulator(fault_registry=reg_clean, seed=42)
    sim_fault = EnergySimulator(fault_registry=reg_fault, seed=42)

    clean_map = {
        r.device_id: r for r in sim_clean.step(20 * 3600.0, 60.0, ts=ts, fault_clock_s=10.0)
    }
    fault_map = {
        r.device_id: r for r in sim_fault.step(20 * 3600.0, 60.0, ts=ts, fault_clock_s=10.0)
    }

    target_clean = clean_map["MTR-NR-001"]
    target_fault = fault_map["MTR-NR-001"]
    assert target_clean.quality_flag == "simulated"
    assert target_fault.quality_flag == "fault_injected"
    assert target_fault.fault_active == "bypass"
    assert target_fault.metrics["load_kw"] < target_clean.metrics["load_kw"]  # type: ignore[operator]
