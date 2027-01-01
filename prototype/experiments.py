"""Isolated, labelled synthetic experiments. Never reads a deployment database."""

import json
import threading
import time
from collections import deque

import numpy as np

from src.fl_pipeline.client import DiscomClient
from src.fl_pipeline.server import FederatedServer

from .device import ZONES, Virtual, parse
from .model import CONFIG, Features, fit, score, synthetic


def examples(zone, seed):
    """Balanced operating and fault windows, independent seeds per site/split."""
    if zone not in ZONES:
        raise ValueError("unsupported experiment")
    scenes = (
        ("vibration", "unstable") if zone == "industrial" else ("peak", "unexpected")
    )
    time_s = 0
    board = Virtual(zone, lambda: time_s, seed)
    board.fault = "ok"
    board.mask = 1 if zone == "industrial" else 3
    features = Features()
    for i in range(192):
        time_s += 1
        label = (i // 12) % 2
        if i % 12 == 0:
            features = Features()
        board.scene = scenes[(i // 24) % 2] if label else "normal"
        x = parse(board.read(), zone)
        yield features.extract(x), label, board.mask


def federation(zone, rounds=4):
    # Use the same physical feature schema and a shared, public synthetic scaler.
    profile = fit(zone, synthetic(zone), "virtual")
    width = len(CONFIG[zone][0])

    def batch(seed):
        rows = list(examples(zone, seed))
        center, scale = profile["profiles"][rows[0][2]]
        values = np.asarray([r[0] for r in rows])
        return {
            "X": np.clip((values - center) / scale, -6, 6).astype(np.float32),
            "y": np.asarray([r[1] for r in rows], np.float32),
        }

    clients = [
        DiscomClient(
            f"{zone}-{i + 1}",
            f"site-{i + 1}",
            zone,
            batch(100 + i),
            batch(200 + i),
            input_dim=width,
            seed=i + 27,
        )
        for i in range(3)
    ]
    server = FederatedServer(clients, batch(999), input_dim=width)
    history = []
    for r in range(1, rounds + 1):
        rec = server.run_round(r, local_epochs=2)
        history.append(
            dict(
                round=r,
                loss=rec["test_loss"],
                f1=rec["test_f1"],
                **rec["confusion_matrix"],
            )
        )
    return dict(
        algorithm="FedAvg",
        client_count=len(clients),
        rounds=history,
        features=profile["features"],
        trainRows=sum(c.n_samples for c in clients),
        testRows=len(server.test_y),
    )


def benchmark(zone):
    m = fit(zone, synthetic(zone), "virtual")
    times = []
    counts = dict(tp=0, fp=0, tn=0, fn=0)
    for values, label, state in examples(zone, 999):
        start = time.perf_counter_ns()
        z, _ = score(m, state, values)
        times.append((time.perf_counter_ns() - start) / 1e6)
        positive = z >= 4
        counts[
            ("t" if positive == bool(label) else "f") + ("p" if positive else "n")
        ] += 1
    return dict(
        **counts,
        latency=np.percentile(times, [50, 95, 99]).tolist(),
        throughput=1000 / float(np.mean(times)),
        testRows=len(times),
    )


class Experiments:
    def __init__(self, root):
        self.path = root / "virtual-experiments.json"
        self.lock = threading.Lock()
        self.records = deque(
            json.loads(self.path.read_text()) if self.path.exists() else [], maxlen=16
        )

    def run(self, zone, kind):
        if zone not in ZONES or kind not in ("federation", "benchmark"):
            raise ValueError("invalid experiment")
        if not self.lock.acquire(blocking=False):
            raise RuntimeError("experiment busy")
        try:
            start = time.perf_counter()
            result = federation(zone) if kind == "federation" else benchmark(zone)
            row = dict(
                zone=zone,
                kind=kind,
                source="synthetic",
                ts=int(time.time() * 1000),
                durationMs=(time.perf_counter() - start) * 1000,
                **result,
            )
            rows = deque(self.records, maxlen=16)
            rows.appendleft(row)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(list(rows), allow_nan=False))
            tmp.replace(self.path)
            self.records = rows
            return row
        finally:
            self.lock.release()
