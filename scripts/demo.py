"""
UrjaSetu One-Command Demo Launcher (Phase 8).

Modes:
  - Live Demo (`python scripts/demo.py`):
      1. Ensures dev CA / Ed25519 / ACL / JWT artifacts exist (scripts/generate_certs.py)
      2. Starts embedded amqtt broker (unless external broker already listening on 1883)
      3. Starts Fault & Actuator Control API (sensors.control on port 8100)
      4. Starts Energy, Industrial, and Civic simulated IoT streams (sensors.runner)
      5. Starts representative Edge AI nodes (NR, WR, IND-AMR-TEX01, CIV-AMR-CITY01)
      6. Starts Phase 6 FastAPI Control Plane (platform/app.py on port 8000 with MQTT ingest)
      7. Starts Vite Frontend (port 5173) and opens the browser
  - Offline Demo (`python scripts/demo.py --offline`):
      Uses pre-recorded replay data (src/data/replaySnapshot.ts + JSON artifacts) so the
      dashboard runs seamlessly even with no Wi-Fi, no MQTT broker, and no Docker.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import webbrowser

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sensors.config import load_platform_config


def _is_port_open(host: str, port: int, timeout: float = 0.4) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


def _wait_for_port(host: str, port: int, timeout_s: float = 12.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if _is_port_open(host, port):
            return True
        time.sleep(0.2)
    return False


def _find_npm_bin() -> str | None:
    return shutil.which("npm.cmd") or shutil.which("npm")


def run_demo(
    *,
    offline: bool = False,
    open_browser: bool = True,
    duration_s: float | None = None,
    with_fl_round: bool = True,
) -> int:
    cfg = load_platform_config()
    procs: list[tuple[str, subprocess.Popen[bytes]]] = []

    try:
        if not offline:
            # 1. Provision certificates/keys/ACL/JWT tokens if missing
            if not Path(cfg.phase5.tls.ca_cert).exists() or not Path(cfg.phase5.signing.jwt_secret_file).exists():
                subprocess.run([sys.executable, str(ROOT / "scripts" / "generate_certs.py")], check=True, cwd=str(ROOT))

            # 2. MQTT Broker (embedded amqtt fallback if no external Mosquitto on 1883)
            if _is_port_open(cfg.mqtt.host, cfg.mqtt.port):
                print(f"[BROKER] Using external MQTT broker at {cfg.mqtt.host}:{cfg.mqtt.port}", flush=True)
            else:
                bp = subprocess.Popen(
                    [sys.executable, str(ROOT / "scripts" / "run_local.py"), "--broker-only"],
                    cwd=str(ROOT),
                )
                procs.append(("amqtt-broker", bp))
                if not _wait_for_port(cfg.mqtt.host, cfg.mqtt.port, timeout_s=12.0):
                    raise RuntimeError(f"MQTT broker failed to start on {cfg.mqtt.host}:{cfg.mqtt.port}")

            # 3. Sensor Fault & Actuator Control API
            cp = subprocess.Popen(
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
            procs.append(("sensor-control", cp))
            _wait_for_port("127.0.0.1", cfg.ports.sensor_control_api, timeout_s=8.0)

            # 4. Unified Phase 6 FastAPI Control Plane (with live MQTT ingest)
            ap = subprocess.Popen(
                [
                    sys.executable,
                    str(ROOT / "platform" / "app.py"),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(cfg.ports.platform_api),
                ],
                cwd=str(ROOT),
            )
            procs.append(("control-plane", ap))
            _wait_for_port("127.0.0.1", cfg.ports.platform_api, timeout_s=12.0)

            # 5. Simulated Telemetry Publishers
            for vertical in ("energy", "industrial", "civic"):
                sp = subprocess.Popen(
                    [sys.executable, "-m", "sensors.runner", "--vertical", vertical, "--interval", "1.0"],
                    cwd=str(ROOT),
                )
                procs.append((f"sim-{vertical}", sp))

            # 6. Representative Edge AI Runtime Nodes (1 per vertical + secondary grid node)
            for node_id, vertical in (
                ("NR", "energy"),
                ("WR", "energy"),
                ("IND-AMR-TEX01", "industrial"),
                ("CIV-AMR-CITY01", "civic"),
            ):
                ep = subprocess.Popen(
                    [sys.executable, "-m", "edge.node", "--node-id", node_id, "--vertical", vertical],
                    cwd=str(ROOT),
                )
                procs.append((f"edge-{node_id}", ep))

            # 7. Kick off a quick 1-round Energy FL demonstration if requested
            if with_fl_round:
                print("[FL] Running initial 1-round Flower gRPC warm-up (SecAgg + Ed25519)...", flush=True)
                subprocess.Popen(
                    [
                        sys.executable,
                        str(ROOT / "platform" / "orchestrator.py"),
                        "start",
                        "--vertical",
                        "energy",
                        "--rounds",
                        "1",
                        "--secagg",
                        "--require-signatures",
                    ],
                    cwd=str(ROOT),
                )

        # 8. Frontend (Vite dev server)
        npm_bin = _find_npm_bin()
        ui_url = "http://127.0.0.1:5173"
        if npm_bin is not None:
            vp = subprocess.Popen(
                [npm_bin, "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173"],
                cwd=str(ROOT),
            )
            procs.append(("vite-frontend", vp))
            _wait_for_port("127.0.0.1", 5173, timeout_s=12.0)
        else:
            print("[WARN] npm executable not found in PATH; frontend server not launched.", flush=True)

        print("\n" + "=" * 74, flush=True)
        print(f" UrjaSetu Demo Ready ({'OFFLINE REPLAY MODE' if offline else 'FULL LIVE STACK'})", flush=True)
        print(f" Frontend UI   : {ui_url}", flush=True)
        if not offline:
            print(f" Control API   : http://127.0.0.1:{cfg.ports.platform_api}/docs", flush=True)
            print(f" Sensor API    : http://127.0.0.1:{cfg.ports.sensor_control_api}/docs", flush=True)
            print(f" MQTT Broker   : {cfg.mqtt.host}:{cfg.mqtt.port}", flush=True)
        else:
            print(" Mode          : Offline pre-recorded JSON + Replay Mode fallback (zero network required)", flush=True)
        print(" Demo Users    : admin / utility_admin / operator_tex / civic_officer / auditor", flush=True)
        print(" Press Ctrl+C to terminate all demo processes cleanly.", flush=True)
        print("=" * 74 + "\n", flush=True)

        if open_browser and npm_bin is not None:
            webbrowser.open(ui_url)

        start = time.monotonic()
        while True:
            if duration_s is not None and (time.monotonic() - start) >= duration_s:
                break
            time.sleep(0.5)

    except KeyboardInterrupt:
        print("\n[DEMO] Shutting down all UrjaSetu demo subprocesses...", flush=True)
    finally:
        for _, p in reversed(procs):
            if p.poll() is None:
                p.terminate()
        for _, p in reversed(procs):
            if p.poll() is None:
                try:
                    p.wait(timeout=4.0)
                except subprocess.TimeoutExpired:
                    p.kill()

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="UrjaSetu One-Command Demo Launcher")
    parser.add_argument("--offline", action="store_true", help="Run in offline replay mode (no MQTT/API/Docker required)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open web browser automatically")
    parser.add_argument("--no-fl-warmup", action="store_true", help="Skip background Flower FL warmup round")
    parser.add_argument("--duration", type=float, default=None, help="Auto-stop after N seconds")
    args = parser.parse_args(argv)

    return run_demo(
        offline=args.offline,
        open_browser=not args.no_browser,
        duration_s=args.duration,
        with_fl_round=not args.no_fl_warmup,
    )


if __name__ == "__main__":
    raise SystemExit(main())
