"""Per-port workers. The only object eligible for replication is Summary."""

import json
import secrets
import sqlite3
import threading
import time
from collections import deque
from contextlib import closing
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from security.audit import AuditLogger

from .device import Board, FIELDS, OPS, USB, Virtual, encode, parse
from .model import ROOT, Features, directory, load, score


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
            for zone, body in db.execute(
                "SELECT zone,body FROM (SELECT * FROM summaries ORDER BY ts DESC LIMIT 240) ORDER BY ts"
            ):
                summary = Summary.model_validate_json(body)
                if zone != summary.zone:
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
        self.board: Board | None = Virtual(zone, clock) if source == "virtual" else None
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
        self.previous_rule = None
        self.last = "waiting for sync"
        self.errors = self.samples = self.gaps = 0
        self.online = False
        self.history = []
        h = directory(root, zone, source) / "history.jsonl"
        if h.exists():
            self.history = [
                json.loads(line) for line in h.read_text().splitlines()[-8:]
            ]

    def log(self, action, **info):
        self.audit.append(
            actor=self.zone,
            action=action,
            fl_round=0,
            checksum=self.version,
            details=dict(source=self.source, **info),
        )

    def approve(self, source, nonce, op):
        with self.lock:
            if (
                source != self.source
                or op not in OPS[self.zone]
                or not self.online
                or not self.challenge
                or nonce != self.challenge
                or self.pending
                or self.clock() - self.received > 1.6
                or not 0 <= self.clock() - self.issued <= 6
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
            self.pending = (op, self.clock())
            self.last = op + " pending"

    def disconnect(self):
        with self.lock:
            self.online = False
            self.challenge = self.pending = None
            self.errors += 1
            self.last = "link lost · output unknown"
            self.log("link lost")
            if self.source == "physical" and self.board:
                self.board.close()
                self.board = None

    def tick(self, stopping=None):
        try:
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
        ):
            self.disconnect()

    def process(self, x, stopping):
        now = self.clock()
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
        op = "ping" if self.online else "sync"
        if self.pending:
            act, at = self.pending
            if self.online and 0 <= now - at < 1.6:
                op = act
            else:
                self.log("expired", op=act)
                self.last = act + " expired"
            self.pending = None
        if stopping and stopping.is_set():
            op = "off"
        packet = encode([1, zone, boot, seq, op])
        ack = parse(self.board.exchange(packet), zone, True)
        if ack[2:4] != [boot, seq]:
            raise ValueError("ack mismatch")
        if ack[4] == "ack" and (
            (op in ("sync", "off", "reset") and ack[5])
            or (op == "shed" and ack[5] & 2)
            or (op.startswith("on") and not ack[5] & int(op[-1]))
        ):
            raise ValueError("contradictory acknowledgement")
        if op != "ping":
            self.last = f"{op} · {ack[4]} · mask {ack[5]}"
            self.log("response", op=op, result=ack[4], state=ack[5], boot=boot, seq=seq)
        if op in ("sync", "ping") and ack[4] != "ack":
            raise ValueError("handshake")
        self.received = now
        self.frame = x
        self.online = True
        if (
            not self.challenge
            or op == "sync"
            or now - self.issued > 5
            or (self.previous_rule != rule)
        ):
            self.challenge = secrets.token_hex(16)
            self.issued = now
        self.previous_rule = rule
        self.samples += 1
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO samples VALUES(?,?,?)", (zone, now, json.dumps(x)))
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
        if v is not None and self.model:
            start = time.perf_counter_ns()
            z, reason = score(self.model, state, v)
            self.times.append((time.perf_counter_ns() - start) / 1e6)
            prediction = "warning" if z >= 4 else "normal"
            self.warnings.append(z >= 4)
        summary = Summary(
            zone=zone,
            source=self.source,
            ts=int(now * 1000),
            state=state,
            rule=rule,
            prediction=prediction,
            reason=reason,
            severity=min(100, round(z * 10)),
            drift=round(100 * sum(self.warnings) / max(1, len(self.warnings))),
            version=self.version,
            p95=float(np.percentile(self.times, 95)) if self.times else 0.0,
        )
        self.store.accept(summary.model_dump(), zone, self.source, now)

    def details(self):
        with self.lock:
            valid = self.online and self.clock() - self.received < 2.5
            return dict(
                online=valid,
                nonce=self.challenge if valid else None,
                port=self.port,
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
                if self.source == "virtual" or not self.online:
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
