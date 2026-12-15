"""
Local Development Orchestrator for UrjaSetu (Docker-free fallback included).
Launches everything as plain subprocesses:
  1. Embedded amqtt MQTT broker (unless an external broker / Mosquitto is already listening)
  2. Fault-injection FastAPI control plane (sensors.control)
  3. Simulated Energy, Industrial, and Civic MQTT publishers (sensors.runner)

Usage:
  python scripts/run_local.py --sim-only
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sensors.config import PlatformConfig, load_platform_config


def _is_port_open(host: str, port: int, timeout: float = 0.4) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


def _wait_for_port(host: str, port: int, timeout_s: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if _is_port_open(host, port):
            return True
        time.sleep(0.15)
    return False


async def _serve_embedded_broker(host: str, port: int) -> None:
    """Run an embedded amqtt MQTT broker on host:port."""
    from amqtt.broker import Broker

    logging.getLogger("amqtt").setLevel(logging.WARNING)
    broker_cfg = {
        "listeners": {
            "default": {
                "type": "tcp",
                "bind": f"0.0.0.0:{port}",
            }
        },
        "plugins": {
            "amqtt.plugins.authentication.AnonymousAuthPlugin": {
                "allow_anonymous": True,
            },
            "amqtt.plugins.sys.broker.BrokerSysPlugin": {
                "sys_interval": 30,
            },
        },
    }
    broker = Broker(config=broker_cfg)
    await broker.start()
    print(f"[BROKER] Embedded amqtt broker listening on {host}:{port} (dev fallback)", flush=True)
    try:
        while True:
            await asyncio.sleep(1.0)
    except (asyncio.CancelledError, KeyboardInterrupt):
        pass
    finally:
        await broker.shutdown()


def run_broker_only(cfg: PlatformConfig) -> int:
    """Subprocess entrypoint for embedded amqtt broker."""
    try:
        asyncio.run(_serve_embedded_broker(cfg.mqtt.host, cfg.mqtt.port))
    except KeyboardInterrupt:
        pass
    return 0


def run_local(
    *,
    sim_only: bool = False,
    external_broker: bool = False,
    duration_s: float | None = None,
    interval_s: float | None = None,
) -> int:
    """Start Phase 1 simulators + (unless sim_only) Phase 2 edge node subprocesses."""
    cfg = load_platform_config()
    procs: list[tuple[str, subprocess.Popen[bytes]]] = []

    try:
        # 1. Start embedded amqtt broker unless an external broker (e.g. Docker Mosquitto) is already running
        if external_broker or _is_port_open(cfg.mqtt.host, cfg.mqtt.port):
            print(f"[BROKER] Using existing MQTT broker at {cfg.mqtt.host}:{cfg.mqtt.port}", flush=True)
        else:
            broker_proc = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "--broker-only"],
                cwd=str(ROOT),
            )
            procs.append(("amqtt-broker", broker_proc))
            if not _wait_for_port(cfg.mqtt.host, cfg.mqtt.port, timeout_s=10.0):
                raise RuntimeError(f"Embedded amqtt broker failed to bind {cfg.mqtt.host}:{cfg.mqtt.port}")

        # 2. Start Fault-Injection HTTP Control API
        ctrl_proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "sensors.control",
                "serve",
                "--host",
                "127.0.0.1",
                "--port",
                str(cfg.ports.sensor_control_api),
            ],
            cwd=str(ROOT),
        )
        procs.append(("sensor-control", ctrl_proc))
        _wait_for_port("127.0.0.1", cfg.ports.sensor_control_api, timeout_s=8.0)

        # 3. Start simulated verticals as independent subprocesses
        for vertical in ("energy", "industrial", "civic"):
            cmd = [sys.executable, "-m", "sensors.runner", "--vertical", vertical]
            if interval_s is not None:
                cmd.extend(["--interval", str(interval_s)])
            if duration_s is not None:
                cmd.extend(["--duration", str(duration_s)])
            p = subprocess.Popen(cmd, cwd=str(ROOT))
            procs.append((f"sim-{vertical}", p))

        # 4. Start Phase 2 Edge Node subprocesses unless --sim-only
        edge_nodes_started: list[str] = []
        if not sim_only:
            for target in cfg.edge.default_nodes:
                ecmd = [
                    sys.executable,
                    "-m",
                    "edge.node",
                    "--node-id",
                    target.node_id,
                    "--vertical",
                    target.vertical,
                ]
                if duration_s is not None:
                    ecmd.extend(["--duration", str(duration_s)])
                ep = subprocess.Popen(ecmd, cwd=str(ROOT))
                procs.append((f"edge-{target.node_id}", ep))
                edge_nodes_started.append(f"{target.node_id}({target.vertical})")

        print("\n" + "=" * 72, flush=True)
        print(" UrjaSetu Local Orchestrator (ALL SENSOR DATA SIMULATED)", flush=True)
        print(f" MQTT Broker : {cfg.mqtt.host}:{cfg.mqtt.port} (topic: {cfg.mqtt.topic_prefix}/#)", flush=True)
        print(f" Control API : http://127.0.0.1:{cfg.ports.sensor_control_api}/docs", flush=True)
        print(" Verticals   : energy (20 meters), industrial (9 machines), civic (12 devices)", flush=True)
        if edge_nodes_started:
            print(f" Edge Nodes  : {len(edge_nodes_started)} processes -> {', '.join(edge_nodes_started)}", flush=True)
        else:
            print(" Edge Nodes  : disabled (--sim-only)", flush=True)
        print(" Press Ctrl+C to stop all subprocesses.", flush=True)
        print("=" * 72 + "\n", flush=True)

        start = time.monotonic()
        while True:
            if duration_s is not None and (time.monotonic() - start) >= duration_s:
                break
            for name, p in procs:
                ret = p.poll()
                if ret is not None and duration_s is None:
                    raise RuntimeError(f"Subprocess '{name}' exited unexpectedly with code {ret}")
            time.sleep(0.5)

    except KeyboardInterrupt:
        print("\n[INFO] Shutting down UrjaSetu Phase 1 subprocesses...", flush=True)
    finally:
        for name, p in reversed(procs):
            if p.poll() is None:
                p.terminate()
        for name, p in reversed(procs):
            if p.poll() is None:
                try:
                    p.wait(timeout=4.0)
                except subprocess.TimeoutExpired:
                    p.kill()

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="UrjaSetu Local Subprocess Orchestrator")
    parser.add_argument("--sim-only", action="store_true", help="Run sensor simulators + MQTT + control API")
    parser.add_argument("--broker-only", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--external-broker", action="store_true", help="Connect to existing MQTT broker on 1883")
    parser.add_argument("--duration", type=float, default=None, help="Optional run duration in seconds")
    parser.add_argument("--interval", type=float, default=None, help="Override sensor emit interval (seconds)")
    args = parser.parse_args(argv)

    cfg = load_platform_config()
    if args.broker_only:
        return run_broker_only(cfg)

    return run_local(
        sim_only=args.sim_only,
        external_broker=args.external_broker,
        duration_s=args.duration,
        interval_s=args.interval,
    )


if __name__ == "__main__":
    raise SystemExit(main())
