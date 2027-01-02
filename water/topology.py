from __future__ import annotations

from typing import Any


_ASSETS = [
    ("SRC-WARDHA-01", "Upper Wardha / Simbhora conceptual source", "water_source", None, None, 8, 45),
    ("WTP-TAPOVAN-01", "Tapovan conceptual treatment plant", "treatment_plant", None, None, 22, 45),
    ("MBR-AMR-01", "Master Balancing Reservoir", "master_reservoir", None, 20000.0, 39, 45),
    ("ESR-NORTH-01", "North illustrative ESR", "esr", "ZONE-NORTH", 900.0, 61, 13),
    ("ESR-EAST-01", "East illustrative ESR", "esr", "ZONE-EAST", 900.0, 78, 34),
    ("ESR-SOUTH-01", "South illustrative ESR", "esr", "ZONE-SOUTH", 900.0, 63, 78),
    ("GSR-CENTRAL-01", "Central illustrative GSR", "gsr", "ZONE-CENTRAL", 1800.0, 62, 45),
    ("GSR-WEST-01", "West illustrative GSR", "gsr", "ZONE-WEST", 1800.0, 42, 83),
    ("PUMP-TRANSFER-01", "MBR transfer pumping station", "pump_station", None, None, 49, 45),
    ("PUMP-BOOST-NORTH", "North zone booster station", "pump_station", "ZONE-NORTH", None, 71, 17),
    ("PUMP-BOOST-SOUTH", "South zone booster station", "pump_station", "ZONE-SOUTH", None, 72, 75),
]

_ZONE_ROWS = [
    ("ZONE-NORTH", "North illustrative zone", "ESR-NORTH-01", 82.0, 3.2),
    ("ZONE-CENTRAL", "Central illustrative zone", "GSR-CENTRAL-01", 105.0, 3.4),
    ("ZONE-EAST", "East illustrative zone", "ESR-EAST-01", 76.0, 3.1),
    ("ZONE-SOUTH", "South illustrative zone", "ESR-SOUTH-01", 94.0, 3.3),
    ("ZONE-WEST", "West illustrative zone", "GSR-WEST-01", 71.0, 3.0),
    ("ZONE-PERI", "Peri-urban illustrative zone", "GSR-CENTRAL-01", 64.0, 2.9),
]


def initial_assets() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for asset_id, name, kind, zone_id, capacity, x, y in _ASSETS:
        result.append({
            "asset_id": asset_id,
            "name": name,
            "asset_type": kind,
            "zone_id": zone_id,
            "capacity_m3": capacity,
            "status": "normal",
            "location": {"x": x, "y": y, "illustrative": True},
            "source_type": "simulated",
            "is_simulated": True,
        })
    return result


def initial_zones() -> list[dict[str, Any]]:
    return [
        {"zone_id": zid, "name": name, "reservoir_id": reservoir,
         "base_demand_m3h": demand, "nominal_pressure_bar": pressure,
         "description": "Illustrative simulation zone; not an official municipal boundary.",
         "source_type": "simulated", "is_simulated": True}
        for zid, name, reservoir, demand, pressure in _ZONE_ROWS
    ]


