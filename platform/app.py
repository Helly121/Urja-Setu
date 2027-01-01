"""
Unified FastAPI Control Plane for UrjaSetu (Phase 6).

Ties together:
  - JWT Login & 5-role RBAC (industry_operator, utility_admin, civic_authority, auditor, platform_admin)
  - Tenant-isolated REST endpoints + RBAC-filtered WebSocket (/ws/stream)
  - MQTT/HTTP EdgeOutput & Heartbeat ingestion into SQLAlchemy SQLite
  - DecisionEngine (Energy theft cases, Industrial work orders, Civic optimization plans)
  - Closed-loop Actuator execution over MQTT / simulator registry
  - Honest KPI tracker, FL orchestration, privacy ledger, audit log, attack results & benchmarks
"""

from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
import importlib.util
import logging
import json
from pathlib import Path
import sys
import threading
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from edge.schemas import EdgeOutput, NodeHeartbeat
from sensors.config import PlatformConfig, load_platform_config
from sensors.control import ActuatorRegistry, FaultRegistry
from sensors.schemas import FaultInjectionRequest, Vertical
from security.audit import verify_audit_log
from traffic.api import create_public_traffic_router
from traffic.cleanup import cleanup_expired_sessions
from traffic.config import TrafficSettings
from traffic.processing import TrafficProcessingManager
from traffic.realtime import TrafficMetricsHub
from traffic.store import TrafficSessionStore


def _load_platform_mod(alias: str, filename: str):
    key = f"urjasetu_platform_{alias}"
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, Path(__file__).resolve().parent / filename)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


_db_mod = _load_platform_mod("db", "database.py")
_auth_mod = _load_platform_mod("auth", "auth.py")
_dec_mod = _load_platform_mod("decisions", "decisions.py")
_ingest_mod = _load_platform_mod("ingest", "ingest.py")
_orch_mod = _load_platform_mod("orchestrator", "orchestrator.py")

ControlPlaneStore = _db_mod.ControlPlaneStore
LoginRequest = _auth_mod.LoginRequest
TokenResponse = _auth_mod.TokenResponse
UserClaims = _auth_mod.UserClaims
authenticate_user = _auth_mod.authenticate_user
get_current_user = _auth_mod.get_current_user
verify_websocket_user = _auth_mod.verify_websocket_user
ActuatorDispatcher = _dec_mod.ActuatorDispatcher
DecisionEngine = _dec_mod.DecisionEngine
ControlPlaneIngestor = _ingest_mod.ControlPlaneIngestor
FederationOrchestrator = _orch_mod.FederationOrchestrator
StartFederationRequest = _orch_mod.StartFederationRequest
StopFederationRequest = _orch_mod.StopFederationRequest

LOGGER = logging.getLogger(__name__)


class DecisionReviewRequest(BaseModel):
    execute: bool = False


