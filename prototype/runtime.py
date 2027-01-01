"""Per-port workers. The only object eligible for replication is Summary."""

import json
import secrets
import sqlite3
import threading
import time
from collections import deque
from contextlib import closing, suppress
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from security.audit import AuditLogger

from .device import FIELDS, OPS, USB, ZONES, Board, Virtual, encode, parse
from .model import ROOT, Features, contributions, directory, load
from .wireless import VirtualWireless, Wireless


class Summary(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    zone: Literal["industrial", "energy"]
    source: Literal["virtual", "physical"]
    ts: int = Field(gt=0)
    state: int = Field(ge=0, le=3)
    rule: Literal[
        "ok", "sensor", "manual", "stall", "timeout", "hot", "vibration", "current"
    ]
    prediction: Literal["normal", "warning", "unavailable"]
    reason: Literal[
        "vibration",
        "peak",
        "speed",
        "instability",
        "temperature",
        "trend",
        "voltage",
        "current",
        "power",
        "change",
        "none",
    ]
    severity: int = Field(ge=0, le=100)
    drift: int = Field(ge=0, le=100)
    version: str = Field(pattern=r"^(uncalibrated|synthetic-v1|[a-f0-9]{64})$")
    p95: float = Field(ge=0, le=60000)

    @model_validator(mode="after")
    def scope(self):
        if (
            self.zone == "industrial"
            and self.state > 1
            or self.source == "physical"
            and self.version == "synthetic-v1"
        ):
            raise ValueError("scope")
        return self


class Store:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.history = {}
        self.rejected = 0
        self.accepted = 0
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS summaries(zone TEXT,ts INTEGER,body TEXT,PRIMARY KEY(zone,ts))"
            )
            # A noisy or continuously connected zone must not evict the
            # other zone's replay window or its duplicate timestamp guard.
            for zone in ZONES:
                rows = db.execute(
                    "SELECT ts,body FROM summaries WHERE zone=? ORDER BY ts DESC LIMIT 120",
                    (zone,),
                ).fetchall()
                for timestamp, body in reversed(rows):
                    summary = Summary.model_validate_json(body)
                    if zone != summary.zone or timestamp != summary.ts:
                        raise ValueError("stored scope")
                    self.history.setdefault(zone, deque(maxlen=120)).append(
                        summary.model_dump()
                    )

    def accept(self, body, zone, source, now=None):
        x = Summary.model_validate(body)
        if (
            x.zone != zone
            or x.source != source
            or abs((now or time.time()) * 1000 - x.ts) > 5000
        ):
            raise ValueError("expired or scope")
        with self.lock:
            rows = self.history.setdefault(zone, deque(maxlen=120))
            if rows and rows[-1]["ts"] >= x.ts:
                raise ValueError("replay")
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute(
                    "INSERT INTO summaries VALUES(?,?,?)",
                    (zone, x.ts, x.model_dump_json()),
                )
            rows.append(x.model_dump())
            self.accepted += 1


