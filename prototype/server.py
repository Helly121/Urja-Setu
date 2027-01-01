"""Serve the built app and a physically separate, capability-scoped prototype API."""

import argparse
import json
import os
import secrets
import ssl
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import psutil
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CollectorRegistry, Gauge, generate_latest
from starlette.middleware.trustedhost import TrustedHostMiddleware

from sensors.civic import CivicSimulator
from sensors.control import ActuatorRegistry
from sensors.schemas import ActuatorCommand

from .device import SCENES, SPECIAL, ZONES, ports
from .runtime import ROOT, Edge, Store, Summary


def civic(step):
    reg = ActuatorRegistry()
    base = CivicSimulator(seed=27 + step)
    trial = CivicSimulator(seed=27 + step, actuator_registry=reg)
    reg.apply(
        ActuatorCommand(
            command_id="trial",
            vertical="civic",
            node_id=base.node_id,
            device_id="JNC-RAJKAMAL",
            command_type="update_signal_timing",
            params={"ns_green_ratio": 0.62},
        ),
        now_s=0,
    )

    def queue(sim):
        rows = sim.step(8 * 3600 + step % 180 * 60, fault_clock_s=1)
        return next(
            r.metrics["queue_length"] for r in rows if r.device_id == "JNC-RAJKAMAL"
        )

    return dict(baseline=queue(base), optimized=queue(trial))


class Forward:
    """Conflate backlog to latest fresh, validated snapshot per zone."""

    def __init__(self, store, url, keys, ca):
        if not url.startswith("https://"):
            raise ValueError("HTTPS required")
        self.client = httpx.Client(
            verify=ssl.create_default_context(cafile=ca), timeout=1, trust_env=False
        )
        self.store, self.url, self.keys = store, url, keys
        self.sent = {}
        self.errors = self.count = 0

    def flush(self):
        with self.store.lock:
            latest = {
                z: rows[-1]
                for z, rows in self.store.history.items()
                if rows and z in self.keys
            }
        for z, row in latest.items():
            if (
                row["ts"] <= self.sent.get(z, 0)
                or abs(time.time() * 1000 - row["ts"]) > 4000
            ):
                continue
            body = Summary.model_validate(row).model_dump()
            try:
                response = self.client.post(
                    self.url + "/prototype/ingest",
                    json=body,
                    headers={"Authorization": "Bearer " + self.keys[z]},
                )
                response.raise_for_status()
                self.sent[z] = row["ts"]
                self.count += 1
            except httpx.HTTPError:
                self.errors += 1

    def run(self, stop):
        try:
            while not stop.wait(0.5):
                self.flush()
        finally:
            self.client.close()