def initial_pipelines() -> list[dict[str, Any]]:
    edges = [
        ("PIPE-SOURCE-WTP", "SRC-WARDHA-01", "WTP-TAPOVAN-01", 900.0),
        ("PIPE-WTP-MBR", "WTP-TAPOVAN-01", "MBR-AMR-01", 760.0),
        ("PIPE-MBR-TRANSFER", "MBR-AMR-01", "PUMP-TRANSFER-01", 420.0),
        ("PIPE-TRANSFER-NORTH", "PUMP-TRANSFER-01", "ESR-NORTH-01", 160.0),
        ("PIPE-TRANSFER-EAST", "PUMP-TRANSFER-01", "ESR-EAST-01", 180.0),
        ("PIPE-TRANSFER-SOUTH", "PUMP-TRANSFER-01", "ESR-SOUTH-01", 220.0),
        ("PIPE-TRANSFER-CENTRAL", "PUMP-TRANSFER-01", "GSR-CENTRAL-01", 120.0),
        ("PIPE-TRANSFER-WEST", "PUMP-TRANSFER-01", "GSR-WEST-01", 240.0),
        ("PIPE-NORTH-ZONE", "ESR-NORTH-01", "PUMP-BOOST-NORTH", 90.0),
        ("PIPE-CENTRAL-ZONE", "GSR-CENTRAL-01", "ZONE-CENTRAL", 100.0),
        ("PIPE-EAST-ZONE", "ESR-EAST-01", "ZONE-EAST", 110.0),
        ("PIPE-SOUTH-ZONE", "ESR-SOUTH-01", "PUMP-BOOST-SOUTH", 130.0),
        ("PIPE-WEST-ZONE", "GSR-WEST-01", "ZONE-WEST", 150.0),
        ("PIPE-PERI-ZONE", "GSR-CENTRAL-01", "ZONE-PERI", 170.0),
        ("PIPE-NORTH-DIST", "PUMP-BOOST-NORTH", "ZONE-NORTH", 90.0),
        ("PIPE-SOUTH-DIST", "PUMP-BOOST-SOUTH", "ZONE-SOUTH", 130.0),
    ]
    return [{"pipeline_id": pid, "source_asset_id": src, "destination_asset_id": dst,
             "length_m": length, "diameter_mm": 250.0, "status": "normal",
             "source_type": "simulated", "is_simulated": True}
            for pid, src, dst, length in edges]


def initial_sensors() -> list[dict[str, Any]]:
    sensors: list[dict[str, Any]] = []
    for asset in initial_assets():
        aid, kind = asset["asset_id"], asset["asset_type"]
        sensor_kinds: list[tuple[str, str]] = []
        if kind in {"master_reservoir", "esr", "gsr"}:
            sensor_kinds += [("level", "%"), ("flow_in", "m3/h"), ("flow_out", "m3/h")]
        if kind == "treatment_plant":
            sensor_kinds += [("treated_flow", "m3/h"), ("ph", "pH"), ("turbidity", "NTU"), ("chlorine", "mg/L")]
        if kind == "pump_station":
            sensor_kinds += [("pump_status", "state"), ("pump_flow", "m3/h"), ("pump_energy", "kWh")]
        if kind == "water_source":
            sensor_kinds += [("source_flow", "m3/h")]
        for sensor_type, unit in sensor_kinds:
            sensors.append({"sensor_id": f"S-{aid}-{sensor_type.upper()}", "asset_id": aid,
                            "sensor_type": sensor_type, "unit": unit, "status": "online",
                            "source_type": "simulated", "is_simulated": True})
    for zone in initial_zones():
        for sensor_type, unit in (("zone_demand", "m3/h"), ("zone_supply", "m3/h"), ("pressure", "bar")):
            sensors.append({"sensor_id": f"S-{zone['zone_id']}-{sensor_type.upper()}",
                            "asset_id": zone["reservoir_id"], "zone_id": zone["zone_id"],
                            "sensor_type": sensor_type, "unit": unit, "status": "online",
                            "source_type": "simulated", "is_simulated": True})
    for pipeline in initial_pipelines():
        for sensor_type, unit in (("pipeline_flow", "m3/h"), ("pressure_upstream", "bar"), ("pressure_downstream", "bar")):
            sensors.append({"sensor_id": f"S-{pipeline['pipeline_id']}-{sensor_type.upper()}",
                            "asset_id": pipeline["source_asset_id"], "pipeline_id": pipeline["pipeline_id"],
                            "sensor_type": sensor_type, "unit": unit, "status": "online",
                            "source_type": "simulated", "is_simulated": True})
    return sensors


def topology_payload() -> dict[str, Any]:
    assets = initial_assets()
    return {"source_type": "simulated", "is_simulated": True,
            "notice": "Illustrative Amravati water-network digital twin. Locations, capacities and boundaries are not official municipal data.",
            "assets": assets, "zones": initial_zones(), "pipelines": initial_pipelines(), "sensors": initial_sensors()}
