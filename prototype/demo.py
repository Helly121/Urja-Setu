"""Deterministic virtual-only rehearsal. Never opens a COM port."""

import json
import secrets
import tempfile
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from src.fl_pipeline.client import DiscomClient
from src.fl_pipeline.server import FederatedServer

from .server import ZONES, civic, create


def energy_round():
    rng = np.random.default_rng(27)

    def batch():
        x = rng.normal(size=(96, 4)).astype(np.float32)
        return {"X": x, "y": (x[:, 1] > 1).astype(np.float32)}

    clients = [
        DiscomClient(
            str(i), "Amravati", "energy", batch(), batch(), input_dim=4, seed=i
        )
        for i in range(2)
    ]
    result = FederatedServer(clients, batch(), input_dim=4).run_round(1, local_epochs=1)
    return {k: result[k] for k in ("algorithm", "client_count", "round")}


def run(root):
    keys = {k: secrets.token_hex(32) for k in ("operator", "viewer", *ZONES)}
    headers = lambda k: {"Authorization": "Bearer " + keys[k]}
    local = create("virtual", keys, dict.fromkeys(ZONES), root=root, workers=False)
    central = create("central", keys, root=root, workers=False)
    client = TestClient(local, headers=headers("operator"))
    hub = TestClient(central)
    motor, energy = local.state.edges.values()
    now = 1700000000
    for e in (motor, energy):
        e.clock = lambda: now
        e.board.clock = e.clock
        e.board.origin = now

    def step(e, op=None):
        nonlocal now
        if op:
            res = client.post(
                "/prototype/command",
                json=dict(
                    zone=e.zone,
                    source="virtual",
                    nonce=e.challenge,
                    approved=True,
                    op=op,
                ),
            )
            assert res.status_code == 200
        now += 0.2
        e.tick()
        if op:
            assert "ack" in e.last
        return local.state.store.history[e.zone][-1]

    report = {"source": "virtual · synthetic"}
    for e in (motor, energy):
        step(e)
        step(e, "reset")
        step(e)
        step(e, "on1")
    step(energy, "on2")
    assert step(motor)["prediction"] == step(energy)["prediction"] == "normal"
    report[1] = "normal"
    motor.board.scene = "vibration"
    report[2] = step(motor)["prediction"]
    assert report[2] == "warning"
    step(motor, "off")
    report[3] = motor.last
    assert motor.board.mask == 0
    energy.board.scene = "peak"
    assert step(energy)["prediction"] == "warning"
    step(energy, "shed")
    assert energy.board.mask == 1
    report[4] = energy.last
    # Simulate a lost uplink, then forward only the latest allowed snapshot.
    before = energy.samples
    for _ in range(3):
        row = step(energy)
    assert not central.state.store.history
    report[5] = {"isolated_samples": energy.samples - before}
    import time

    body = dict(row, ts=int(time.time() * 1000))

    def ingest():
        return hub.post(
            "/prototype/ingest", json=body, headers=headers("energy")
        ).status_code

    assert ingest() == 200
    report[6] = "fresh summary accepted"
    rejected = [ingest(), hub.post("/prototype/command", json={}).status_code]
    assert rejected == [422, 401]
    report[7] = rejected
    report[8] = energy_round()
    report[9] = civic(0)
    energy.board.scene = "failure"
    assert step(energy)["rule"] == "sensor" and not energy.board.mask
    energy.board.scene = "normal"
    step(energy, "reset")
    assert not energy.board.mask
    report[10] = "recovered · off"
    return report


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(run(Path(folder)), indent=2))
