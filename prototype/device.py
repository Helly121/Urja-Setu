"""USB and Wi-Fi wire codec and deterministic, clock-injectable software-in-the-loop boards."""

import json
import random
import time
from typing import Protocol

import serial
from serial.tools import list_ports

ZONES = ("industrial", "energy")
FIELDS = {
    "industrial": ("rms_g", "peak_g", "rpm", "temp_c"),
    "energy": ("volts", "ma", "mw", "reserved"),
}
FAULTS = ("ok", "manual", "sensor", "hot", "stall", "current", "vibration", "timeout")
SCENES = (
    "normal",
    "failure",
    "disconnect",
    "missing",
    "invalid",
    "malformed",
    "reject",
    "delay",
)
SPECIAL = {
    "industrial": ("vibration", "heat", "unstable", "stall"),
    "energy": ("peak", "overcurrent", "unexpected"),
}
OPS = {
    "industrial": ("reset", "on1", "off"),
    "energy": ("reset", "on1", "on2", "shed", "off"),
}


def ports():
    return [p.device for p in list_ports.comports()]


def encode(values):
    return (json.dumps(values, separators=(",", ":"), allow_nan=False) + "\n").encode()


def parse(line, zone, ack=False):
    if not line.endswith(b"\n") or len(line) > 256:
        raise ValueError("frame")
    x = json.loads(line)
    if type(x) != list or len(x) != (6 if ack else 10) or x[:2] != [1, zone]:
        raise ValueError("identity")
    cap = 1 if zone == "industrial" else 3
    for i in [0, 2, 3, 5] if ack else [0, 2, 3, 4, 5, 6, 7]:
        if type(x[i]) != int or not 0 <= x[i] <= 0xFFFFFFFF:
            raise ValueError("integer")
    if not x[3] or x[5] > cap:
        raise ValueError("state")
    if ack:
        if x[4] not in ("ack", "unsafe", "expired", "offline", "unsupported", "scope"):
            raise ValueError("ack")
    else:
        if x[6] > cap or x[7] > (3 if cap == 1 else 1) or x[8] not in FAULTS:
            raise ValueError("health")
        if (
            x[5] & ~x[6]
            or (x[5] and x[8] != "ok")
            or (x[8] == "ok" and x[7] != (3 if cap == 1 else 1))
        ):
            raise ValueError("inconsistent outputs")
        bounds = (
            [(0, 4), (0, 4), (0, 100000), (-127, 125)]
            if cap == 1
            else [(0, 33), (-3300, 3300), (-110000, 110000), (0, 0)]
        )
        if (
            type(x[9]) != list
            or len(x[9]) != 4
            or any(
                type(v) not in (int, float) or not lo <= v <= hi
                for v, (lo, hi) in zip(x[9], bounds)
            )
        ):
            raise ValueError("range")
        if cap == 3 and abs(x[9][0] * x[9][1] - x[9][2]) > 1:
            raise ValueError("power")
    return x


class Board(Protocol):
    def read(self) -> bytes: ...
    def exchange(self, packet: bytes) -> bytes: ...
    def close(self) -> None: ...


class USB:
    def __init__(self, port):
        if port not in ports():
            raise OSError("port unavailable")
        self.io = serial.Serial(port, 115200, timeout=1.4, write_timeout=0.2)
        self.io.reset_input_buffer()
        self.starting = True

    def read(self):
        # Some USB bridges reset the ESP32 when opened. Skip boot diagnostics
        # only before the first packet, never substitute data on timeout.
        if self.starting:
            self.starting = False
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                line = self.io.read_until(size=257)
                if line.startswith(b"["):
                    return line
            raise TimeoutError
        return self.io.read_until(size=257)

    def exchange(self, packet):
        self.io.write(packet)
        self.io.timeout = 0.4
        try:
            return self.read()
        finally:
            self.io.timeout = 1.4

    def close(self):
        self.io.close()


