"""Mutual TLS over actual TCP loopback. No physical connections or credentials."""

import json
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from prototype.device import ZONES, encode, parse
from prototype.provision import directory, issue, provision
from prototype.server import create
from prototype.wireless import VirtualWireless, line


def wait_for(predicate, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.04)
    raise AssertionError("wireless condition timed out")


def test_wireless_two_zones():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as folder:
        keys = {"viewer": "v" * 32, "operator": "o" * 32}
        app = create("virtual", keys, dict.fromkeys(ZONES, "wifi"), root=Path(folder))
        edges = app.state.edges
        with TestClient(app) as client:
            client.headers["authorization"] = "Bearer " + keys["operator"]
            wait_for(lambda: all(e.online for e in edges.values()))

            def apply(op):
                for z, e in edges.items():
                    data = {
                        "zone": z,
                        "source": "virtual",
                        "op": op,
                        "approved": True,
                        "nonce": e.challenge,
                    }
                    assert (
                        client.post("/prototype/command", json=data).status_code == 200
                    )
                    assert (
                        client.post("/prototype/command", json=data).status_code == 409
                    )
                wait_for(
                    lambda: all(
                        e.last.startswith(op + " · ack") for e in edges.values()
                    )
                )

            apply("reset")
            wait_for(lambda: all(e.frame[8] == "ok" for e in edges.values()))
            apply("on1")
            wait_for(lambda: all(e.confirmed for e in edges.values()))
            data = client.get("/prototype/status").json()
            for z in ZONES:
                detail = data["devices"][z]
                assert detail["transport"] == "wifi" and detail["online"]
                assert 0 < detail["ackMs"] < 400 and detail["ackP95"] > 0
                assert (
                    detail["readings"] and data["history"][z][-1]["source"] == "virtual"
                )
                assert data["history"][z][-1]["state"] == 1
            assert "prototype_ack_p95_ms" in client.get("/prototype/metrics").text
            viewer = client.get(
                "/prototype/status",
                headers={"Authorization": "Bearer " + keys["viewer"]},
            )
            assert viewer.json()["devices"] == {} and "readings" not in viewer.text
            edge = edges["industrial"]
            previous = edge.challenge
            edge.set_scene("disconnect", 0)
            wait_for(lambda: not edge.online)
            assert not edge.challenge and not edge.radio.peer.mask
            assert edges["energy"].online
            edge.set_scene("normal", 0)
            wait_for(lambda: edge.online and edge.reconnects)
            assert edge.frame[5] == 0 and edge.frame[8] == "timeout"
            with pytest.raises(ValueError):
                edge.approve("virtual", previous, "on1")
            with pytest.raises(ValueError):
                edge.approve("virtual", edge.challenge, "on1")
        for edge in edges.values():
            assert not edge.radio.peer.mask and edge.radio.listener.fileno() == -1


@pytest.mark.parametrize("zone", ZONES)
def test_provisioning(zone, tmp_path):
    config = issue(tmp_path, zone, "unit-1", "192.168.20.1", 9443)
    folder = directory(tmp_path, zone, "unit-1")
    for file in folder.iterdir():
        assert config["key"] not in file.read_text()
    with pytest.raises(FileExistsError):
        issue(tmp_path, zone, "unit-1", "192.168.20.1", 9443)
    with pytest.raises(ValueError):
        directory(tmp_path, zone, "../escape")

    class Port:
        packet = None

        def read_until(self, size):
            return (b"SAVED " if self.packet else b"PROVISION ") + zone.encode() + b"\n"

        def write(self, packet):
            self.packet = packet

        def flush(self):
            pass

    link = Port()
    with pytest.raises(ValueError):
        provision(link, dict(config, zone="wrong"), "lab", "test-only")
    assert link.packet is None
    provision(link, config, "lab", "test-only")
    assert len(link.packet) <= 4095
    assert json.loads(link.packet)["id"] == "unit-1"


