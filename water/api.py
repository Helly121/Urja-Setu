from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query

from water.schemas import AlertAction, SimulationControl, SimulationScenario, SimulationSpeed
from water.simulator import WaterSimulationManager
from water.store import WaterStore


def create_water_router(store: WaterStore, manager: WaterSimulationManager,
                        current_user_dependency: Callable[..., Any]) -> APIRouter:
    router = APIRouter(prefix="/api/water", tags=["AquaSetu Water"])

    def reader(claims=Depends(current_user_dependency)):
        if not claims.can_access_node("civic", "WATER-AMRAVATI"):
            raise HTTPException(status_code=403, detail="Civic water access is required")
        return claims

    def operator(claims=Depends(reader)):
        if claims.role not in {"platform_admin", "civic_authority"}:
            raise HTTPException(status_code=403, detail="Civic authority or platform admin role is required")
        return claims

    @router.get("/overview")
    def overview(_=Depends(reader)):
        state = manager.status()
        topology = store.topology()
        return {"simulation": state, "analytics": state.get("analytics", {}),
                "assets": topology["assets"], "zones": topology["zones"],
                "pipelines": topology["pipelines"],
                "alerts": store.list_alerts(20), "is_simulated": True}

    @router.get("/topology")
    def topology(_=Depends(reader)):
        return store.topology() | {"is_simulated": True, "geographic_coordinates": False}

    @router.get("/assets")
    def assets(_=Depends(reader)):
        return store.topology()["assets"]

    @router.get("/zones")
    def zones(_=Depends(reader)):
        return store.topology()["zones"]

    @router.get("/sensors")
    def sensors(_=Depends(reader)):
        return store.topology()["sensors"]

    @router.get("/readings")
    def readings(limit: int = Query(250, ge=1, le=2000), sensor_id: str | None = None,
                 asset_id: str | None = None, _=Depends(reader)):
        return store.readings(limit=limit, sensor_id=sensor_id, asset_id=asset_id)

    @router.get("/analytics")
    def analytics(_=Depends(reader)):
        return manager.status().get("analytics", {})

    @router.get("/alerts")
    def alerts(limit: int = Query(100, ge=1, le=500), _=Depends(reader)):
        return store.list_alerts(limit)

    @router.get("/recommendations")
    def recommendations(limit: int = Query(100, ge=1, le=500), _=Depends(reader)):
        return store.recommendations(limit)

    @router.get("/simulation/status")
    def simulation_status(_=Depends(reader)):
        return manager.status()

    @router.post("/simulation/start")
    def start(body: SimulationControl, claims=Depends(operator)):
        try:
            return manager.start(scenario=body.scenario, random_seed=body.random_seed,
                                 speed=body.speed, actor=claims.username)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/simulation/pause")
    def pause(_=Depends(operator)):
        try: return manager.pause()
        except ValueError as exc: raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/simulation/resume")
    def resume(_=Depends(operator)):
        try: return manager.resume()
        except ValueError as exc: raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/simulation/stop")
    def stop(_=Depends(operator)):
        try: return manager.stop()
        except ValueError as exc: raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/simulation/reset")
    def reset(body: SimulationScenario, claims=Depends(operator)):
        return manager.reset(actor=claims.username, scenario=body.scenario)

    @router.post("/simulation/speed")
    def speed(body: SimulationSpeed, _=Depends(operator)):
        try: return manager.set_speed(body.speed)
        except ValueError as exc: raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/simulation/scenario")
    def scenario(body: SimulationScenario, _=Depends(operator)):
        try: return manager.set_scenario(body.scenario)
        except ValueError as exc: raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/alerts/{alert_id}/acknowledge")
    def acknowledge(alert_id: str, body: AlertAction, claims=Depends(operator)):
        result = store.alert_action(alert_id, "acknowledged", claims.username, body.note)
        if result is None: raise HTTPException(status_code=404, detail="Water alert not found")
        return result

    @router.post("/alerts/{alert_id}/resolve")
    def resolve(alert_id: str, body: AlertAction, claims=Depends(operator)):
        result = store.alert_action(alert_id, "resolved", claims.username, body.note)
        if result is None: raise HTTPException(status_code=404, detail="Water alert not found")
        return result

    @router.post("/alerts/{alert_id}/dismiss")
    def dismiss(alert_id: str, body: AlertAction, claims=Depends(operator)):
        if not body.note:
            raise HTTPException(status_code=422, detail="A dismissal reason is required")
        result = store.alert_action(alert_id, "dismissed", claims.username, body.note)
        if result is None: raise HTTPException(status_code=404, detail="Water alert not found")
        return result

    return router