class Virtual:
    def __init__(self, zone, clock=time.monotonic, seed=27):
        self.zone = zone
        self.motor = zone == "industrial"
        self.rng = random.Random(seed)
        self.boot = self.rng.getrandbits(32)
        self.scene = "normal"
        self.clock = clock
        self.origin = clock()
        self.reported = self.contact = self.started = 0
        self.seq = self.used = self.mask = 0
        self.enabled = 1 if self.motor else 3
        self.fault = "sensor"
        self.synced = False
        self.unsafe = False

    def now(self):
        return int((self.clock() - self.origin) * 1000)

    def trip(self, reason):
        self.mask = 0
        self.used = self.seq
        self.fault = reason

    def guard(self):
        if self.synced and self.now() - self.contact >= 3000:
            self.synced = False
            self.trip("timeout")
        if self.mask & ~self.enabled:
            self.trip("manual")

    def read(self):
        self.guard()
        s = self.scene
        if s == "disconnect":
            raise OSError("unplugged")
        noise = self.rng.gauss
        health = 3 if self.motor else 1
        reason = None
        if self.motor:
            a = abs(noise(0.12 if self.mask else 0.009, 0.003))
            rpm = max(0, round(noise(1800, 25))) if self.mask else 0
            if s == "vibration":
                a = 0.55
            if s == "unstable":
                rpm = 850 if self.seq % 2 else 2800
            if s == "stall":
                rpm = 0
                if self.mask and self.now() - self.started >= 2200:
                    reason = "stall"
            temp = 61 if s == "heat" else noise(29 + 2 * self.mask, 0.12)
            if temp >= 55:
                reason = "hot"
            values = [a, a * 2.4, rpm, temp]
        else:
            volts = noise(5, 0.015)
            ma = noise((self.mask & 1) * 110 + (self.mask >> 1) * 145, 1)
            if s == "peak" and self.mask:
                ma += 175
            if s == "unexpected":
                ma += 80
            if s == "overcurrent":
                ma = 610
            if ma >= 500:
                reason = "current"
            values = [volts, ma, volts * ma, 0]
        if s == "failure":
            health = 0
            reason = "sensor"
        self.unsafe = reason not in (None, "stall")
        if reason:
            self.trip(reason)
        self.seq += 1
        self.reported = self.now()
        if s == "missing":
            return b""
        if s == "malformed":
            return b"{\n"
        if s == "invalid":
            values[0] = -100
        return encode(
            [
                1,
                self.zone,
                self.boot,
                self.seq,
                self.reported,
                self.mask,
                self.enabled,
                health,
                self.fault,
                values,
            ]
        )

    def exchange(self, packet):
        self.guard()
        try:
            _, _, _, ticket, op = json.loads(packet)
            if type(op) != str:
                return b""
        except (ValueError, TypeError):
            return b""
        status = "ack"
        now = self.now()
        if (
            packet != encode([1, self.zone, self.boot, ticket, op])
            or type(ticket) != int
        ):
            status = "scope"
        elif (
            not self.seq
            or ticket != self.seq
            or ticket == self.used
            or now - self.reported >= 900
        ):
            status = "expired"
        else:
            self.used = ticket
            if op == "sync":
                self.mask = 0
                self.synced = True
            elif not self.synced:
                status = "offline"
            elif op == "off":
                self.mask = 0
            elif op == "ping":
                pass
            elif op == "reset":
                if self.unsafe or self.mask:
                    status = "unsafe"
                else:
                    self.fault = "ok"
            elif op == "shed" and not self.motor:
                self.mask &= 1
            elif op in OPS[self.zone]:
                bit = 1 if op == "on1" else 2
                if (
                    self.fault != "ok"
                    or not self.enabled & bit
                    or self.scene == "reject"
                ):
                    status = "unsafe"
                else:
                    if not self.mask:
                        self.started = now
                    self.mask |= bit
            else:
                status = "unsupported"
            if status == "ack":
                self.contact = now
        if self.scene == "delay":
            time.sleep(0.41)  # ACK arrives after the host's 400 ms deadline
            return b""
        return encode([1, self.zone, self.boot, ticket, status, self.mask])

    def close(self):
        self.guard()