def test_untrusted_peer_and_wrong_pin():
    board = VirtualWireless("industrial")
    other = VirtualWireless("energy")
    try:
        with ThreadPoolExecutor() as pool:
            # Trust the correct laptop but present a different board's client key.
            other.client.load_verify_locations(
                cadata=ssl.DER_cert_to_PEM_cert(
                    board.client.get_ca_certs(binary_form=True)[0]
                )
            )
            future = pool.submit(board.read)
            with socket.create_connection(board.address, timeout=2) as raw:
                try:
                    with other.client.wrap_socket(
                        raw, server_hostname=board.host
                    ) as stream:
                        stream.recv(1)
                except ssl.SSLError:
                    pass
            with pytest.raises(ssl.SSLError):
                future.result()
            assert board.auth_errors == 1 and board.stream is None

            board.pin = "0" * 64
            future = pool.submit(board.read)
            with board.connect(), pytest.raises(ssl.SSLError):
                future.result()
            assert board.auth_errors == 2 and board.stream is None
    finally:
        board.close()
        other.close()


def test_deadline_and_framing():
    a, b = socket.socketpair()
    with a, b:
        a.sendall(b"no newline")
        with pytest.raises(TimeoutError):
            line(b, 0.03)
        a.sendall(b"x" * 256)
        with pytest.raises(ValueError):
            line(b, 0.2)


def test_tls12_wire_compatibility():
    board = VirtualWireless("energy")
    board.client.maximum_version = ssl.TLSVersion.TLSv1_2
    try:
        with ThreadPoolExecutor() as pool:
            future = pool.submit(board.read)
            with board.connect() as peer:
                frame = board.peer.read()
                peer.sendall(frame)
                assert future.result() == frame
                x = parse(frame, "energy")
                future = pool.submit(
                    board.exchange, encode([1, "energy", x[2], x[3], "sync"])
                )
                peer.sendall(board.peer.exchange(line(peer, 0.4)))
                assert parse(future.result(), "energy", True)[4:] == ["ack", 0]
    finally:
        board.close()


def test_physical_profile_loopback_fixture(tmp_path):
    # Exercise physical selection with a temporary, isolated test CA and socket.
    from prototype.device import Virtual
    from prototype.wireless import context, save

    config = issue(tmp_path, "industrial", "fixture", "127.0.0.1", 0)
    folder = directory(tmp_path, "industrial", "fixture")
    save(folder / "peer.pem", config["cert"].encode())
    save(folder / "peer.key", config["key"].encode())
    ctx = context(False, folder)
    ctx.maximum_version = ssl.TLSVersion.TLSv1_2
    keys = {"viewer": "v" * 32, "operator": "o" * 32}
    app = create(
        "physical", keys, {"industrial": "wifi:fixture"}, root=tmp_path, workers=False
    )
    edge = app.state.edges["industrial"]
    assert not isinstance(edge.board, VirtualWireless)
    emulator = Virtual("industrial")
    with TestClient(app) as client, ThreadPoolExecutor() as pool:
        tick = pool.submit(edge.tick)
        with (
            socket.create_connection(edge.radio.address, timeout=2) as raw,
            ctx.wrap_socket(raw, server_hostname=config["host"]) as stream,
        ):
            stream.sendall(emulator.read())
            request = line(stream, 0.9)
            assert json.loads(request)[-1] == "sync"
            stream.sendall(emulator.exchange(request))
            tick.result()
            assert edge.online and edge.details()["identity"] == "fixture"
            response = client.post(
                "/prototype/command",
                headers={"Authorization": "Bearer " + keys["operator"]},
                json={
                    "source": "virtual",
                    "op": "reset",
                    "approved": True,
                    "zone": "industrial",
                    "nonce": edge.challenge,
                },
            )
            assert response.status_code == 409 and edge.pending is None
            edge.approve("physical", edge.challenge, "reset")
            time.sleep(0.02)
            tick = pool.submit(edge.tick)
            stream.sendall(emulator.read())
            assert json.loads(line(stream, 0.9))[-1] == "reset"
            # Suppress the ACK. This must close the connection without retrying.
            tick.result(timeout=2)
            assert (
                not edge.online and edge.challenge is None and edge.pending is None
            )
            assert edge.radio.stream is None
    with pytest.raises(FileNotFoundError):
        create(
            "physical", keys, {"energy": "wifi:fixture"}, root=tmp_path, workers=False
        )


def test_virtual_client_rejects_wrong_server_pin():
    board = VirtualWireless("industrial")
    board.server_pin = "0" * 64
    try:
        with ThreadPoolExecutor() as pool:
            future = pool.submit(board.read)
            with pytest.raises(ssl.SSLError):
                board.connect()
            with pytest.raises(OSError):
                future.result()
    finally:
        board.close()