class Edge:
    def __init__(self, zone, source, store, port=None, root=ROOT, clock=time.time):
        self.zone, self.source, self.store, self.port, self.root, self.clock = (
            zone,
            source,
            store,
            port,
            root,
            clock,
        )
        self.radio = None
        if source == "physical" and port and port.startswith("wifi:"):
            self.radio = Wireless(root, zone, port[5:])
        elif source == "virtual" and port == "wifi":
            self.radio = VirtualWireless(zone)
        self.board: Board | None = self.radio or (
            Virtual(zone, self.elapsed) if source == "virtual" else None
        )
        self.rtt = deque(maxlen=120)
        self.last_error = None
        self.audit = AuditLogger(root / f"{source}-{zone}.log")
        self.db = root / (source + ".db")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS samples(zone TEXT,ts REAL,frame TEXT)"
            )
        self.lock = threading.RLock()
        self.features = Features()
        self.model, self.version = load(root, zone, source)
        self.traces = {
            name: deque(maxlen=60) for name in FIELDS[zone] if name != "reserved"
        }
        self.times = deque(maxlen=512)
        self.warnings = deque(maxlen=60)
        self.frame = self.pending = self.challenge = None
        self.previous_state = None
        self.prior_challenge = None
        self.events = deque(maxlen=50)
        self.impacts = {}
        self.decision = None
        self.expected = None
        self.confirmed = None
        self.until = None
        self.reconnects = 0
        self.last = "waiting for sync"
        self.errors = self.samples = self.gaps = 0
        self.online = False
        self.history = []
        h = directory(root, zone, source) / "history.jsonl"
        if h.exists():
            self.history = [
                json.loads(line) for line in h.read_text().splitlines()[-8:]
            ]

    def elapsed(self):
        # A wall-clock correction must never extend a command grant or heartbeat.
        return time.monotonic() if self.clock is time.time else self.clock()

    def log(self, action, **info):
        with self.lock:
            entry = self.audit.append(
                actor=self.zone,
                action=action,
                fl_round=0,
                checksum=self.version,
                details=dict(source=self.source, **info),
            )
            self.events.appendleft(
                dict(
                    id=entry["index"],
                    ts=entry["ts"],
                    action=action,
                    op=info.get("op"),
                    result=info.get("result"),
                    state=info.get("state"),
                )
            )

    def set_scene(self, scene, seconds):
        with self.lock:
            if self.source != "virtual":
                raise ValueError("virtual only")
            self.board.scene = scene
            self.until = (
                self.elapsed() + seconds if seconds and scene != "normal" else None
            )
            self.log("scenario", result=scene)

    def recommend(self, summary):
        # Recommendations can only remove power. An episode ends when its
        # warning clears or the output configuration changes.
        if summary.rule != "ok" or summary.prediction != "warning" or not summary.state:
            self.decision = None
            return
        op = "shed" if self.zone == "energy" and summary.state & 2 else "off"
        if self.decision and self.decision["state"] == summary.state:
            return
        self.decision = dict(
            id=secrets.token_hex(12),
            op=op,
            reason=summary.reason,
            state=summary.state,
            ts=summary.ts,
            status="open",
        )
        self.log("recommended", op=op, result=summary.reason)

    def fresh(self, nonce):
        # Overlap refreshes to tolerate a polling interval. Any use, state
        # transition or new handshake invalidates the entire grant.
        now = self.elapsed()
        if (
            not self.online
            or not self.challenge
            or self.pending
            or not 0 <= now - self.received <= 1.6
        ):
            return False
        if nonce == self.challenge:
            return 0 <= now - self.issued <= 6
        return bool(
            self.prior_challenge
            and nonce == self.prior_challenge[0]
            and 0 <= now - self.prior_challenge[1] <= 6
        )

    def review(self, source, nonce, decision, answer):
        with self.lock:
            d = self.decision
            if (
                source != self.source
                or not d
                or d["id"] != decision
                or d["status"] != "open"
                or not self.fresh(nonce)
                or answer not in ("approve", "decline")
            ):
                self.log("review rejected")
                raise ValueError("inactive decision")
            if answer == "approve":
                self.approve(source, nonce, d["op"])
                d["status"] = "pending"
            else:
                self.log("declined", op=d["op"])
                d["status"] = "declined"
                self.challenge = None

    def approve(self, source, nonce, op):
        with self.lock:
            if (
                source != self.source
                or op not in OPS[self.zone]
                or not self.fresh(nonce)
            ):
                self.log("rejected")
                raise ValueError("stale or invalid")
            if op.startswith("on") and (
                self.frame[8] != "ok" or not self.frame[6] & int(op[-1])
            ):
                self.log("interlocked", op=op)
                raise ValueError("interlocked")
            self.log("approved", op=op, seq=self.frame[3], boot=self.frame[2])
            self.challenge = None
            self.pending = (op, self.elapsed())
            self.last = op + " pending"

    def disconnect(self, category="transport"):
        with self.lock:
            self.online = False
            self.decision = self.expected = self.confirmed = None
            self.challenge = self.pending = None
            self.errors += 1
            self.last = "link lost · output unknown"
            self.last_error = category
            self.rtt.clear()
            if self.radio:
                self.radio.drop()
            elif self.source == "physical" and self.board:
                board, self.board = self.board, None
                with suppress(OSError):
                    board.close()
            try:
                self.log("link lost", result=category)
            except (OSError, sqlite3.Error):
                self.last_error = "storage"

    def tick(self, stopping=None):
        try:
            if self.until and self.elapsed() >= self.until:
                with self.lock:
                    if self.until and self.elapsed() >= self.until:
                        self.set_scene("normal", 0)
            if self.board is None:
                self.board = USB(self.port)
            x = parse(self.board.read(), self.zone)
            with self.lock:
                self.process(x, stopping)
        except (
            ValueError,
            OSError,
            TimeoutError,
            sqlite3.Error,
            TypeError,
            RecursionError,
            OverflowError,
        ) as exc:
            # Only persist a closed diagnostic category, never a packet or exception text.
            if (
                isinstance(exc, TimeoutError)
                and self.radio
                and self.radio.stream is None
                and not self.online
            ):
                return  # Waiting for the next authenticated connection.
            category = (
                "storage"
                if isinstance(exc, sqlite3.Error)
                else "transport"
                if isinstance(exc, OSError)
                else "protocol"
            )
            self.disconnect(category)

    def process(self, x, stopping):
        now = self.elapsed()
        _, zone, boot, seq, t, state, enabled, health, rule, values = x
        if self.frame and boot == self.frame[2]:
            if seq <= self.frame[3] or t <= self.frame[4]:
                raise ValueError("replayed")
            gap = seq - self.frame[3] - 1
            self.gaps += gap
            if gap or now - self.received > 1.8:
                self.online = False
        else:
            self.online = False
        if not self.online:
            if self.frame:
                self.reconnects += 1
            self.decision = self.expected = self.confirmed = None
        # A prior ACK can precede its telemetry by one sample. Compare
        # against the acknowledged mask for consecutive operator commands.
        reviewed_mask = self.expected
        if reviewed_mask is None and self.frame:
            reviewed_mask = self.frame[5]
        if self.online and self.frame[5] != state:
            self.confirmed = None
        if self.expected is not None:
            self.confirmed = state == self.expected
            self.log(
                "telemetry match" if self.confirmed else "output changed", state=state
            )
            self.expected = None
        op = "ping" if self.online else "sync"
        if self.pending:
            act, at = self.pending
            # Consent for starting or rearming applies only to the reviewed
            # output, switch, sensor and interlock state. Always allow stopping.
            unchanged = state == reviewed_mask and x[6:9] == self.frame[6:9]
            if (
                self.online
                and 0 <= now - at < 1.6
                and (unchanged or act in ("off", "shed"))
            ):
                op = act
            else:
                if self.decision and self.decision["status"] == "pending":
                    self.decision["status"] = "expired"
                self.log("expired", op=act)
                self.last = act + " expired"
            self.pending = None
        if stopping and stopping.is_set():
            op = "off"
        packet = encode([1, zone, boot, seq, op])
        sent = time.perf_counter_ns()
        response = self.board.exchange(packet)
        elapsed_ms = (time.perf_counter_ns() - sent) / 1e6
        ack = parse(response, zone, True)
        if ack[2:4] != [boot, seq]:
            raise ValueError("ack mismatch")
        if ack[4] == "ack" and (
            (op in ("sync", "off", "reset") and ack[5])
            or (op == "shed" and ack[5] & ~(state & 1))
            or (op.startswith("on") and ack[5] != (state | int(op[-1])))
        ):
            raise ValueError("contradictory acknowledgement")
        if op != "ping":
            self.expected = ack[5] if ack[4] == "ack" else None
            self.confirmed = None
            if self.decision and self.decision["status"] == "pending":
                self.decision["status"] = ack[4]
            self.last = f"{op} · {ack[4]} · mask {ack[5]}"
            self.log("response", op=op, result=ack[4], state=ack[5], boot=boot, seq=seq)
        if op in ("sync", "ping") and ack[4] != "ack":
            raise ValueError("handshake")
        self.rtt.append(elapsed_ms)
        self.received = now
        self.frame = x
        self.online = True
        snapshot = (state, enabled, health, rule)
        unchanged = self.challenge and op == "ping" and snapshot == self.previous_state
        if not unchanged or now - self.issued >= 4:
            self.prior_challenge = (self.challenge, self.issued) if unchanged else None
            self.challenge = secrets.token_hex(16)
            self.issued = now
        self.previous_state = snapshot
        self.samples += 1
        timestamp = self.clock()
        with self.store.lock, closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "INSERT INTO samples VALUES(?,?,?)", (zone, timestamp, json.dumps(x))
            )
        v = self.features.extract(x)
        for name, value in zip(FIELDS[zone], values):
            if name in self.traces:
                if v is None or op == "sync":
                    self.traces[name].clear()
                if v is not None:
                    self.traces[name].append(value)
        reason = "none"
        prediction = "unavailable"
        z = 0.0
        self.impacts = {}
        if v is not None and self.model:
            start = time.perf_counter_ns()
            self.impacts = contributions(self.model, state, v)
            reason = max(self.impacts, key=self.impacts.get)
            z = self.impacts[reason]
            self.times.append((time.perf_counter_ns() - start) / 1e6)
            prediction = "warning" if z >= 4 else "normal"
            self.warnings.append(z >= 4)
        summary = Summary(
            zone=zone,
            source=self.source,
            ts=int(timestamp * 1000),
            state=state,
            rule=rule,
            prediction=prediction,
            reason=reason,
            severity=min(100, round(z * 10)),
            drift=round(100 * sum(self.warnings) / max(1, len(self.warnings))),
            version=self.version,
            p95=float(np.percentile(self.times, 95)) if self.times else 0.0,
        )
        self.store.accept(summary.model_dump(), zone, self.source, timestamp)
        self.recommend(summary)

    def details(self):
        with self.lock:
            valid = self.online and self.elapsed() - self.received < 2.5
            return dict(
                online=valid,
                lastError=self.last_error,
                events=list(self.events),
                impacts=self.impacts if valid else {},
                decision=dict(self.decision) if self.decision and valid else None,
                confirmed=self.confirmed if valid else None,
                seq=self.frame[3] if self.frame else None,
                deviceMs=self.frame[4] if self.frame else None,
                ageMs=round(1000 * (self.elapsed() - self.received))
                if self.frame
                else None,
                reconnects=self.reconnects,
                until=round((self.clock() + self.until - self.elapsed()) * 1000)
                if self.until
                else None,
                nonce=self.challenge if valid else None,
                port=None if self.radio else self.port,
                transport="wifi"
                if self.radio
                else "usb"
                if self.source == "physical"
                else "virtual",
                identity=self.radio.identity if self.radio else self.zone,
                authErrors=self.radio.auth_errors if self.radio else 0,
                ackMs=round(self.rtt[-1], 3) if valid and self.rtt else None,
                ackP95=round(float(np.percentile(self.rtt, 95)), 3)
                if valid and self.rtt
                else None,
                ack=self.last,
                enabled=self.frame[6] if self.frame else 0,
                health=self.frame[7] if self.frame else 0,
                scene=self.board.scene if self.source == "virtual" else None,
                readings=dict(zip(FIELDS[self.zone], self.frame[9]))
                if self.frame
                and valid
                and self.frame[7] == (3 if self.zone == "industrial" else 1)
                else {},
                traces={name: list(trace) for name, trace in self.traces.items()}
                if valid
                else {},
                wh=self.features.wh,
                errors=self.errors,
                gaps=self.gaps,
                samples=self.samples,
                errorRate=self.errors / max(1, self.errors + self.samples),
                queue=int(bool(self.pending)),
                latency=np.percentile(self.times, [50, 95, 99]).tolist()
                if self.times
                else [],
                throughput=1000 / float(np.mean(self.times)) if self.times else None,
                training=self.history,
            )

    def run(self, stop):
        try:
            while not stop.is_set():
                self.tick(stop)
                if not self.radio and (self.source == "virtual" or not self.online):
                    stop.wait(1)
        finally:
            if self.board:
                try:
                    if self.online:
                        if self.source == "virtual":
                            time.sleep(0.01)
                        self.tick(stop)
                finally:
                    if self.board:
                        self.board.close()
