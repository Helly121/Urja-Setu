from sqlalchemy import create_engine
from fastapi.testclient import TestClient
import importlib.util
from pathlib import Path
import sys

from sensors.config import load_platform_config
from traffic.config import TrafficSettings
from water.simulator import WaterSimulationManager
from water.store import WaterStore


def build_manager(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'water-test.db'}", future=True)
    store = WaterStore(engine)
    manager = WaterSimulationManager(store, model_path=tmp_path / "baseline.json")
    return engine, store, manager


def test_simulator_generates_persisted_measurements_and_analytics(tmp_path):
    engine, store, manager = build_manager(tmp_path)
    try:
        status = manager.start(scenario="normal", random_seed=17, speed=10, actor="test")
        assert status["status"] == "running"
        assert manager.model.status == "trained"
        result = manager.tick()
        assert result is not None
        assert result["snapshot"]["analytics"]["water_demand_m3h"] > 0
        assert result["snapshot"]["quality"]["is_simulated"] is True
        assert store.readings(limit=100)
        assert manager.status()["tick_index"] == 1
        manager.pause()
        assert manager.tick() is None
    finally:
        engine.dispose()


def test_sustained_scenario_produces_rule_based_alert_and_recommendation(tmp_path):
    engine, store, manager = build_manager(tmp_path)
    try:
        manager.start(scenario="pipeline_leak", random_seed=31, speed=10, actor="test")
        for _ in range(3):
            manager.tick()
        alerts = store.list_alerts()
        leak = next(alert for alert in alerts if alert["anomaly_type"] == "suspected_pipeline_leak")
        assert leak["detection_method"] == "rule_based"
        assert leak["status"] == "open"
        assert any(item["alert_id"] == leak["alert_id"] for item in store.recommendations())
        assert manager.status()["analytics"]["estimated_unaccounted_water_m3h"] > 0
        pipe = next(row for row in manager.status()["last_snapshot"]["pipelines"]
                    if row["pipeline_id"] == "PIPE-MBR-TRANSFER")
        assert pipe["status"] == "leak_suspected"
        assert pipe["flow_m3h"] > 0
    finally:
        engine.dispose()


def test_quality_scenario_reports_threshold_anomaly_without_claiming_lab_status(tmp_path):
    engine, store, manager = build_manager(tmp_path)
    try:
        manager.start(scenario="water_quality", random_seed=5, speed=10, actor="test")
        manager.tick(); manager.tick()
        alert = next(item for item in store.list_alerts() if item["anomaly_type"] == "water_quality_threshold")
        assert alert["detection_method"] == "rule_based"
        assert alert["evidence"]["sensor_status"].startswith("simulated")
        assert manager.status()["analytics"]["water_quality_status"] == "threshold_review_needed"
    finally:
        engine.dispose()


def test_network_state_tracks_reservoirs_pumps_scarcity_pause_resume_and_reset(tmp_path):
    engine, store, manager = build_manager(tmp_path)
    try:
        manager.start(scenario="normal", random_seed=9, speed=10, actor="test")
        manager.tick()
        normal = manager.status()["last_snapshot"]
        assert all(pump["status"] == "on" and pump["flow_m3h"] > 0 for pump in normal["pumps"])
        assert len(normal["pipelines"]) == len(store.topology()["pipelines"])
        assert len(normal["reservoir_history"]["MBR-AMR-01"]) == 1

        manager.set_scenario("pump_failure")
        manager.tick(); manager.tick()
        failed = manager.status()["last_snapshot"]
        north_pump = next(pump for pump in failed["pumps"] if pump["asset_id"] == "PUMP-BOOST-NORTH")
        north_zone = next(zone for zone in failed["zones"] if zone["zone_id"] == "ZONE-NORTH")
        assert north_pump["status"] == "off" and north_pump["flow_m3h"] == 0
        assert north_zone["supply_m3h"] < north_zone["demand_m3h"] * .3
        assert any(alert["anomaly_type"] == "pump_failure" for alert in store.list_alerts())
        north_pipe = next(pipe for pipe in failed["pipelines"] if pipe["pipeline_id"] == "PIPE-NORTH-ZONE")
        assert north_pipe["status"] == "pump_failure"

        manager.set_scenario("summer_scarcity")
        before = manager.status()["last_snapshot"]["reservoirs"]["MBR-AMR-01"]["volume_m3"]
        manager.tick()
        scarcity = manager.status()["last_snapshot"]
        assert scarcity["analytics"]["water_supplied_m3h"] < scarcity["analytics"]["water_demand_m3h"] * .75
        assert scarcity["reservoirs"]["MBR-AMR-01"]["volume_m3"] < before

        manager.pause()
        tick = manager.status()["tick_index"]
        assert manager.tick() is None and manager.status()["tick_index"] == tick
        manager.set_speed(20)
        assert manager.status()["speed"] == 20
        manager.resume(); manager.tick()
        assert manager.status()["tick_index"] == tick + 1

        reset = manager.reset(actor="test", scenario="low_reservoir")
        assert reset["status"] == "stopped" and reset["scenario"] == "low_reservoir"
        assert reset["last_snapshot"]["reservoirs"]["MBR-AMR-01"]["level_pct"] == 18.0
    finally:
        engine.dispose()


def test_authenticated_water_api_is_civic_scoped_and_simulation_controls_work(tmp_path):
    app_key = "urjasetu_platform_app"
    app_mod = sys.modules.get(app_key)
    if app_mod is None:
        app_path = Path(__file__).resolve().parents[2] / "platform" / "app.py"
        spec = importlib.util.spec_from_file_location(app_key, app_path)
        assert spec and spec.loader
        app_mod = importlib.util.module_from_spec(spec)
        sys.modules[app_key] = app_mod
        spec.loader.exec_module(app_mod)
    settings = TrafficSettings(storage_dir=tmp_path / "traffic", model_path=tmp_path / "missing-yolo.pt")
    app = app_mod.create_control_plane_app(config=load_platform_config(), db_path=tmp_path / "control.db",
                                           traffic_settings=settings, enable_mqtt=False)
    with TestClient(app) as client:
        login = client.post("/auth/login", json={"username": "civic_officer", "password": "urjasetu-civic-auth"})
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        assert client.get("/api/water/topology", headers=headers).status_code == 200
        started = client.post("/api/water/simulation/start", headers=headers,
                              json={"scenario": "normal", "random_seed": 2, "speed": 10})
        assert started.status_code == 200, started.text
        assert client.get("/api/water/simulation/status", headers=headers).json()["status"] == "running"
        client.post("/api/water/simulation/stop", headers=headers)
        denied = client.get("/api/water/overview")
        assert denied.status_code == 403 or denied.status_code == 401
