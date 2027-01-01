import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from prototype.demo import run
from prototype.device import USB, ZONES, Virtual, encode, parse
from prototype.model import approve, fit, load, synthetic, train
from prototype.runtime import Edge, Store
from prototype.server import Forward, create
from security.audit import verify_audit_log


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def edge(tmp_path):
    return Edge(
        "industrial",
        "virtual",
        Store(tmp_path / "store.db"),
        root=tmp_path,
        clock=Clock(),
    )


def sample(e, op=None):
    if op:
        e.approve("virtual", e.challenge, op)
    e.clock.t += 1
    e.tick()


def start(e):
    sample(e)
    assert e.board.mask == 0
    sample(e, "reset")
    sample(e)
    sample(e, "on1")
    assert e.board.mask == 1


@pytest.mark.parametrize("zone", ZONES)
def test_wire(zone):
    clock = Clock()
    b = Virtual(zone, clock)

    def issue(op):
        return parse(b.exchange(encode([1, zone, b.boot, b.seq, op])), zone, True)[4]

    b.read()
    assert issue("on1") == "offline"
    for op in ["sync", "reset"]:
        b.read()
        assert issue(op) == "ack"
        assert issue("on1") == "expired"
    b.read()
    assert issue("restart") == "unsupported"
    b.read()
    clock.t += 1
    assert issue("on1") == "expired"
    b.read()
    assert issue("on1") == "ack"
    clock.t += 3
    b.read()
    assert (b.fault, b.mask) == ("timeout", 0)
    assert issue("on1") == "offline"


@pytest.mark.parametrize(
    "scene", ["missing", "invalid", "disconnect", "malformed", "delay"]
)
def test_reconnect(edge, scene):
    start(edge)
    edge.board.scene = scene
    sample(edge)
    assert not edge.online and edge.challenge is None
    edge.board.scene = "normal"
    sample(edge)
    assert edge.online and edge.board.mask == 0
    assert verify_audit_log(edge.audit.path).valid


@pytest.mark.parametrize(
    "scene,expected", [("heat", "hot"), ("failure", "sensor"), ("stall", "stall")]
)
def test_latched(edge, scene, expected):
    start(edge)
    edge.board.scene = scene
    for _ in range(3):
        sample(edge)
    assert edge.board.mask == 0 and edge.board.fault == expected
    edge.board.scene = "normal"
    sample(edge)
    assert not edge.board.mask and edge.board.fault == expected
    sample(edge, "reset")
    assert not edge.board.mask and edge.board.fault == "ok"


def test_switch(edge):
    start(edge)
    edge.board.enabled = 0
    sample(edge)
    assert edge.board.fault == "manual" and not edge.board.mask
    edge.board.enabled = 1
    sample(edge)
    with pytest.raises(ValueError):
        edge.approve("virtual", edge.challenge, "on1")


def test_shutdown_and_nonce(edge):
    start(edge)
    nonce = edge.challenge
    edge.approve("virtual", nonce, "off")
    with pytest.raises(ValueError):
        edge.approve("virtual", nonce, "on1")
    stop = threading.Event()
    stop.set()
    edge.clock.t += 1
    edge.run(stop)
    assert not edge.board.mask
    edge.clock.t += 10
    with pytest.raises(ValueError):
        edge.approve("virtual", edge.challenge, "on1")


def test_energy(tmp_path):
    e = Edge(
        "energy", "virtual", Store(tmp_path / "test.db"), root=tmp_path, clock=Clock()
    )
    start(e)
    sample(e)
    sample(e)
    assert e.features.wh > 0
    e.board.scene = "unexpected"
    sample(e)
    assert e.store.history["energy"][-1]["prediction"] == "warning"
    e.board.scene = "overcurrent"
    sample(e)
    assert e.board.mask == 0 and e.board.fault == "current"


