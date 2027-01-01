"""State-conditioned robust normal profiles. No lifetime estimation."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import numpy as np

from .device import ZONES, Virtual, parse

ROOT = Path(".prototype")
CONFIG = {
    "industrial": (
        ["vibration", "peak", "speed", "instability", "temperature", "trend"],
        [0.02, 0.05, 95, 90, 3, 0.6],
        2,
    ),
    "energy": (["voltage", "current", "power", "change"], [0.09, 9, 45, 55], 4),
}
VERSION = re.compile(r"[0-9a-f]{64}")


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Features:
    def __init__(self):
        self.last = None
        self.wh = 0.0

    def extract(self, x):
        _, zone, boot, seq, t, state, _, health, fault, (a, b, c, d) = x
        old = self.last
        self.last = None
        if health != (3 if zone == "industrial" else 1):
            return None
        self.last = x
        dt = (t - old[4]) / 1000 if old and old[2] == boot and old[3] + 1 == seq else 0
        continuous = 0 < dt <= 2
        same = continuous and old[5] == state
        if zone == "industrial":
            return [
                a,
                b,
                c,
                abs(c - old[9][2]) if same else 0,
                d,
                (d - old[9][3]) / dt if same else 0,
            ]
        if continuous:
            self.wh += (c + old[9][2]) * dt / 7200000
        return [a, b, c, (c - old[9][2]) / dt if same else 0]


def synthetic(zone, seed=27):
    for state in range(CONFIG[zone][2]):
        tick = 0
        board = Virtual(zone, lambda: tick, seed + state)
        board.fault = "ok"
        board.mask = state
        for tick in range(1, 151):
            yield parse(board.read(), zone)


def fit(zone, rows, source):
    names, floor, count = CONFIG[zone]
    groups = [[] for _ in range(count)]
    f = Features()
    h = hashlib.sha256()
    for x in rows:
        x = parse((json.dumps(x) + "\n").encode(), zone)
        v = f.extract(x)
        if v is None or x[8] != "ok":
            raise ValueError("only healthy normal frames")
        h.update(json.dumps(x).encode())
        groups[x[5]].append(v)
    profiles = []
    for values in groups:
        if len(values) < 60:
            raise ValueError("need 60 healthy frames per state")
        m = np.median(values, axis=0)
        scale = np.maximum(
            floor, 1.4826 * np.median(np.abs(np.array(values) - m), axis=0)
        )
        profiles.append([m.tolist(), scale.tolist()])
    return dict(
        schema=1,
        zone=zone,
        source=source,
        features=names,
        profiles=profiles,
        rows=sum(map(len, groups)),
        dataset=h.hexdigest(),
    )


def directory(root, zone, source):
    return root / source / zone


def load(root, zone, source, version=None):
    path = directory(root, zone, source)
    if version is None:
        if not (path / "active").exists():
            return (
                (fit(zone, synthetic(zone), "virtual"), "synthetic-v1")
                if source == "virtual"
                else (None, "uncalibrated")
            )
        version = (path / "active").read_text().strip()
    if not VERSION.fullmatch(version):
        raise ValueError("version")
    data = (path / (version + ".json")).read_bytes()
    if digest(data) != version:
        raise ValueError("checksum")
    m = json.loads(data)
    if (m["schema"], m["zone"], m["source"], m["features"]) != (
        1,
        zone,
        source,
        CONFIG[zone][0],
    ):
        raise ValueError("incompatible")
    return m, version


def contributions(m, state, v):
    center, scale = m["profiles"][state]
    z = np.abs((np.asarray(v) - center) / scale)
    return dict(zip(m["features"], z.tolist()))


def score(m, state, v):
    impacts = contributions(m, state, v)
    reason = max(impacts, key=impacts.get)
    return impacts[reason], reason


def export(path, m):
    import onnx
    import onnxruntime as ort
    from onnx import TensorProto
    from onnx import helper as h

    # Generic graph keeps fitted profiles local, supplied as runtime inputs.
    dims = [len(m["features"])]
    inp = lambda name: h.make_tensor_value_info(name, TensorProto.FLOAT, dims)
    graph = h.make_graph(
        [
            h.make_node("Sub", ["x", "center"], ["delta"]),
            h.make_node("Div", ["delta", "scale"], ["std"]),
            h.make_node("Abs", ["std"], ["z"]),
        ],
        "profile",
        [inp(n) for n in ("x", "center", "scale")],
        [inp("z")],
    )
    model = h.make_model(graph, opset_imports=[h.make_opsetid("", 17)], ir_version=9)
    onnx.checker.check_model(model)
    onnx.save(model, str(path))
    session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    timings = []
    for i, x in enumerate(synthetic(m["zone"], 77)):
        state = x[5]
        v = Features().extract(x)
        args = dict(
            zip(
                ("x", "center", "scale"),
                map(lambda a: np.array(a, np.float32), [v, *m["profiles"][state]]),
            )
        )
        start = time.perf_counter_ns()
        result = session.run(None, args)[0]
        timings.append((time.perf_counter_ns() - start) / 1e6)
        np.testing.assert_allclose(
            result.max(), score(m, state, v)[0], rtol=1e-4, atol=0.0001
        )
    return dict(
        zip(("p50", "p95", "p99"), np.percentile(timings, [50, 95, 99]).tolist()),
        throughput=1000 / float(np.mean(timings)),
        onnx_sha=digest(path.read_bytes()),
    )


def train(zone, source, root=ROOT, since=0, track=False):
    path = directory(root, zone, source)
    path.mkdir(parents=True, exist_ok=True)
    if source == "physical":
        if not since or track:
            raise ValueError(
                "physical requires --since UNIX_SECONDS and local-only tracking"
            )
        with closing(sqlite3.connect(root / "physical.db")) as db, db:
            rows = (
                json.loads(r[0])
                for r in db.execute(
                    "SELECT frame FROM samples WHERE zone=? AND ts>=? ORDER BY rowid",
                    (zone, since),
                )
            )
            m = fit(zone, rows, source)
    else:
        m = fit(zone, synthetic(zone), source)
    data = json.dumps(m, sort_keys=True, allow_nan=False).encode()
    version = digest(data)
    graph = path / (version + ".onnx")
    stats = export(graph, m)
    if source == "virtual":
        f = Features()
        scores = [score(m, x[5], f.extract(x))[0] for x in synthetic(zone, 177)]
        stats["synthetic_normal_alert_rate"] = sum(s >= 4 for s in scores) / len(scores)
    (path / (version + ".json")).write_bytes(data)
    record = dict(
        version=version,
        source=source,
        rows=m["rows"],
        created=int(time.time()),
        **stats,
    )
    with (path / "history.jsonl").open("a") as file:
        print(json.dumps(record), file=file)
    if track:
        import mlflow
        import onnx

        uri = "sqlite:///" + (root / "mlflow.db").resolve().as_posix()
        mlflow.set_tracking_uri(uri)
        mlflow.set_registry_uri(uri)
        mlflow.set_experiment("synthetic-" + zone)
        with mlflow.start_run():
            mlflow.log_params({"version": version, "dataset": m["dataset"]})
            mlflow.log_metrics({k: v for k, v in stats.items() if isinstance(v, float)})
            mlflow.log_artifact(str(path / (version + ".json")))
            mlflow.onnx.log_model(
                onnx.load(str(graph)),
                "profile",
                registered_model_name="synthetic-" + zone,
            )
    return record


def approve(zone, source, version, root=ROOT):
    load(root, zone, source, version)
    path = directory(root, zone, source)
    tmp = path / "active.tmp"
    tmp.write_text(version)
    os.replace(tmp, path / "active")
    with (path / "approvals.log").open("a") as out:
        print(time.time(), version, file=out)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["train", "approve", "rollback"])
    p.add_argument("zone", choices=ZONES)
    p.add_argument("--source", choices=["virtual", "physical"], default="virtual")
    p.add_argument("--since", type=float)
    p.add_argument("--version")
    p.add_argument("--mlflow", action="store_true")
    a = p.parse_args()
    if a.action == "train":
        print(
            json.dumps(train(a.zone, a.source, since=a.since, track=a.mlflow), indent=2)
        )
    elif a.version:
        approve(a.zone, a.source, a.version)
    else:
        p.error("--version required")
