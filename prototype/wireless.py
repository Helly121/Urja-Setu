"""One mutual-TLS stream per device. Virtual peers use ephemeral loopback PKI."""

import hashlib
import json
import socket
import ssl
import tempfile
import time
from pathlib import Path

from .device import Virtual
from .provision import directory, issue, save


def context(server, folder):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cafile=str(folder / "ca.pem"))
    role = "edge" if server else "peer"
    ctx.load_cert_chain(str(folder / (role + ".pem")), str(folder / (role + ".key")))
    return ctx


def check_pin(sock, expected):
    if hashlib.sha256(sock.getpeercert(binary_form=True)).hexdigest() != expected:
        raise ssl.SSLError("Unexpected peer")


def line(sock, seconds, limit=256):
    # One absolute deadline, including partial reads. No pipelining in v1.
    deadline = time.monotonic() + seconds
    packet = bytearray()
    while len(packet) < limit:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        sock.settimeout(remaining)
        chunk = sock.recv(limit - len(packet))
        if not chunk:
            raise ConnectionError
        packet.extend(chunk)
        if b"\n" in packet:
            if packet.index(10) != len(packet) - 1:
                raise ValueError("extra data")
            return bytes(packet)
    raise ValueError("oversize")


class Wireless:
    def __init__(self, root, zone, identity):
        folder = directory(root, zone, identity)
        config = json.loads((folder / "listener.json").read_text())
        if config["zone"] != zone or config["id"] != identity:
            raise ValueError("Wrong wireless profile")
        self.identity = identity
        self.pin = config["pin"]
        self.ctx = context(True, folder)
        self.listener = socket.create_server((config["ip"], config["port"]), backlog=1)
        self.listener.settimeout(1)
        self.address = self.listener.getsockname()
        self.stream = None
        self.auth_errors = 0

    def read(self):
        if self.stream is None:
            raw, _ = self.listener.accept()
            with raw:
                raw.settimeout(3)
                raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                try:
                    stream = self.ctx.wrap_socket(raw, server_side=True)
                    try:
                        check_pin(stream, self.pin)
                    except OSError:
                        stream.close()
                        raise
                except ssl.SSLError:
                    self.auth_errors += 1
                    raise
                self.stream = stream
        return line(self.stream, 1.6)

    def exchange(self, packet):
        start = time.monotonic()
        self.stream.settimeout(0.4)
        self.stream.sendall(packet)
        return line(self.stream, 0.4 - (time.monotonic() - start))

    def drop(self):
        if self.stream is not None:
            self.stream.close()
            self.stream = None

    def close(self):
        self.drop()
        self.listener.close()


class VirtualWireless(Wireless):
    """No physical profiles, ports or keys are used for the emulator."""

    def __init__(self, zone):
        self.peer = Virtual(zone)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = issue(root, zone, "virtual", "127.0.0.1", 0)
            folder = directory(root, zone, "virtual")
            save(folder / "peer.pem", config["cert"].encode())
            save(folder / "peer.key", config["key"].encode())
            self.client = context(False, folder)
            self.host, self.server_pin = config["host"], config["pin"]
            super().__init__(root, zone, "virtual")

    @property
    def scene(self):
        return self.peer.scene

    @scene.setter
    def scene(self, name):
        self.peer.scene = name

    def connect(self):
        with socket.create_connection(self.address, timeout=2) as raw:
            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock = self.client.wrap_socket(raw, server_hostname=self.host)
        try:
            check_pin(sock, self.server_pin)
            return sock
        except OSError:
            sock.close()
            raise

    def emulate(self, stop):
        while not stop.is_set():
            try:
                with self.connect() as sock:
                    while not stop.is_set():
                        start = time.monotonic()
                        frame = self.peer.read()
                        if not frame:
                            break
                        sock.settimeout(0.4)
                        sock.sendall(frame)
                        request = line(sock, 0.9, 127)
                        reply = self.peer.exchange(request)
                        if not reply:
                            break
                        sock.sendall(reply)
                        stop.wait(max(0, 1 - (time.monotonic() - start)))
            except (OSError, ValueError):
                pass
            finally:
                self.peer.synced = False
                self.peer.trip("timeout")
            stop.wait(0.5)