def create(
    mode, keys, devices=None, source="virtual", root=ROOT, forward=None, workers=True
):
    if len(set(keys.values())) != len(keys) or any(len(k) < 32 for k in keys.values()):
        raise ValueError("use unique strong keys")
    root.mkdir(parents=True, exist_ok=True)
    if mode in ("physical", "virtual"):
        source = mode
    start = time.monotonic()
    central = mode == "central"
    replay = mode == "replay"
    store = Store(root / ((("central-" if central else "") + source) + "-summary.db"))
    edges = (
        {z: Edge(z, mode, store, p, root) for z, p in (devices or {}).items()}
        if mode in ("virtual", "physical")
        else {}
    )
    sender = Forward(store, *forward) if forward and edges else None

    @asynccontextmanager
    async def lifespan(app):
        stop = threading.Event()
        tasks = [
            threading.Thread(target=w.run, args=(stop,), daemon=True)
            for w in [*edges.values(), sender]
            if workers and w
        ]
        for t in tasks:
            t.start()
        try:
            yield
        finally:
            stop.set()
            for t in tasks:
                t.join(4)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.edges = edges
    app.state.store = store
    if not central:
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=["localhost", "127.0.0.1", "testserver"],
        )

    def role(req, *allowed):
        for name, key in keys.items():
            if secrets.compare_digest(
                req.headers.get("authorization", "").encode(),
                ("Bearer " + key).encode(),
            ):
                if name in allowed:
                    return name
                raise HTTPException(403)
        raise HTTPException(401)

    async def payload(req):
        data = b""
        async for chunk in req.stream():
            if len(data) + len(chunk) > 1024:
                raise HTTPException(413)
            data += chunk
        try:
            obj = json.loads(data)
            if type(obj) != dict:
                raise ValueError
            return obj
        except (ValueError, RecursionError):
            raise HTTPException(400)

    @app.middleware("http")
    async def protect(req: Request, call_next):
        response = await call_next(req)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if req.url.path.startswith("/prototype/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/prototype/ingest")
    async def ingest(req: Request):
        if not central:
            raise HTTPException(404)
        z = role(req, *ZONES)
        try:
            store.accept(await payload(req), z, source)
        except (ValueError, OverflowError):
            store.rejected += 1
            raise HTTPException(422, "invalid summary")
        return {"accepted": True}

    @app.post("/prototype/command")
    async def command(req: Request):
        role(req, "operator")
        body = await payload(req)
        z = body.get("zone")
        if type(z) != str or z not in edges:
            raise HTTPException(403)
        e = edges[z]
        if (
            set(body) != {"zone", "source", "nonce", "op", "approved"}
            or body["approved"] is not True
        ):
            e.log("missing approval")
            raise HTTPException(403)
        try:
            e.approve(body["source"], body["nonce"], body["op"])
        except ValueError:
            raise HTTPException(409, "stale or invalid")
        return {"pending": True}

    @app.post("/prototype/scenario")
    async def scenario(req: Request):
        role(req, "operator")
        body = await payload(req)
        z = body.get("zone")
        if (
            mode != "virtual"
            or type(z) != str
            or z not in edges
            or body.get("scene") not in SCENES + SPECIAL[z]
        ):
            raise HTTPException(403)
        edges[z].board.scene = body["scene"]
        return {"virtual": True}

    @app.get("/prototype/status")
    def status(req: Request):
        local = role(req, "viewer", "operator") == "operator" and bool(edges)
        elapsed = int(time.monotonic() - start)
        with store.lock:
            history = {z: list(rows) for z, rows in store.history.items()}
        if replay:
            history = {
                z: rows[: 1 + elapsed % len(rows)]
                for z, rows in history.items()
                if rows
            }
        if mode == "simulation":
            history = {}
        return dict(
            now=int(time.time() * 1000),
            mode=mode,
            source=source,
            local=local,
            history=history,
            devices={z: e.details() for z, e in edges.items()} if local else {},
            ports=ports() if local and mode == "physical" else [],
            cpu=psutil.cpu_percent(interval=0.05),
            memory=psutil.Process().memory_info().rss // 1048576,
            uptime=elapsed,
            accepted=store.accepted,
            rejected=store.rejected,
            forwarded=sender.count if sender else None,
            networkErrors=sender.errors if sender else None,
            civic=civic(elapsed // 5),
        )

    @app.get("/prototype/metrics")
    def metrics(req: Request):
        role(req, "viewer", "operator")
        registry = CollectorRegistry()
        for name, n in dict(
            accepted=store.accepted,
            rejected=store.rejected,
            network_errors=sender.errors if sender else 0,
        ).items():
            Gauge("prototype_" + name, name, registry=registry).set(n)
        for name in ("p95", "severity", "drift", "ts"):
            g = Gauge(
                "prototype_" + name,
                name,
                ["zone", "source", "version"],
                registry=registry,
            )
            with store.lock:
                for z, rows in store.history.items():
                    if rows:
                        g.labels(z, source, rows[-1]["version"]).set(rows[-1][name])
        gauges = {
            name: Gauge("prototype_" + name, name, ["zone"], registry=registry)
            for name in (
                "p50",
                "p99",
                "throughput",
                "errors",
                "queue",
                "error_rate",
                "gaps",
                "online",
            )
        }
        for z, e in edges.items():
            d = e.details()
            for name, value in {
                "p50": d["latency"][0] if d["latency"] else None,
                "p99": d["latency"][-1] if d["latency"] else None,
                "throughput": d["throughput"],
                "errors": d["errors"],
                "queue": d["queue"],
                "gaps": d["gaps"],
                "online": int(d["online"]),
                "error_rate": d["errorRate"],
            }.items():
                if value is not None:
                    gauges[name].labels(z).set(value)
        return Response(generate_latest(registry), media_type="text/plain")

    if Path("dist/index.html").exists():
        app.mount("/", StaticFiles(directory="dist", html=True))
    return app


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "mode",
        choices=["virtual", "physical", "central", "simulation", "replay", "ports"],
        default="virtual",
        nargs="?",
    )
    for z in ZONES:
        p.add_argument("--" + z)
    p.add_argument("--source", choices=["virtual", "physical"], default="virtual")
    p.add_argument("--port", type=int, default=8765)
    for k in ("cert", "key", "central", "ca"):
        p.add_argument("--" + k)
    a = p.parse_args()
    if a.mode == "ports":
        print(ports())
        return
    ROOT.mkdir(exist_ok=True)
    devices = {}
    if a.mode == "physical":
        devices = {z: getattr(a, z) for z in ZONES if getattr(a, z)}
        if not devices or len(set(devices.values())) != len(devices):
            p.error("give distinct --industrial and/or --energy port")
    elif a.mode == "virtual":
        devices = dict.fromkeys(ZONES)
    source = a.mode if devices else a.source

    def secret(role):
        name = "URJA_" + role.upper().replace("-", "_")
        if name in os.environ:
            return os.environ[name]
        file = ROOT / (role + ".key")
        if not file.exists():
            with os.fdopen(
                os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
            ) as f:
                f.write(secrets.token_urlsafe(32))
        print("Local credential file", file, flush=True)
        return file.read_text().strip()

    keys = {"viewer": secret("viewer")}
    host = "127.0.0.1"
    forward = None
    if devices:
        keys["operator"] = secret(source + "-operator")
    if a.mode == "central":
        if not a.cert or not a.key:
            p.error("central requires --cert and --key")
        host = "0.0.0.0"
        keys.update({z: secret(source + "-" + z) for z in ZONES})
    if a.central:
        if not devices or not a.ca:
            p.error("forwarding requires edge mode and --ca")
        forward = (a.central, {z: secret(source + "-" + z) for z in devices}, a.ca)
    route = "amravati-command-center" if a.mode == "simulation" else "live-prototype"
    print(f"http{'s' if a.cert else ''}://{host}:{a.port}/#/{route}", flush=True)
    uvicorn.run(
        create(a.mode, keys, devices, source, forward=forward),
        host=host,
        port=a.port,
        ssl_certfile=a.cert,
        ssl_keyfile=a.key,
        access_log=False,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