def test_usb_codec_and_scope(monkeypatch, tmp_path):
    clock = Clock()
    b = Virtual("industrial", clock)

    class Port:
        timeout = 1
        reply = None

        def write(self, line):
            self.reply = b.exchange(line)

        def read_until(self, size):
            if self.reply:
                value, self.reply = self.reply, None
                return value
            return b.read()

        def reset_input_buffer(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr("prototype.device.ports", lambda: ["COM-test"])
    monkeypatch.setattr("prototype.device.serial.Serial", lambda *args, **kw: Port())
    e = Edge(
        "industrial", "physical", Store(tmp_path / "db"), "COM-test", tmp_path, clock
    )
    sample(e)
    assert isinstance(e.board, USB) and e.online and e.version == "uncalibrated"
    for source in ("virtual", "simulation", "replay"):
        with pytest.raises(ValueError):
            e.approve(source, e.challenge, "on1")
    with pytest.raises(ValueError):
        parse(b.read(), "energy")
    e.port = "missing"
    e.disconnect()
    sample(e)
    assert not e.online and e.board is None


KEYS = {role: role * 32 for role in ("operator", "viewer", "energy", "industrial")}


def auth(k):
    return {"Authorization": "Bearer " + KEYS[k]}


def test_api_and_privacy(tmp_path):
    app = create("virtual", KEYS, {"energy": None}, root=tmp_path, workers=False)
    e = app.state.edges["energy"]
    e.tick()
    c = TestClient(app)

    def status(k):
        return c.get("/prototype/status", headers=auth(k)).json()

    viewer = status("viewer")
    assert not viewer["devices"] and "volts" not in json.dumps(viewer)
    local = status("operator")
    assert "volts" in local["devices"]["energy"]["readings"]
    body = dict(
        zone="energy",
        source="virtual",
        nonce=local["devices"]["energy"]["nonce"],
        op="reset",
        approved=True,
    )

    def post(role="operator", **changes):
        return c.post(
            "/prototype/command", headers=auth(role), json=body | changes
        ).status_code

    assert c.post("/prototype/command", json=body).status_code == 401
    assert post("viewer") == post(approved=False) == post(zone="industrial") == 403
    assert post(source="physical") == post(op="other") == 409
    assert post() == 200 and post() == 409
    assert "prototype_p95" in c.get("/prototype/metrics", headers=auth("viewer")).text
    hub = create("central", KEYS, root=tmp_path, workers=False)
    hc = TestClient(hub)
    row = viewer["history"]["energy"][0]

    def send(role="energy", **kw):
        return hc.post(
            "/prototype/ingest", json=row | kw, headers=auth(role)
        ).status_code

    assert send("viewer") == 403
    assert send(volts=5) == send(raw={"rpm": 5}) == send(reason="123") == 422
    assert send(source="physical") == send("industrial") == send(ts=1) == 422
    assert send() == 200 and send() == 422
    assert (
        hc.post("/prototype/command", headers=auth("operator"), json=body).status_code
        == 403
    )
    assert "volts" not in hc.get("/prototype/status", headers=auth("viewer")).text
    replay = create("replay", KEYS, root=tmp_path, workers=False)
    assert not replay.state.edges and replay.state.store.history["energy"][-1] == row


def test_partition(edge):
    edge.clock.t = time.time() - 1
    edge.board.origin = edge.clock.t
    sample(edge)
    sender = Forward(
        edge.store, "https://example.invalid", {"industrial": "test"}, None
    )
    sender.client.close()
    calls = []

    def transport(req):
        calls.append(json.loads(req.content))
        if len(calls) == 1:
            raise httpx.ConnectError("partition")
        return httpx.Response(200)

    sender.client = httpx.Client(transport=httpx.MockTransport(transport))
    sender.flush()
    sample(edge)
    sender.flush()
    sender.flush()
    assert sender.count == sender.errors == 1 and calls[0]["ts"] < calls[1]["ts"]
    assert "rpm" not in json.dumps(calls)
    sender.client.close()


@pytest.mark.parametrize("z", ZONES)
def test_registry(z):
    from pathlib import Path
    from tempfile import TemporaryDirectory

    # Keep SHA-256 filenames within Windows MAX_PATH in deeply nested CI runners.
    with TemporaryDirectory(dir=".") as folder:
        check_registry(Path(folder), z)


def check_registry(tmp_path, z):
    m = train(z, "virtual", tmp_path)
    assert m["p99"] >= m["p95"] and m["throughput"] > 0
    assert load(tmp_path, z, "virtual")[1] == "synthetic-v1"
    approve(z, "virtual", m["version"], tmp_path)
    assert load(tmp_path, z, "virtual")[1] == m["version"]
    with pytest.raises(FileNotFoundError):
        approve(z, "physical", m["version"], tmp_path)
    path = tmp_path / "virtual" / z / (m["version"] + ".json")
    path.write_text("{}")
    with pytest.raises(ValueError):
        load(tmp_path, z, "virtual")
    with pytest.raises(ValueError):
        fit(z, list(synthetic(z))[:2], "physical")


def test_scenarios(tmp_path):
    report = run(tmp_path)
    assert report[8]["client_count"] == 3
    assert "current trip" in report[9]


def test_local_calibration_and_rollback():
    import sqlite3
    from contextlib import closing
    from pathlib import Path
    from tempfile import TemporaryDirectory

    # Synthetic fixture in an isolated physical schema exercises local training.
    with TemporaryDirectory(dir=".") as folder:
        root = Path(folder)
        versions = []
        with closing(sqlite3.connect(root / "physical.db")) as db:
            db.execute("CREATE TABLE samples(zone TEXT,ts REAL,frame TEXT)")
            for seed in (80, 81):
                db.executemany(
                    "INSERT INTO samples VALUES(?,?,?)",
                    [
                        ("energy", seed, json.dumps(row))
                        for row in synthetic("energy", seed)
                    ],
                )
                db.commit()
                m = train("energy", "physical", root, since=seed)
                versions.append(m["version"])
                approve("energy", "physical", versions[-1], root)
            assert versions[0] != versions[1]
            approve("energy", "physical", versions[0], root)
            assert load(root, "energy", "physical")[1] == versions[0]
            with pytest.raises(ValueError):
                train("energy", "physical", root, since=80, track=True)


def test_delayed_or_rejected_command(edge):
    start(edge)
    sample(edge, "off")
    edge.board.scene = "reject"
    sample(edge, "on1")
    assert edge.board.mask == 0 and "unsafe" in edge.last
    edge.board.scene = "normal"
    edge.approve("virtual", edge.challenge, "on1")
    edge.clock.t += 2
    edge.tick()
    assert not edge.board.mask


@pytest.mark.parametrize("op", ["reset", "on1"])
def test_changed_interlocks_invalidate_pending_approval(edge, op):
    sample(edge)
    if op == "on1":
        sample(edge, "reset")
        sample(edge)
    edge.approve("virtual", edge.challenge, op)
    edge.board.enabled = 0
    sample(edge)
    assert edge.last == op + " expired"
    edge.board.enabled = 1
    sample(edge)
    assert not edge.board.mask and edge.pending is None
    if op == "reset":
        assert edge.board.fault != "ok"


def test_manual_stop_invalidates_old_confirmation(edge):
    start(edge)
    sample(edge)
    assert edge.details()["confirmed"]
    edge.board.enabled = 0
    sample(edge)
    assert edge.details()["confirmed"] is None
    assert not edge.board.mask


def test_stop_survives_changed_interlock(edge):
    start(edge)
    sample(edge)
    edge.approve("virtual", edge.challenge, "off")
    edge.board.enabled = 0
    sample(edge)
    assert "off · ack" in edge.last and not edge.board.mask


def test_storage_failure_releases_port(edge, monkeypatch):
    closed = []
    edge.source = "physical"
    monkeypatch.setattr(edge.board, "close", lambda: closed.append(True))

    def unavailable(*args, **kwargs):
        raise OSError("storage unavailable")

    monkeypatch.setattr(edge, "log", unavailable)
    edge.disconnect()
    assert closed and edge.board is None and edge.last_error == "storage"


def test_recovery_keeps_each_zone_and_hides_unconfigured_ports(tmp_path):
    import sqlite3

    app = create("virtual", KEYS, dict.fromkeys(ZONES), root=tmp_path, workers=False)
    for edge in app.state.edges.values():
        edge.tick()
    store = app.state.store
    energy = store.history["energy"][-1]
    industrial = store.history["industrial"][-1]
    with sqlite3.connect(store.path) as db:
        for offset in range(1, 250):
            ts = max(industrial["ts"], energy["ts"]) + offset
            db.execute(
                "INSERT INTO summaries VALUES(?,?,?)",
                ("energy", ts, json.dumps(dict(energy, ts=ts))),
            )
    db.close()
    local = create("virtual", KEYS, {"energy": None}, root=tmp_path, workers=False)
    restored = local.state.store
    assert len(restored.history["energy"]) == 120
    assert restored.history["industrial"][-1] == industrial
    with pytest.raises(ValueError, match="replay"):
        restored.accept(industrial, "industrial", "virtual", industrial["ts"] / 1000)
    client = TestClient(local)
    status = client.get("/prototype/status", headers=auth("viewer")).json()
    assert set(status["history"]) == {"energy"}
    metrics = client.get("/prototype/metrics", headers=auth("viewer")).text
    assert 'zone="industrial"' not in metrics


def test_ambiguous_command_payload_cannot_approve(tmp_path):
    app = create("virtual", KEYS, {"energy": None}, root=tmp_path, workers=False)
    edge = app.state.edges["energy"]
    edge.tick()
    payload = json.dumps(dict(zone="energy", source="virtual", nonce=edge.challenge, op="reset"))
    response = TestClient(app).post(
        "/prototype/command",
        content=payload[:-1] + ',"approved":false,"approved":true}',
        headers=auth("operator"),
    )
    assert response.status_code == 400 and edge.pending is None
