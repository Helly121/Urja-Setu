"""Unit tests for sensors/control.py FastAPI endpoints and FaultRegistry."""

import asyncio
import httpx

from sensors.control import FaultRegistry, create_control_app
from sensors.schemas import FaultCommand, FaultInjectionRequest


def test_fault_registry_expiry_and_validation() -> None:
    reg = FaultRegistry()
    reg.inject(
        FaultInjectionRequest(
            vertical="industrial",
            node_id="IND-AMR-TEX01",
            device_id="MTR-TEX-01",
            fault="overload",
            duration=30.0,
        ),
        now_s=100.0,
    )
    assert reg.get_active_fault("industrial", "IND-AMR-TEX01", "MTR-TEX-01", now_s=115.0) == "overload"
    assert reg.get_active_fault("industrial", "IND-AMR-TEX01", "MTR-TEX-01", now_s=131.0) is None


def test_control_api_inject_list_clear() -> None:
    broadcasted: list[FaultCommand] = []
    app = create_control_app(command_broadcaster=broadcasted.append)

    async def _exercise() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            health = await client.get("/health")
            assert health.status_code == 200
            assert health.json()["is_simulated"] is True

            bad = await client.post(
                "/inject",
                json={
                    "vertical": "energy",
                    "node_id": "NR",
                    "device_id": "MTR-NR-001",
                    "fault": "nonexistent_fault",
                    "duration": 10,
                },
            )
            assert bad.status_code == 400

            resp = await client.post(
                "/inject",
                json={
                    "vertical": "civic",
                    "node_id": "CIV-AMR-CITY01",
                    "device_id": "JNC-RAJKAMAL",
                    "fault": "road_block",
                    "duration": 60,
                },
            )
            assert resp.status_code == 200
            assert resp.json()["fault"] == "road_block"
            assert len(broadcasted) == 1 and broadcasted[0].action == "inject"

            listed = await client.get("/faults")
            assert listed.status_code == 200
            assert len(listed.json()) == 1

            cleared = await client.delete(
                "/inject",
                params={"vertical": "civic", "node_id": "CIV-AMR-CITY01", "device_id": "JNC-RAJKAMAL"},
            )
            assert cleared.status_code == 200
            assert cleared.json()["cleared"] is True
            after = await client.get("/faults")
            assert after.json() == []

    asyncio.run(_exercise())
