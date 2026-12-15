"""
UrjaSetu FL Round Orchestration Control Plane & CLI (Phase 4).
Provides FastAPI endpoints + CLI to start/stop Flower federations across separate
edge client subprocesses over gRPC, inspect round history, and view privacy ledgers.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
import uvicorn

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sensors.config import PlatformConfig, load_platform_config
from sensors.schemas import Vertical
from security.audit import verify_audit_log


def _default_clients_for_vertical(vertical: Vertical, cfg: PlatformConfig) -> list[str]:
    if vertical == "energy":
        return list(cfg.verticals.energy.nodes.keys())[:3]
    if vertical == "industrial":
        return list(cfg.verticals.industrial.factories.keys())[:3]
    return ["JNC-RAJKAMAL", "JNC-IRWIN", "JNC-JAISTAMBH"]


class StartFederationRequest(BaseModel):
    vertical: Vertical
    rounds: int = Field(default=5, ge=1, le=50)
    algorithm: Literal["fedavg", "fedprox"] = "fedavg"
    mu: float = Field(default=0.0, ge=0.0)
    local_epochs: int = Field(default=2, ge=1, le=20)
    dropout_prob: float = Field(default=0.0, ge=0.0, le=0.9)
    straggler_delay_s: float = Field(default=0.0, ge=0.0)
    straggler_node_id: str | None = None
    offline_node_ids: list[str] = Field(default_factory=list)
    client_node_ids: list[str] | None = None
    spawn_clients: bool = True
    secure_aggregation: bool = False
    require_signatures: bool = False
    force_budget_override: bool = False


class StopFederationRequest(BaseModel):
    vertical: Vertical


@dataclass
class _ActiveFederation:
    vertical: Vertical
    algorithm: str
    rounds: int
    grpc_address: str
    server_proc: subprocess.Popen[bytes]
    client_procs: list[subprocess.Popen[bytes]] = field(default_factory=list)
    started_at: float = field(default_factory=time.time)


class FederationOrchestrator:
    """Manages live Flower gRPC server + edge FL client subprocesses per vertical."""

    def __init__(self, config: PlatformConfig | None = None) -> None:
        self.config = config or load_platform_config()
        self._lock = threading.Lock()
        self._active: dict[Vertical, _ActiveFederation] = {}

    def check_budget_paused(self, vertical: Vertical) -> tuple[bool, float, float]:
        """Return (paused, epsilon_spent, threshold) for a vertical."""
        rounds = self.load_rounds(vertical)
        spent = float(rounds[-1].get("estimated_dp_epsilon", 0.0)) if rounds else 0.0
        threshold = float(self.config.phase5.privacy_ledger.budget_thresholds.get(vertical, 10.0))
        paused = (
            self.config.phase5.privacy_ledger.pause_on_budget_exceeded
            and threshold > 0.0
            and spent >= threshold
        )
        return paused, spent, threshold

    def start(self, req: StartFederationRequest) -> dict[str, Any]:
        with self._lock:
            existing = self._active.get(req.vertical)
            if existing is not None and existing.server_proc.poll() is None:
                raise ValueError(f"Federation for '{req.vertical}' is already running.")

            paused, spent, threshold = self.check_budget_paused(req.vertical)
            if paused and not req.force_budget_override:
                raise PermissionError(
                    f"Privacy budget exceeded for '{req.vertical}': epsilon={spent:.2f} >= threshold={threshold:.2f}. Federation paused."
                )

            port = self.config.phase4.ports_by_vertical[req.vertical]
            addr = f"{self.config.phase4.grpc_host}:{port}"
            nodes = req.client_node_ids or _default_clients_for_vertical(req.vertical, self.config)
            online_nodes = [n for n in nodes if n not in set(req.offline_node_ids)]
            min_clients = max(1, min(self.config.phase4.min_fit_clients, len(online_nodes)))

            srv_cmd = [
                sys.executable,
                str(ROOT / "platform" / "fl_server.py"),
                "--vertical",
                req.vertical,
                "--rounds",
                str(req.rounds),
                "--algorithm",
                req.algorithm,
                "--mu",
                str(req.mu),
                "--local-epochs",
                str(req.local_epochs),
                "--min-clients",
                str(min_clients),
                "--dropout-prob",
                str(req.dropout_prob),
                "--server-address",
                addr,
            ]
            if req.secure_aggregation:
                srv_cmd.append("--secagg")
            if req.require_signatures:
                srv_cmd.append("--require-signatures")
            srv_proc = subprocess.Popen(srv_cmd, cwd=str(ROOT))
            client_procs: list[subprocess.Popen[bytes]] = []

            if req.spawn_clients:
                time.sleep(0.8)
                for node_id in online_nodes:
                    c_cmd = [
                        sys.executable,
                        "-m",
                        "edge.fl_client",
                        "--node-id",
                        node_id,
                        "--vertical",
                        req.vertical,
                        "--server-address",
                        addr,
                    ]
                    if req.straggler_node_id == node_id and req.straggler_delay_s > 0.0:
                        c_cmd.extend(["--straggler-delay", str(req.straggler_delay_s)])
                    client_procs.append(subprocess.Popen(c_cmd, cwd=str(ROOT)))

            self._active[req.vertical] = _ActiveFederation(
                vertical=req.vertical,
                algorithm=req.algorithm,
                rounds=req.rounds,
                grpc_address=addr,
                server_proc=srv_proc,
                client_procs=client_procs,
            )
            return {
                "vertical": req.vertical,
                "status": "running",
                "grpc_address": addr,
                "rounds": req.rounds,
                "algorithm": req.algorithm,
                "online_clients": online_nodes,
                "offline_clients": req.offline_node_ids,
                "is_simulated": True,
            }

    def stop(self, vertical: Vertical) -> dict[str, Any]:
        with self._lock:
            fed = self._active.pop(vertical, None)
            if fed is None:
                return {"vertical": vertical, "stopped": False}
            for p in [*fed.client_procs, fed.server_proc]:
                if p.poll() is None:
                    p.terminate()
            for p in [*fed.client_procs, fed.server_proc]:
                if p.poll() is None:
                    try:
                        p.wait(timeout=4.0)
                    except subprocess.TimeoutExpired:
                        p.kill()
            return {"vertical": vertical, "stopped": True}

    def wait(self, vertical: Vertical, timeout_s: float = 120.0) -> int:
        fed = self._active.get(vertical)
        if fed is None:
            return 0
        rc = fed.server_proc.wait(timeout=timeout_s)
        for cp in fed.client_procs:
            if cp.poll() is None:
                try:
                    cp.wait(timeout=10.0)
                except subprocess.TimeoutExpired:
                    cp.terminate()
        return rc

    def status(self) -> dict[str, Any]:
        with self._lock:
            out: dict[str, Any] = {}
            for vertical, fed in self._active.items():
                alive = fed.server_proc.poll() is None
                out[vertical] = {
                    "running": alive,
                    "exit_code": fed.server_proc.poll(),
                    "algorithm": fed.algorithm,
                    "rounds": fed.rounds,
                    "grpc_address": fed.grpc_address,
                    "client_processes": len(fed.client_procs),
                }
            return {"federations": out, "is_simulated": True}

    def load_rounds(self, vertical: Vertical) -> list[dict[str, Any]]:
        json_path = Path(self.config.phase4.round_json_dir) / f"fl_rounds_{vertical}.json"
        if not json_path.exists():
            return []
        data = json.loads(json_path.read_text(encoding="utf-8"))
        return list(data.get("rounds_history", []))


def create_orchestrator_app(
    orchestrator: FederationOrchestrator | None = None,
    config: PlatformConfig | None = None,
) -> FastAPI:
    cfg = config or load_platform_config()
    orch = orchestrator or FederationOrchestrator(cfg)

    app = FastAPI(
        title="UrjaSetu FL Orchestration Control Plane",
        version=cfg.platform.schema_version,
        description="Starts/stops Flower gRPC federations and serves persisted round history.",
    )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "phase": cfg.platform.phase, "is_simulated": True}

    @app.post("/fl/start")
    def start_fl(req: StartFederationRequest) -> dict[str, Any]:
        try:
            return orch.start(req)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/fl/stop")
    def stop_fl(req: StopFederationRequest) -> dict[str, Any]:
        return orch.stop(req.vertical)

    @app.get("/fl/status")
    def fl_status() -> dict[str, Any]:
        return orch.status()

    @app.get("/fl/ledger")
    def fl_ledger() -> dict[str, Any]:
        ledgers = {}
        for vertical in ("energy", "industrial", "civic"):
            paused, spent, thr = orch.check_budget_paused(vertical)  # type: ignore[arg-type]
            rounds = orch.load_rounds(vertical)  # type: ignore[arg-type]
            ledgers[vertical] = {
                "rounds_completed": len(rounds),
                "epsilon_spent": round(spent, 4),
                "budget_threshold": thr,
                "budget_alert": spent >= thr,
                "paused": paused,
            }
        return {"ledgers": ledgers, "is_simulated": True}

    @app.get("/fl/audit")
    def fl_audit() -> dict[str, Any]:
        res = verify_audit_log(cfg.phase5.audit_log.path)
        return {"integrity": res.__dict__, "is_simulated": True}

    @app.get("/fl/rounds/{vertical}")
    def fl_rounds(vertical: Vertical) -> dict[str, Any]:
        rounds = orch.load_rounds(vertical)
        latest_eps = rounds[-1].get("estimated_dp_epsilon") if rounds else 0.0
        return {
            "vertical": vertical,
            "is_simulated": True,
            "rounds_completed": len(rounds),
            "cumulative_epsilon": latest_eps,
            "rounds_history": rounds,
        }

    return app


def main(argv: list[str] | None = None) -> int:
    cfg = load_platform_config()
    parser = argparse.ArgumentParser(description="UrjaSetu Flower Federation Orchestrator CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    serve_p = sub.add_parser("serve", help="Run the FastAPI FL orchestration control plane")
    serve_p.add_argument("--host", default="127.0.0.1")
    serve_p.add_argument("--port", type=int, default=cfg.ports.platform_api)

    start_p = sub.add_parser("start", help="Run a Flower federation across separate edge processes")
    start_p.add_argument("--vertical", required=True, choices=["energy", "industrial", "civic"])
    start_p.add_argument("--rounds", type=int, default=cfg.phase4.default_rounds)
    start_p.add_argument("--algorithm", choices=["fedavg", "fedprox"], default="fedavg")
    start_p.add_argument("--mu", type=float, default=0.0)
    start_p.add_argument("--dropout-prob", type=float, default=0.0)
    start_p.add_argument("--offline", nargs="*", default=[])
    start_p.add_argument("--secagg", action="store_true")
    start_p.add_argument("--require-signatures", action="store_true")
    start_p.add_argument("--force-budget-override", action="store_true")
    start_p.add_argument("--no-spawn-clients", action="store_true")

    rounds_p = sub.add_parser("rounds", help="Print persisted round history JSON for a vertical")
    rounds_p.add_argument("--vertical", required=True, choices=["energy", "industrial", "civic"])

    args = parser.parse_args(argv)
    orch = FederationOrchestrator(cfg)

    if args.cmd == "serve":
        app = create_orchestrator_app(orchestrator=orch, config=cfg)
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
        return 0

    if args.cmd == "start":
        req = StartFederationRequest(
            vertical=args.vertical,
            rounds=args.rounds,
            algorithm=args.algorithm,
            mu=args.mu,
            dropout_prob=args.dropout_prob,
            offline_node_ids=args.offline,
            spawn_clients=not args.no_spawn_clients,
            secure_aggregation=args.secagg,
            require_signatures=args.require_signatures,
            force_budget_override=args.force_budget_override,
        )
        info = orch.start(req)
        print(json.dumps(info, indent=2), flush=True)
        rc = orch.wait(args.vertical)
        print(json.dumps({"vertical": args.vertical, "exit_code": rc, "rounds": len(orch.load_rounds(args.vertical))}, indent=2))
        return rc

    if args.cmd == "rounds":
        print(json.dumps(orch.load_rounds(args.vertical), indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
