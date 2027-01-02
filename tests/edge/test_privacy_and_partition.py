"""
Tests for Edge Node outbound privacy guardrails, SQLite store-and-forward resilience,
offline alert firing during uplink kill, and heartbeat telemetry.
"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import pytest

from edge.buffer import LocalSQLiteBuffer
from edge.node import EdgeNodeAgent
from edge.schemas import assert_no_raw_fields, find_forbidden_raw_fields
from sensors.civic import CivicSimulator
from sensors.config import load_platform_config
from sensors.control import FaultRegistry
from sensors.energy import EnergySimulator
from sensors.industrial import IndustrialSimulator
from sensors.schemas import FaultInjectionRequest


class IndustrialTestEngine:
    model_version = "industrial-test-model"
    backend_name = "test"

    def predict_proba(self, features: object) -> tuple[float, float]:
        return 0.9, 0.1


class MockUplink:
    """Controllable uplink transport for mid-run disconnect & reconnect tests."""

    def __init__(self, available: bool = True) -> None:
        self.available = available
        self.sent: list[tuple[str, dict]] = []

    def is_available(self) -> bool:
        return self.available

    def send(self, topic: str, payload_json: str) -> bool:
        if not self.available:
            return False
        self.sent.append((topic, json.loads(payload_json)))
        return True


def test_outbound_publishes_never_leak_raw_telemetry(tmp_path: Path) -> None:
    cfg = load_platform_config()
    energy_sim = EnergySimulator(config=cfg, seed=42)
    ind_sim = IndustrialSimulator(config=cfg, seed=42)
    civic_sim = CivicSimulator(config=cfg, seed=42)

    specs = [
        ("NR", energy_sim.step(19 * 3600.0, 60.0)),
        ("IND-AMR-TEX01", ind_sim.step(0.0, 60.0)),
        ("JNC-RAJKAMAL", civic_sim.step(18 * 3600.0, 60.0)),
    ]

    for node_id, readings in specs:
        uplink = MockUplink(available=True)
        buf = LocalSQLiteBuffer(tmp_path / f"{node_id}.db")
        engine = IndustrialTestEngine() if node_id == "IND-AMR-TEX01" else None
        node = EdgeNodeAgent(
            node_id=node_id,
            config=cfg,
            engine=engine,
            buffer=buf,
            uplink=uplink,
        )
        matching = [
            r for r in readings if r.node_id == node_id or r.device_id == node_id
        ]
        assert len(matching) >= 1
        for r in matching:
            node.process_reading(r)
        node.queue_model_update(fl_round=1, sample_count=10, weight_delta_l2_norm=0.42, clipped=False)
        node.emit_heartbeat()

        assert len(uplink.sent) >= 3
        for topic, payload in uplink.sent:
            assert payload["is_simulated"] is True
            violations = find_forbidden_raw_fields(payload)
            assert violations == [], f"Raw fields leaked on {topic}: {violations}"
        node.close()

    with pytest.raises(ValueError):
        assert_no_raw_fields({"node_id": "NR", "metrics": {"load_kw": 3.2}})


def test_kill_uplink_mid_run_zero_data_loss_and_local_alerts_fire(tmp_path: Path) -> None:
    cfg = load_platform_config()
    reg = FaultRegistry(cfg)
    ind_sim = IndustrialSimulator(config=cfg, fault_registry=reg, seed=42)

    uplink = MockUplink(available=True)
    buf = LocalSQLiteBuffer(tmp_path / "IND-AMR-TEX01.db")
    local_alerts_received: list[str] = []
    node = EdgeNodeAgent(
        node_id="IND-AMR-TEX01",
        config=cfg,
        engine=IndustrialTestEngine(),
        buffer=buf,
        uplink=uplink,
        on_local_alert=lambda out: local_alerts_received.append(out.device_id),
    )

    base_ts = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)

    # Phase A: Online normal operation (3 ticks * 3 devices = 9 readings)
    for step in range(3):
        t_s = step * 60.0
        for r in ind_sim.step(t_s, 60.0, ts=base_ts + timedelta(seconds=t_s), fault_clock_s=t_s):
            if r.node_id == "IND-AMR-TEX01":
                node.process_reading(r)

    assert len(uplink.sent) == 9
    assert node.buffer.pending_count() == 0

    # Phase B: Kill uplink mid-run + inject severe fault + sensor dropout
    uplink.available = False
    reg.inject(
        FaultInjectionRequest(
            vertical="industrial",
            node_id="IND-AMR-TEX01",
            device_id="MTR-TEX-01",
            fault="bearing_wear",
            duration=1800.0,
        ),
        now_s=180.0,
    )
    reg.inject(
        FaultInjectionRequest(
            vertical="industrial",
            node_id="IND-AMR-TEX01",
            device_id="PMP-TEX-03",
            fault="sensor_dropout",
            duration=1800.0,
        ),
        now_s=180.0,
    )

    alerts_before = len(local_alerts_received)
    for step in range(3, 8):
        t_s = step * 60.0
        for r in ind_sim.step(t_s, 60.0, ts=base_ts + timedelta(seconds=t_s), fault_clock_s=t_s):
            if r.node_id == "IND-AMR-TEX01":
                node.process_reading(r)

    node.queue_model_update(fl_round=4, sample_count=15, weight_delta_l2_norm=0.75, clipped=False)

    # Local alerts must still fire offline, and all 15 edge outputs + 1 model update are buffered
    assert len(local_alerts_received) > alerts_before
    assert node.buffer.pending_count() == 16
    hb_offline = node.build_heartbeat()
    assert hb_offline.status == "offline_buffered"
    assert hb_offline.queue_depth == 16
    assert hb_offline.last_fl_round == 4

    # Phase C: Restore uplink -> replay with zero data loss and zero duplicates
    uplink.available = True
    replayed = node.flush_uplink()
    assert replayed == 16
    assert node.buffer.pending_count() == 0
    assert len(uplink.sent) == 9 + 16

    # Verify idempotency keys are unique across all delivered edge outputs and model updates
    keys = [payload["idempotency_key"] for _, payload in uplink.sent if "idempotency_key" in payload]
    assert len(keys) == len(set(keys)) == 25

    # Re-enqueueing an already-delivered idempotency key is a no-op
    dup = node.buffer.enqueue(
        idempotency_key=keys[0],
        event_type="edge_output",
        topic="urjasetu/industrial/IND-AMR-TEX01/edge-output",
        payload_json="{}",
    )
    assert dup is False

    hb_online = node.build_heartbeat()
    assert hb_online.status == "online"
    assert hb_online.queue_depth == 0
    assert hb_online.inference_latency_p95_ms < 20.0
    node.close()
