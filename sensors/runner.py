"""
Sensor Simulation Runner for UrjaSetu.
Supports both fast-forward in-memory simulation and live MQTT streaming per vertical.
All telemetry is SIMULATED.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import signal
import time

import httpx

from .civic import CivicSimulator
from .config import PlatformConfig, load_platform_config
from .control import ActuatorRegistry, FaultRegistry
from .energy import EnergySimulator
from .industrial import IndustrialSimulator
from .mqtt_publisher import InMemoryTelemetrySink, MqttTelemetryPublisher
from .schemas import FaultInjectionRequest, Vertical


def run_fast_forward(
    duration_s: float = 3600.0,
    step_s: float | None = None,
    seed: int | None = None,
    config: PlatformConfig | None = None,
    fault_registry: FaultRegistry | None = None,
) -> InMemoryTelemetrySink:
    """
    Execute all three simulated verticals in fast-forward in-memory mode.
    Used for deterministic verification, 1-hour throughput tests, and offline demos.
    """
    cfg = config or load_platform_config()
    reg = fault_registry or FaultRegistry(cfg)
    dt = float(step_s or cfg.verticals.energy.fast_forward_step_s)
    if dt <= 0:
        raise ValueError("step_s must be positive")

    energy = EnergySimulator(config=cfg, fault_registry=reg, seed=seed)
    industrial = IndustrialSimulator(config=cfg, fault_registry=reg, seed=seed)
    civic = CivicSimulator(config=cfg, fault_registry=reg, seed=seed)

    sink = InMemoryTelemetrySink(prefix=cfg.mqtt.topic_prefix)
    base_ts = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

    sim_t = 0.0
    while sim_t < duration_s:
        obs_ts = base_ts + timedelta(seconds=sim_t)
        for reading in energy.step(sim_t, dt, ts=obs_ts, fault_clock_s=sim_t):
            sink.publish(reading)
        for reading in industrial.step(sim_t, dt, ts=obs_ts, fault_clock_s=sim_t):
            sink.publish(reading)
        for reading in civic.step(sim_t, dt, ts=obs_ts, fault_clock_s=sim_t):
            sink.publish(reading)
        sim_t += dt

    return sink


def _sync_initial_faults(cfg: PlatformConfig, registry: FaultRegistry) -> None:
    """Best-effort sync of currently active faults from the local control API on startup."""
    url = f"http://127.0.0.1:{cfg.ports.sensor_control_api}/faults"
    try:
        resp = httpx.get(url, timeout=1.5)
        if resp.status_code == 200:
            for item in resp.json():
                registry.inject(
                    FaultInjectionRequest(
                        vertical=item["vertical"],
                        node_id=item["node_id"],
                        device_id=item["device_id"],
                        fault=item["fault"],
                        duration=max(0.1, float(item["remaining_s"])),
                    )
                )
    except Exception:
        pass


def run_live_vertical(
    vertical: Vertical,
    *,
    config: PlatformConfig | None = None,
    interval_s: float | None = None,
    duration_s: float | None = None,
    host: str | None = None,
    port: int | None = None,
) -> int:
    """Run a single vertical simulator publishing continuously over MQTT."""
    cfg = config or load_platform_config()
    registry = FaultRegistry(cfg)
    act_registry = ActuatorRegistry()
    _sync_initial_faults(cfg, registry)

    if vertical == "energy":
        sim = EnergySimulator(config=cfg, fault_registry=registry, actuator_registry=act_registry)
        emit_dt = interval_s or cfg.verticals.energy.emit_interval_s
    elif vertical == "industrial":
        sim = IndustrialSimulator(config=cfg, fault_registry=registry, actuator_registry=act_registry)
        emit_dt = interval_s or cfg.verticals.industrial.emit_interval_s
    else:
        sim = CivicSimulator(config=cfg, fault_registry=registry, actuator_registry=act_registry)
        emit_dt = interval_s or cfg.verticals.civic.emit_interval_s

    publisher = MqttTelemetryPublisher(
        config=cfg,
        client_id=f"urjasetu-sim-{vertical}",
        fault_registry=registry,
        actuator_registry=act_registry,
        host=host,
        port=port,
    )
    publisher.connect()

    running = True

    def _stop(signum: int, frame: object) -> None:
        nonlocal running
        del signum, frame
        running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    start_mono = time.monotonic()
    sim_time_s = 0.0
    published_count = 0

    try:
        while running:
            tick_start = time.monotonic()
            obs_ts = datetime.now(timezone.utc)
            readings = sim.step(sim_time_s, emit_dt, ts=obs_ts)
            for reading in readings:
                publisher.publish(reading)
                published_count += 1

            if duration_s is not None and (time.monotonic() - start_mono) >= duration_s:
                break

            elapsed = time.monotonic() - tick_start
            sleep_for = max(0.0, emit_dt - elapsed)
            if sleep_for > 0:
                time.sleep(sleep_for)
            sim_time_s += emit_dt
    finally:
        publisher.close()

    return published_count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="UrjaSetu Simulated IoT Vertical Runner")
    parser.add_argument(
        "--vertical",
        choices=["energy", "industrial", "civic", "all-fast-forward"],
        required=True,
    )
    parser.add_argument("--interval", type=float, default=None, help="Emit interval in seconds")
    parser.add_argument("--duration", type=float, default=None, help="Stop after duration seconds")
    parser.add_argument("--mqtt-host", default=None)
    parser.add_argument("--mqtt-port", type=int, default=None)
    args = parser.parse_args(argv)

    if args.vertical == "all-fast-forward":
        dur = args.duration if args.duration is not None else 3600.0
        t0 = time.perf_counter()
        sink = run_fast_forward(duration_s=dur)
        elapsed = time.perf_counter() - t0
        print(f"[OK] Fast-forward simulated {dur:.0f}s in {elapsed:.3f}s -> {len(sink.messages)} messages")
        return 0

    count = run_live_vertical(
        args.vertical,
        interval_s=args.interval,
        duration_s=args.duration,
        host=args.mqtt_host,
        port=args.mqtt_port,
    )
    print(f"[OK] {args.vertical} simulator exited after publishing {count} readings.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