class WebSocketHub:
    """Thread-safe, RBAC-scoped WebSocket broadcast hub."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clients: list[tuple[WebSocket, UserClaims, asyncio.AbstractEventLoop]] = []

    def register(self, ws: WebSocket, claims: UserClaims, loop: asyncio.AbstractEventLoop) -> None:
        with self._lock:
            self._clients.append((ws, claims, loop))

    def unregister(self, ws: WebSocket) -> None:
        with self._lock:
            self._clients = [(w, c, lp) for (w, c, lp) in self._clients if w is not ws]

    @staticmethod
    def _authorized_for_event(claims: UserClaims, event_type: str, data: dict[str, Any]) -> bool:
        if claims.is_admin():
            return True
        if event_type in ("security", "fl_round"):
            vertical = data.get("vertical")
            return claims.can_view_security(vertical=vertical)
        vertical = str(data.get("vertical") or data.get("command", {}).get("vertical") or "")
        node_id = str(data.get("node_id") or data.get("command", {}).get("node_id") or "")
        if not vertical or not node_id:
            return False
        return claims.can_access_node(vertical, node_id)

    def broadcast_sync(self, event_type: str, data: dict[str, Any]) -> None:
        envelope = {"type": event_type, "data": data, "is_simulated": True}
        with self._lock:
            targets = list(self._clients)
        for ws, claims, loop in targets:
            if not self._authorized_for_event(claims, event_type, data):
                continue
            try:
                asyncio.run_coroutine_threadsafe(ws.send_json(envelope), loop)
            except Exception:
                pass


def _filter_by_tenant(items: list[dict[str, Any]], claims: UserClaims) -> list[dict[str, Any]]:
    return [
        item
        for item in items
        if claims.can_access_node(str(item.get("vertical", "")), str(item.get("node_id", "")))
    ]


def create_control_plane_app(
    *,
    config: PlatformConfig | None = None,
    db_path: str | Path | None = None,
    traffic_settings: TrafficSettings | None = None,
    enable_mqtt: bool = False,
    fault_registry: FaultRegistry | None = None,
    actuator_registry: ActuatorRegistry | None = None,
    control_api_url: str | None = None,
) -> FastAPI:
    """Create the unified Phase 6 FastAPI control-plane application."""
    cfg = config or load_platform_config()
    store = ControlPlaneStore(db_path=db_path or cfg.phase6.db_path, config=cfg)
    traffic_cfg = traffic_settings or TrafficSettings.from_env()
    traffic_cfg.ensure_storage_dir()
    traffic_store = TrafficSessionStore(traffic_cfg.database_path)
    traffic_metrics_hub = TrafficMetricsHub()
    traffic_processing = TrafficProcessingManager(
        store=traffic_store,
        settings=traffic_cfg,
        on_event=traffic_metrics_hub.broadcast,
    )
    f_reg = fault_registry or FaultRegistry(cfg)
    a_reg = actuator_registry or ActuatorRegistry()
    ws_hub = WebSocketHub()

    dispatcher = ActuatorDispatcher(
        config=cfg,
        local_callback=a_reg.apply if actuator_registry is not None else None,
        control_api_url=control_api_url,
    )
    decision_engine = DecisionEngine(store=store, dispatcher=dispatcher, config=cfg)
    ingestor = ControlPlaneIngestor(
        store=store,
        decision_engine=decision_engine,
        config=cfg,
        on_ws_event=ws_hub.broadcast_sync,
    )
    orch = FederationOrchestrator(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        del app
        async def cleanup_loop() -> None:
            while True:
                await asyncio.sleep(traffic_cfg.cleanup_interval_seconds)
                try:
                    await asyncio.to_thread(cleanup_expired_sessions, traffic_store, traffic_cfg)
                except Exception:
                    LOGGER.exception("Public Traffic temporary-file cleanup failed")

        cleanup_task: asyncio.Task[None] | None = None
        try:
            traffic_processing.recover_interrupted_sessions()
            cleanup_expired_sessions(traffic_store, traffic_cfg)
            cleanup_task = asyncio.create_task(cleanup_loop(), name="public-traffic-cleanup")
            if enable_mqtt:
                try:
                    ingestor.start_mqtt()
                except Exception:
                    pass
            yield
        finally:
            if cleanup_task is not None:
                cleanup_task.cancel()
                try:
                    await cleanup_task
                except asyncio.CancelledError:
                    pass
            traffic_processing.shutdown()
            ingestor.stop_mqtt()
            traffic_store.close()
            store.close()

    app = FastAPI(
        title="UrjaSetu Privacy-Preserving Edge AI Control Plane",
        version=cfg.platform.schema_version,
        description=(
            "PS-06 unified platform API for Energy, Industrial, and Civic Edge AI "
            "(existing telemetry and actuators are simulated; Public Traffic processes only "
            "operator-supplied video sources)."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.config = cfg
    app.state.store = store
    app.state.traffic_store = traffic_store
    app.state.traffic_settings = traffic_cfg
    app.state.traffic_processing = traffic_processing
    app.state.traffic_metrics_hub = traffic_metrics_hub
    app.state.decisions = decision_engine
    app.state.ingestor = ingestor
    app.state.orchestrator = orch
    app.state.ws_hub = ws_hub
    app.state.fault_registry = f_reg
    app.state.actuator_registry = a_reg
    app.include_router(
        create_public_traffic_router(
            store=traffic_store,
            settings=traffic_cfg,
            processing=traffic_processing,
            metrics_hub=traffic_metrics_hub,
            current_user_dependency=get_current_user,
            websocket_verifier=verify_websocket_user,
            platform_config=cfg,
        )
    )

    @app.get("/health", tags=["System"])
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "phase": cfg.platform.phase,
            "is_simulated": True,
        }

    @app.post("/auth/login", response_model=TokenResponse, tags=["Auth"])
    def login(req: LoginRequest) -> TokenResponse:
        return authenticate_user(store, req.username, req.password, cfg)

    @app.get("/auth/me", tags=["Auth"])
    def auth_me(claims: UserClaims = Depends(get_current_user)) -> dict[str, Any]:
        return {
            "username": claims.username,
            "role": claims.role,
            "allowed_verticals": claims.allowed_verticals,
            "allowed_nodes": claims.allowed_nodes,
        }

    @app.post("/ingest/edge-output", tags=["Ingest"])
    def ingest_edge_output(
        payload: EdgeOutput,
        claims: UserClaims = Depends(get_current_user),
    ) -> dict[str, Any]:
        if not claims.can_access_node(payload.vertical, payload.node_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-tenant ingest denied")
        return ingestor.process_edge_output(payload)

    @app.post("/ingest/heartbeat", tags=["Ingest"])
    def ingest_heartbeat(
        payload: NodeHeartbeat,
        claims: UserClaims = Depends(get_current_user),
    ) -> dict[str, Any]:
        if not claims.can_access_node(payload.vertical, payload.node_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-tenant heartbeat denied")
        return ingestor.process_heartbeat(payload)

    @app.get("/fleet/status", tags=["Fleet"])
    def fleet_status(
        vertical: Vertical | None = Query(default=None),
        claims: UserClaims = Depends(get_current_user),
    ) -> dict[str, Any]:
        if not claims.can_view_operational():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Role cannot inspect operational fleet")
        if vertical is not None and not claims.can_access_vertical(vertical):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Role forbidden for vertical '{vertical}'")
        nodes = _filter_by_tenant(store.list_heartbeats(vertical), claims)
        devices = _filter_by_tenant(store.list_latest_devices(vertical), claims)
        return {
            "is_simulated": True,
            "role": claims.role,
            "node_count": len(nodes),
            "device_count": len(devices),
            "nodes": nodes,
            "devices": devices,
        }

    @app.get("/alerts", tags=["Alerts"])
    def list_alerts(
        vertical: Vertical | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        claims: UserClaims = Depends(get_current_user),
    ) -> dict[str, Any]:
        if not claims.can_view_operational():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Auditor cannot view tenant operational alerts")
        if vertical is not None and not claims.can_access_vertical(vertical):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Role forbidden for vertical '{vertical}'")
        items = _filter_by_tenant(store.list_alerts(vertical, limit=limit), claims)
        return {"is_simulated": True, "count": len(items), "alerts": items}

    @app.get("/decisions", tags=["Decisions"])
    def list_decisions(
        vertical: Vertical | None = Query(default=None),
        decision_status: str | None = Query(default=None, alias="status"),
        claims: UserClaims = Depends(get_current_user),
    ) -> dict[str, Any]:
        if not claims.can_view_operational():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Auditor cannot view operational decisions")
        if vertical is not None and not claims.can_access_vertical(vertical):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Role forbidden for vertical '{vertical}'")
        items = _filter_by_tenant(store.list_decisions(vertical, decision_status), claims)
        return {"is_simulated": True, "count": len(items), "decisions": items}

    def _require_decision_access(decision_id: str, claims: UserClaims) -> dict[str, Any]:
        if not claims.can_view_operational():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Auditor role is read-only")
        cur = store.get_decision(decision_id)
        if cur is None:
            raise HTTPException(status_code=404, detail=f"Decision '{decision_id}' not found")
        if not claims.can_access_node(cur["vertical"], cur["node_id"]):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Decision belongs to another tenant")
        return cur

    def _require_decision_reviewer(decision_id: str, claims: UserClaims) -> dict[str, Any]:
        cur = _require_decision_access(decision_id, claims)
        if not claims.can_approve_decision(cur["vertical"]):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{claims.role}' cannot review decisions for '{cur['vertical']}'",
            )
        return cur

    @app.post(
        "/decisions/{decision_id}/approve",
        tags=["Decisions"],
        summary="Approve a proposed decision",
        description=(
            "Requires a reviewer role authorized for the decision's vertical and tenant. "
            "Only proposed decisions can be approved; execute=true dispatches the "
            "simulated action immediately after approval."
        ),
    )
    def approve_decision(
        decision_id: str,
        req: DecisionReviewRequest | None = None,
        claims: UserClaims = Depends(get_current_user),
    ) -> dict[str, Any]:
        _require_decision_reviewer(decision_id, claims)
        execute_now = bool(req.execute) if req else False
        try:
            return decision_engine.approve_decision(
                decision_id,
                actor=claims.username,
                execute_immediately=execute_now,
                on_event=ws_hub.broadcast_sync,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post(
        "/decisions/{decision_id}/reject",
        tags=["Decisions"],
        summary="Reject a proposed decision",
        description=(
            "Requires a reviewer role authorized for the decision's vertical and tenant. "
            "Only proposed decisions can be rejected."
        ),
    )
    def reject_decision(
        decision_id: str,
        claims: UserClaims = Depends(get_current_user),
    ) -> dict[str, Any]:
        _require_decision_reviewer(decision_id, claims)
        try:
            return decision_engine.reject_decision(
                decision_id,
                actor=claims.username,
                on_event=ws_hub.broadcast_sync,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post(
        "/decisions/{decision_id}/execute",
        tags=["Decisions"],
        summary="Execute an approved decision",
        description=(
            "High-risk decisions must be approved before execution. Duplicate and "
            "out-of-order executions are rejected; actuator effects are simulated."
        ),
    )
    def execute_decision(
        decision_id: str,
        claims: UserClaims = Depends(get_current_user),
    ) -> dict[str, Any]:
        _require_decision_access(decision_id, claims)
        try:
            return decision_engine.execute_decision(
                decision_id,
                actor=claims.username,
                on_event=ws_hub.broadcast_sync,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/cases", tags=["Cases"])
    def list_energy_cases(
        node_id: str | None = Query(default=None),
        claims: UserClaims = Depends(get_current_user),
    ) -> dict[str, Any]:
        if claims.role not in ("utility_admin", "platform_admin"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only utility_admin or platform_admin may view theft cases")
        cases = store.list_cases(node_id=node_id)
        return {"is_simulated": True, "count": len(cases), "cases": cases}

    @app.get("/kpis", tags=["KPIs"])
    def get_kpis(claims: UserClaims = Depends(get_current_user)) -> dict[str, Any]:
        if not claims.can_view_operational():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Auditor cannot access operational tenant KPIs")
        v_scope = None if claims.is_admin() else claims.allowed_verticals
        n_scope = None if claims.is_admin() else claims.allowed_nodes
        return store.compute_kpis(allowed_verticals=v_scope, allowed_nodes=n_scope)

    @app.post("/sensors/inject", tags=["Simulators"])
    def trigger_fault_injection(
        req: FaultInjectionRequest,
        claims: UserClaims = Depends(get_current_user),
    ) -> dict[str, Any]:
        if not claims.can_view_operational() or not claims.can_access_node(req.vertical, req.node_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Role cannot inject faults for this target")
        try:
            st = f_reg.inject(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if control_api_url:
            try:
                import httpx

                httpx.post(f"{control_api_url.rstrip('/')}/inject", json=req.model_dump(mode="json"), timeout=2.0)
            except Exception:
                pass
        return st.model_dump(mode="json")

    @app.post("/fl/start", tags=["Federated Learning"])
    def fl_start(
        req: StartFederationRequest,
        claims: UserClaims = Depends(get_current_user),
    ) -> dict[str, Any]:
        if not claims.can_control_fl(req.vertical):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{claims.role}' cannot start FL for vertical '{req.vertical}'",
            )
        try:
            return orch.start(req)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/fl/stop", tags=["Federated Learning"])
    def fl_stop(
        req: StopFederationRequest,
        claims: UserClaims = Depends(get_current_user),
    ) -> dict[str, Any]:
        if not claims.can_control_fl(req.vertical):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden FL stop for this role")
        return orch.stop(req.vertical)

    @app.get("/fl/status", tags=["Federated Learning"])
    def fl_status(claims: UserClaims = Depends(get_current_user)) -> dict[str, Any]:
        raw = orch.status()
        if claims.is_admin() or claims.is_auditor():
            return raw
        filtered = {v: info for v, info in raw["federations"].items() if claims.can_access_vertical(v)}
        return {"federations": filtered, "is_simulated": True}

    @app.get("/fl/rounds/{vertical}", tags=["Federated Learning"])
    def fl_rounds(
        vertical: Vertical,
        claims: UserClaims = Depends(get_current_user),
    ) -> dict[str, Any]:
        if not (claims.can_access_vertical(vertical) or claims.can_view_security(vertical=vertical)):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden FL rounds for this vertical")
        rounds = orch.load_rounds(vertical)
        latest_eps = rounds[-1].get("estimated_dp_epsilon") if rounds else 0.0
        return {
            "vertical": vertical,
            "is_simulated": True,
            "rounds_completed": len(rounds),
            "cumulative_epsilon": latest_eps,
            "rounds_history": rounds,
        }

    @app.get("/security/ledger", tags=["Security & Audit"])
    def security_ledger(claims: UserClaims = Depends(get_current_user)) -> dict[str, Any]:
        if not claims.can_view_security():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Role cannot inspect privacy ledger")
        target_verticals = (
            ("energy", "industrial", "civic")
            if claims.role in ("auditor", "platform_admin")
            else ("energy",)
        )
        ledgers = {}
        for v in target_verticals:
            paused, spent, thr = orch.check_budget_paused(v)  # type: ignore[arg-type]
            rounds = orch.load_rounds(v)  # type: ignore[arg-type]
            ledgers[v] = {
                "rounds_completed": len(rounds),
                "epsilon_spent": round(spent, 4),
                "budget_threshold": thr,
                "budget_alert": spent >= thr,
                "paused": paused,
            }
        return {"ledgers": ledgers, "is_simulated": True}

    @app.get("/security/audit", tags=["Security & Audit"])
    def security_audit(claims: UserClaims = Depends(get_current_user)) -> dict[str, Any]:
        if claims.role not in ("auditor", "platform_admin"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only auditor or platform_admin can inspect audit logs")
        res = verify_audit_log(cfg.phase5.audit_log.path)
        entries: list[dict[str, Any]] = []
        audit_p = Path(cfg.phase5.audit_log.path)
        if audit_p.exists():
            entries = [json.loads(line) for line in audit_p.read_text(encoding="utf-8").splitlines() if line.strip()][-50:]
        return {"integrity": res.__dict__, "recent_entries": entries, "is_simulated": True}

    @app.get("/security/attack-results", tags=["Security & Audit"])
    def security_attack_results(claims: UserClaims = Depends(get_current_user)) -> dict[str, Any]:
        if claims.role not in ("auditor", "platform_admin"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only auditor or platform_admin can inspect attack results")
        p = Path(cfg.phase5.attack_demo.output_path)
        if not p.exists():
            raise HTTPException(status_code=404, detail="attackResults.json not generated yet")
        return json.loads(p.read_text(encoding="utf-8"))

    @app.get("/benchmarks", tags=["Benchmarks"])
    def get_benchmarks(claims: UserClaims = Depends(get_current_user)) -> dict[str, Any]:
        if not (claims.role in ("auditor", "platform_admin") or claims.can_view_operational()):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
        v_path = Path(cfg.phase3.output_path)
        edge_path = Path(cfg.edge.benchmark.models_dir if hasattr(cfg.edge.benchmark, "models_dir") else cfg.edge.benchmarks_path)
        vertical_data = json.loads(v_path.read_text(encoding="utf-8")) if v_path.exists() else {}
        edge_data = json.loads(edge_path.read_text(encoding="utf-8")) if edge_path.exists() else {}
        if claims.role not in ("auditor", "platform_admin"):
            # Keep only allowed verticals in benchmark summaries
            verticals_block = vertical_data.get("verticals", {})
            vertical_data["verticals"] = {
                k: v for k, v in verticals_block.items() if claims.can_access_vertical(k)
            }
        return {"vertical_benchmarks": vertical_data, "edge_onnx_benchmarks": edge_data, "is_simulated": True}

    @app.websocket("/ws/stream")
    async def ws_stream(websocket: WebSocket) -> None:
        try:
            claims = verify_websocket_user(websocket, cfg)
        except ValueError as exc:
            await websocket.close(code=1008, reason=str(exc))
            return
        await websocket.accept()
        loop = asyncio.get_running_loop()
        ws_hub.register(websocket, claims, loop)
        await websocket.send_json(
            {
                "type": "connected",
                "data": {"username": claims.username, "role": claims.role},
                "is_simulated": True,
            }
        )
        try:
            while True:
                msg = await websocket.receive_text()
                if msg.strip().lower() == "ping":
                    await websocket.send_json({"type": "pong", "is_simulated": True})
        except WebSocketDisconnect:
            ws_hub.unregister(websocket)
        except Exception:
            ws_hub.unregister(websocket)

    return app


def main(argv: list[str] | None = None) -> int:
    cfg = load_platform_config()
    parser = argparse.ArgumentParser(description="UrjaSetu Unified FastAPI Control Plane")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=cfg.ports.platform_api)
    parser.add_argument("--no-mqtt", action="store_true")
    args = parser.parse_args(argv)

    app = create_control_plane_app(config=cfg, enable_mqtt=not args.no_mqtt)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
