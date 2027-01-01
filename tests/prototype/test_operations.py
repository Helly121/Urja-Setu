"""Two-zone only. Real API calls against isolated virtual and read-only services."""

import json
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from prototype.server import create

KEYS = {"operator": "o" * 40, "viewer": "v" * 40}


@dataclass
class Clock:
    t: float = 1700000000

    def __call__(self):
        return self.t


@pytest.fixture
def lab(tmp_path):
    app = create(
        "virtual",
        KEYS,
        {"industrial": None, "energy": None},
        root=tmp_path,
        workers=False,
    )
    clock = Clock()
    for edge in app.state.edges.values():
        edge.clock = edge.board.clock = clock
        edge.board.origin = clock()
    with TestClient(
        app, headers={"Authorization": "Bearer " + KEYS["operator"]}
    ) as client:
        yield app.state.edges, client


def sample(edge, op=None):
    if op:
        edge.approve("virtual", edge.challenge, op)
    edge.clock.t += 1
    edge.tick()
    assert edge.online


def warning(edge):
    sample(edge)
    sample(edge, "reset")
    sample(edge)
    sample(edge, "on1")
    if edge.zone == "energy":
        sample(edge, "on2")
    edge.set_scene("peak" if edge.zone == "energy" else "vibration", 0)
    sample(edge)
    assert edge.decision["status"] == "open"
    return dict(
        zone=edge.zone,
        decision=edge.decision["id"],
        source="virtual",
        nonce=edge.challenge,
        answer="approve",
    )


@pytest.mark.parametrize(
    "zone,op,result", [("industrial", "off", 0), ("energy", "shed", 1)]
)
def test_consent_and_followup(lab, zone, op, result):
    edges, client = lab
    edge = edges[zone]
    body = warning(edge)
    assert edge.decision["op"] == op
    assert max(edge.impacts.values()) >= 4
    # Operator cannot inject an alternate operation or reuse the approval.
    post = lambda payload: client.post("/prototype/review", json=payload).status_code
    assert post(body | {"op": "on1"}) == 403
    assert post(body | {"source": "physical"}) == 409
    assert post(body | {"nonce": "old"}) == 409
    assert post(body) == 200
    assert post(body) == 409
    assert edge.board.mask != result
    sample(edge)
    assert edge.board.mask == result and edge.confirmed is None
    sample(edge)
    assert edge.confirmed and edge.frame[5] == result
    assert client.get("/prototype/integrity").json()[zone]["valid"]


def test_decline_and_expiry(lab):
    edges, c = lab
    e = edges["industrial"]
    body = warning(e)
    assert (
        c.post("/prototype/review", json=body | {"answer": "decline"}).status_code
        == 200
    )
    sample(e)
    assert e.decision["status"] == "declined" and e.board.mask == 1
    e.set_scene("normal", 0)
    sample(e)
    assert e.decision is None
    assert c.post("/prototype/review", json=body).status_code == 409


def test_timed_fault_and_no_restart(lab):
    edges, c = lab
    e = edges["energy"]
    warning(e)

    def scene(seconds):
        return c.post(
            "/prototype/scenario",
            json=dict(zone="energy", scene="overcurrent", seconds=seconds),
        ).status_code

    assert scene(True) == scene(-1) == scene(10000) == 403
    assert scene(10) == 200
    for _ in range(11):
        sample(e)
    assert e.board.scene == "normal" and e.until is None
    assert not e.board.mask and e.board.fault == "current"


def test_boundary(lab):
    edges, c = lab
    body = warning(edges["industrial"])
    viewer = {"Authorization": "Bearer " + KEYS["viewer"]}
    for path in ("scenario", "review", "experiment"):
        assert (
            c.post("/prototype/" + path, json=body, headers=viewer).status_code == 403
        )
    assert c.get("/prototype/integrity", headers=viewer).status_code == 403
    summary = c.get("/prototype/status", headers=viewer).json()
    assert (
        not summary["devices"] and not summary["experiments"] and summary["denied"] == 4
    )
    assert not {
        "nonce",
        "readings",
        "impacts",
        "traces",
        "events",
        "civic",
    }.intersection(summary)
    assert set(summary["history"]["industrial"][0]) == set(summary["fields"])
    assert body["decision"] not in json.dumps(summary)
    e = edges["industrial"]
    with e.audit.path.open("a") as f:
        f.write("corrupt\n")
    assert not c.get("/prototype/integrity").json()["industrial"]["valid"]


@pytest.mark.parametrize("zone", ["industrial", "energy"])
def test_virtual_jobs(lab, zone):
    edges, c = lab
    for kind in ("benchmark", "federation"):
        r = c.post("/prototype/experiment", json={"kind": kind, "zone": zone}).json()
        assert r["source"] == "synthetic" and r["zone"] == zone
        counts = r if kind == "benchmark" else r["rounds"][-1]
        assert sum(counts[k] for k in ("tp", "tn", "fp", "fn")) == r["testRows"] == 192
        if kind == "federation":
            assert len(r["rounds"]) == 4 and r["client_count"] == 3
            assert ("speed" in r["features"]) == (zone == "industrial")
    assert (
        c.post(
            "/prototype/experiment",
            json={"kind": "benchmark", "zone": zone, "rows": []},
        ).status_code
        == 403
    )
    assert (
        c.post(
            "/prototype/experiment", json={"kind": "federation", "zone": "mixed"}
        ).status_code
        == 403
    )
    assert not edges[zone].board.mask
    assert len(c.get("/prototype/status").json()["experiments"]) == 2


@pytest.mark.parametrize("mode", ["physical", "replay", "central"])
def test_jobs_locked_outside_sil(mode, tmp_path):
    app = create(mode, KEYS, {"industrial": "invalid"}, root=tmp_path, workers=False)
    with TestClient(app, headers={"Authorization": "Bearer " + KEYS["operator"]}) as c:
        assert (
            c.post(
                "/prototype/experiment",
                json={"kind": "benchmark", "zone": "industrial"},
            ).status_code
            == 403
        )
        assert (
            c.post(
                "/prototype/scenario", json={"zone": "industrial", "scene": "heat"}
            ).status_code
            == 403
        )


def test_poll_rotation_never_reopens_consumed_grant(lab):
    edges, _ = lab
    edge = edges["industrial"]
    sample(edge)
    old = edge.challenge
    for _ in range(4):
        sample(edge)
    new = edge.challenge
    assert new != old
    edge.approve("virtual", old, "reset")
    sample(edge)
    for token in (old, new):
        with pytest.raises(ValueError):
            edge.approve("virtual", token, "on1")


def test_expiry_and_enable_change(lab):
    edges, _ = lab
    e = edges["industrial"]
    sample(e)
    old = e.challenge
    for _ in range(7):
        sample(e)
    assert not e.fresh(old)
    previous = e.challenge
    e.board.enabled = 0
    sample(e)
    assert not e.fresh(previous)


def test_watchdog_uses_elapsed_clock(tmp_path, monkeypatch):
    import time
    from prototype.runtime import Edge, Store

    edge = Edge("industrial", "virtual", Store(tmp_path / "history.db"), root=tmp_path)
    with monkeypatch.context() as m:
        steady = Clock(time.monotonic())
        m.setattr(time, "monotonic", steady)
        steady.t += 1
        edge.tick()
        assert edge.online and edge.fresh(edge.challenge)
        steady.t += 4
        assert not edge.fresh(edge.challenge)
        edge.board.guard()
        assert not edge.board.synced and edge.board.fault == "timeout"
