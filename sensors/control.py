"""
Fault-Injection Control API & CLI for UrjaSetu Simulated Sensors.
Provides POST /inject, GET /faults, DELETE /inject, GET /health and CLI subcommands.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import threading
import time
from typing import Callable

from fastapi import FastAPI, HTTPException, Query
import httpx
import uvicorn

from .config import PlatformConfig, load_platform_config
from .schemas import (
    ActuatorCommand,
    ActuatorStatus,
    FaultCommand,
    FaultInjectionRequest,
    FaultInjectionStatus,
    PartitionCommand,
    PartitionRequest,
    Vertical,
)


@dataclass
class _FaultEntry:
    vertical: Vertical
    node_id: str
    device_id: str
    fault: str
    duration_s: float
    started_mono: float
    expires_mono: float
    started_at: datetime
    expires_at: datetime


class FaultRegistry:
    """Thread-safe registry tracking active simulated faults across verticals."""

    def __init__(self, config: PlatformConfig | None = None) -> None:
        self._config = config or load_platform_config()
        self._lock = threading.Lock()
        self._entries: dict[tuple[str, str, str], _FaultEntry] = {}

    def allowed_faults(self, vertical: Vertical) -> list[str]:
        """Return configured fault types for a vertical."""
        if vertical == "energy":
            return list(self._config.verticals.energy.fault_types)
        if vertical == "industrial":
            return list(self._config.verticals.industrial.fault_types)
        return list(self._config.verticals.civic.fault_types)

    def inject(
        self,
        req: FaultInjectionRequest,
        *,
        now_s: float | None = None,
    ) -> FaultInjectionStatus:
        """Register or replace an active fault for a target device."""
        allowed = self.allowed_faults(req.vertical)
        if req.fault not in allowed:
            raise ValueError(
                f"Unsupported fault '{req.fault}' for vertical '{req.vertical}'. Allowed: {allowed}"
            )

        clock = time.monotonic() if now_s is None else now_s
        now_utc = datetime.now(timezone.utc)
        entry = _FaultEntry(
            vertical=req.vertical,
            node_id=req.node_id,
            device_id=req.device_id,
            fault=req.fault,
            duration_s=req.duration,
            started_mono=clock,
            expires_mono=clock + req.duration,
            started_at=now_utc,
            expires_at=now_utc + timedelta(seconds=req.duration),
        )
        key = (req.vertical, req.node_id, req.device_id)
        with self._lock:
            self._entries[key] = entry
        return self._to_status(entry, clock)

    def clear(self, vertical: Vertical, node_id: str, device_id: str) -> bool:
        """Clear an active fault if present."""
        key = (vertical, node_id, device_id)
        with self._lock:
            return self._entries.pop(key, None) is not None

    def get_active_fault(
        self,
        vertical: Vertical,
        node_id: str,
        device_id: str,
        *,
        now_s: float | None = None,
    ) -> str | None:
        """Return active fault name for device if not expired, pruning expired entries."""
        clock = time.monotonic() if now_s is None else now_s
        key = (vertical, node_id, device_id)
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if clock >= entry.expires_mono:
                del self._entries[key]
                return None
            return entry.fault

    def list_active(self, *, now_s: float | None = None) -> list[FaultInjectionStatus]:
        """Return all currently active non-expired faults."""
        clock = time.monotonic() if now_s is None else now_s
        with self._lock:
            expired_keys = [k for k, v in self._entries.items() if clock >= v.expires_mono]
            for k in expired_keys:
                del self._entries[k]
            return [self._to_status(v, clock) for v in self._entries.values()]

    @staticmethod
    def _to_status(entry: _FaultEntry, clock: float) -> FaultInjectionStatus:
        remaining = max(0.0, entry.expires_mono - clock)
        return FaultInjectionStatus(
            vertical=entry.vertical,
            node_id=entry.node_id,
            device_id=entry.device_id,
            fault=entry.fault,
            duration_s=entry.duration_s,
            remaining_s=round(remaining, 3),
            started_at=entry.started_at,
            expires_at=entry.expires_at,
            is_simulated=True,
        )


class PartitionRegistry:
    """Thread-safe store tracking simulated network partitions per edge node."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._states: dict[str, bool] = {}

    def set_partition(self, node_id: str, partitioned: bool) -> dict[str, bool]:
        with self._lock:
            self._states[node_id] = partitioned
            return dict(self._states)

    def is_partitioned(self, node_id: str) -> bool:
        with self._lock:
            if self._states.get("*", False):
                return True
            return self._states.get(node_id, False)

    def snapshot(self) -> dict[str, bool]:
        with self._lock:
            return dict(self._states)


@dataclass
class _ActuatorEntry:
    command_id: str
    decision_id: str | None
    vertical: Vertical
    node_id: str
    device_id: str
    command_type: str
    params: dict[str, object]
    started_mono: float
    expires_mono: float
    issued_at: datetime
    expires_at: datetime


class ActuatorRegistry:
    """Thread-safe registry tracking active closed-loop actuator states per device."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[tuple[str, str, str], _ActuatorEntry] = {}

    def apply(self, cmd: ActuatorCommand, *, now_s: float | None = None) -> ActuatorStatus:
        clock = time.monotonic() if now_s is None else now_s
        issued = cmd.issued_at
        expires_at = issued + timedelta(seconds=cmd.duration_s)
        key = (cmd.vertical, cmd.node_id, cmd.device_id)
        if cmd.command_type == "resume_machine":
            with self._lock:
                self._entries.pop(key, None)
            return ActuatorStatus(
                command_id=cmd.command_id,
                decision_id=cmd.decision_id,
                vertical=cmd.vertical,
                node_id=cmd.node_id,
                device_id=cmd.device_id,
                command_type=cmd.command_type,
                params=cmd.params,
                remaining_s=0.0,
                issued_at=issued,
                expires_at=issued,
                is_simulated=True,
            )

        entry = _ActuatorEntry(
            command_id=cmd.command_id,
            decision_id=cmd.decision_id,
            vertical=cmd.vertical,
            node_id=cmd.node_id,
            device_id=cmd.device_id,
            command_type=cmd.command_type,
            params=dict(cmd.params),
            started_mono=clock,
            expires_mono=clock + cmd.duration_s,
            issued_at=issued,
            expires_at=expires_at,
        )
        with self._lock:
            self._entries[key] = entry
        return self._to_status(entry, clock)

    def get_active_actuator(
        self,
        vertical: Vertical,
        node_id: str,
        device_id: str,
        *,
        now_s: float | None = None,
    ) -> ActuatorStatus | None:
        clock = time.monotonic() if now_s is None else now_s
        key = (vertical, node_id, device_id)
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if clock >= entry.expires_mono:
                del self._entries[key]
                return None
            return self._to_status(entry, clock)

    def clear(self, vertical: Vertical, node_id: str, device_id: str) -> bool:
        with self._lock:
            return self._entries.pop((vertical, node_id, device_id), None) is not None

    def list_active(self, *, now_s: float | None = None) -> list[ActuatorStatus]:
        clock = time.monotonic() if now_s is None else now_s
        with self._lock:
            expired = [k for k, v in self._entries.items() if clock >= v.expires_mono]
            for k in expired:
                del self._entries[k]
            return [self._to_status(v, clock) for v in self._entries.values()]

    @staticmethod
    def _to_status(entry: _ActuatorEntry, clock: float) -> ActuatorStatus:
        return ActuatorStatus(
            command_id=entry.command_id,
            decision_id=entry.decision_id,
            vertical=entry.vertical,
            node_id=entry.node_id,
            device_id=entry.device_id,
            command_type=entry.command_type,  # type: ignore[arg-type]
            params=entry.params,
            remaining_s=round(max(0.0, entry.expires_mono - clock), 3),
            issued_at=entry.issued_at,
            expires_at=entry.expires_at,
            is_simulated=True,
        )


def create_control_app(
    registry: FaultRegistry | None = None,
    config: PlatformConfig | None = None,
    command_broadcaster: Callable[[FaultCommand], None] | None = None,
    partition_registry: PartitionRegistry | None = None,
    partition_broadcaster: Callable[[PartitionCommand], None] | None = None,
    actuator_registry: ActuatorRegistry | None = None,
    actuator_broadcaster: Callable[[ActuatorCommand], None] | None = None,
) -> FastAPI:
    """Create the FastAPI fault-injection & network-partition control plane."""
    cfg = config or load_platform_config()
    reg = registry or FaultRegistry(cfg)
    part_reg = partition_registry or PartitionRegistry()
    act_reg = actuator_registry or ActuatorRegistry()

    app = FastAPI(
        title="UrjaSetu Sensor & Edge Control API",
        version=cfg.platform.schema_version,
        description="Controls simulated faults and edge network partitions.",
    )

    @app.get("/health")
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "is_simulated": True,
            "active_faults": len(reg.list_active()),
            "partitioned_nodes": [k for k, v in part_reg.snapshot().items() if v],
            "phase": cfg.platform.phase,
        }

    @app.post("/partition")
    def set_partition(req: PartitionRequest) -> dict[str, object]:
        snapshot = part_reg.set_partition(req.node_id, req.partitioned)
        if partition_broadcaster is not None:
            partition_broadcaster(
                PartitionCommand(node_id=req.node_id, partitioned=req.partitioned)
            )
        return {
            "node_id": req.node_id,
            "partitioned": req.partitioned,
            "states": snapshot,
            "is_simulated": True,
        }

    @app.get("/partition")
    def get_partitions() -> dict[str, object]:
        return {"states": part_reg.snapshot(), "is_simulated": True}

    @app.post("/inject", response_model=FaultInjectionStatus)
    def inject_fault(req: FaultInjectionRequest) -> FaultInjectionStatus:
        try:
            status = reg.inject(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if command_broadcaster is not None:
            command_broadcaster(
                FaultCommand(
                    action="inject",
                    vertical=req.vertical,
                    node_id=req.node_id,
                    device_id=req.device_id,
                    fault=req.fault,
                    duration_s=req.duration,
                )
            )
        return status

    @app.get("/faults", response_model=list[FaultInjectionStatus])
    def list_faults() -> list[FaultInjectionStatus]:
        return reg.list_active()

    @app.delete("/inject")
    def clear_fault(
        vertical: Vertical = Query(...),
        node_id: str = Query(...),
        device_id: str = Query(...),
    ) -> dict[str, object]:
        removed = reg.clear(vertical, node_id, device_id)
        if command_broadcaster is not None and removed:
            command_broadcaster(
                FaultCommand(
                    action="clear",
                    vertical=vertical,
                    node_id=node_id,
                    device_id=device_id,
                )
            )
        return {"cleared": removed, "vertical": vertical, "node_id": node_id, "device_id": device_id}

    @app.post("/actuator", response_model=ActuatorStatus)
    def apply_actuator(cmd: ActuatorCommand) -> ActuatorStatus:
        status = act_reg.apply(cmd)
        if actuator_broadcaster is not None:
            actuator_broadcaster(cmd)
        return status

    @app.get("/actuators", response_model=list[ActuatorStatus])
    def list_actuators() -> list[ActuatorStatus]:
        return act_reg.list_active()

    return app


def _make_mqtt_broadcasters(
    cfg: PlatformConfig,
) -> tuple[
    Callable[[FaultCommand], None] | None,
    Callable[[PartitionCommand], None] | None,
    Callable[[ActuatorCommand], None] | None,
]:
    """Best-effort MQTT publishers for fault, partition, and actuator commands."""
    try:
        import paho.mqtt.client as mqtt

        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id="urjasetu-fault-control",
        )
        client.username_pw_set(cfg.mqtt.username, cfg.mqtt.password)
        client.connect(cfg.mqtt.host, cfg.mqtt.port, keepalive=cfg.mqtt.keepalive_s)
        client.loop_start()

        def _publish_fault(cmd: FaultCommand) -> None:
            client.publish(cfg.mqtt.control_topic, cmd.model_dump_json(), qos=cfg.mqtt.qos)

        def _publish_partition(cmd: PartitionCommand) -> None:
            client.publish(cfg.mqtt.partition_topic, cmd.model_dump_json(), qos=cfg.mqtt.qos)

        def _publish_actuator(cmd: ActuatorCommand) -> None:
            client.publish(cfg.mqtt.actuator_topic, cmd.model_dump_json(), qos=cfg.mqtt.qos)

        return _publish_fault, _publish_partition, _publish_actuator
    except Exception:
        return None, None, None


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for serving or invoking the fault-injection & partition API."""
    cfg = load_platform_config()
    default_url = f"http://127.0.0.1:{cfg.ports.sensor_control_api}"

    parser = argparse.ArgumentParser(description="UrjaSetu Fault-Injection & Partition Control CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    serve_p = sub.add_parser("serve", help="Run the fault-injection & partition HTTP server")
    serve_p.add_argument("--host", default="127.0.0.1")
    serve_p.add_argument("--port", type=int, default=cfg.ports.sensor_control_api)
    serve_p.add_argument("--no-mqtt", action="store_true", help="Disable MQTT command broadcast")

    inj_p = sub.add_parser("inject", help="Inject a simulated fault via HTTP API")
    inj_p.add_argument("--api-url", default=default_url)
    inj_p.add_argument("--vertical", required=True, choices=["energy", "industrial", "civic"])
    inj_p.add_argument("--node-id", required=True)
    inj_p.add_argument("--device-id", required=True)
    inj_p.add_argument("--fault", required=True)
    inj_p.add_argument("--duration", type=float, default=30.0)

    part_p = sub.add_parser("partition", help="Toggle simulated uplink partition for an edge node")
    part_p.add_argument("--api-url", default=default_url)
    part_p.add_argument("--node-id", required=True, help="Target node_id or '*' for all")
    part_p.add_argument("--state", required=True, choices=["on", "off"])

    list_p = sub.add_parser("list", help="List currently active faults")
    list_p.add_argument("--api-url", default=default_url)

    args = parser.parse_args(argv)

    if args.command == "serve":
        if args.no_mqtt:
            fault_pub, part_pub, act_pub = None, None, None
        else:
            fault_pub, part_pub, act_pub = _make_mqtt_broadcasters(cfg)
        app = create_control_app(
            config=cfg,
            command_broadcaster=fault_pub,
            partition_broadcaster=part_pub,
            actuator_broadcaster=act_pub,
        )
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
        return 0

    if args.command == "inject":
        payload = {
            "vertical": args.vertical,
            "node_id": args.node_id,
            "device_id": args.device_id,
            "fault": args.fault,
            "duration": args.duration,
        }
        resp = httpx.post(f"{args.api_url.rstrip('/')}/inject", json=payload, timeout=5.0)
        resp.raise_for_status()
        print(resp.text)
        return 0

    if args.command == "partition":
        payload = {
            "node_id": args.node_id,
            "partitioned": args.state == "on",
        }
        resp = httpx.post(f"{args.api_url.rstrip('/')}/partition", json=payload, timeout=5.0)
        resp.raise_for_status()
        print(resp.text)
        return 0

    if args.command == "list":
        resp = httpx.get(f"{args.api_url.rstrip('/')}/faults", timeout=5.0)
        resp.raise_for_status()
        print(resp.text)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
