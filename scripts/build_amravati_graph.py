"""Build deterministic Amravati centre topology & OSRM driving-distance graph.

Topology: Minimum Spanning Tree (Prim) union each node's 2 nearest neighbours
by Haversine distance, yielding a sparse connected mesh.

Distances: Queries OSRM public demo driving router per edge with a polite
delay; falls back to Haversine * 1.3 (estimated=True) if OSRM is unavailable.

Output: src/data/amravatiGraph.json
"""

from __future__ import annotations

import json
import math
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GEOCODE_PATH = ROOT / "src" / "data" / "amravatiGeocode.json"
OUT_PATH = ROOT / "src" / "data" / "amravatiGraph.json"

OSRM_URL = "https://router.project-osrm.org/route/v1/driving"
USER_AGENT = "UrjaSetu-Amravati-GraphBuilder/1.0 (hackathon-demo; offline-cache)"


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def query_osrm_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float | None:
    url = f"{OSRM_URL}/{lng1},{lat1};{lng2},{lat2}?overview=false"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        routes = data.get("routes") or []
        if not routes:
            return None
        dist_m = float(routes[0]["distance"])
        return max(0.1, round(dist_m / 1000.0, 1))


def main() -> int:
    payload = json.loads(GEOCODE_PATH.read_text(encoding="utf-8"))
    centres = sorted(payload["centres"], key=lambda c: c["no"])
    by_no = {c["no"]: c for c in centres}
    nos = [c["no"] for c in centres]

    def crow(a: int, b: int) -> float:
        ca, cb = by_no[a], by_no[b]
        return haversine_km(ca["lat"], ca["lng"], cb["lat"], cb["lng"])

    edge_set: set[tuple[int, int]] = set()

    # 1. Minimum Spanning Tree (Prim's algorithm starting at 0)
    visited = {nos[0]}
    while len(visited) < len(nos):
        best_pair: tuple[int, int] | None = None
        best_dist = float("inf")
        for u in sorted(visited):
            for v in nos:
                if v in visited:
                    continue
                d = crow(u, v)
                if d < best_dist:
                    best_dist = d
                    best_pair = (u, v)
        if best_pair is None:
            break
        u, v = best_pair
        edge_set.add((min(u, v), max(u, v)))
        visited.add(v)

    # 2. Union each node's 2 nearest neighbours
    for u in nos:
        neighbours = sorted((crow(u, v), v) for v in nos if v != u)
        for _, v in neighbours[:2]:
            edge_set.add((min(u, v), max(u, v)))

    edges = []
    osrm_failed = False
    for a, b in sorted(edge_set):
        ca, cb = by_no[a], by_no[b]
        km: float | None = None
        estimated = False
        if not osrm_failed:
            try:
                time.sleep(0.35)
                km = query_osrm_km(ca["lat"], ca["lng"], cb["lat"], cb["lng"])
            except (urllib.error.URLError, TimeoutError, OSError, KeyError, ValueError) as exc:
                print(f"WARNING: OSRM failed on edge ({a}, {b}): {exc}", file=sys.stderr)
                osrm_failed = True
                km = None

        if km is None:
            km = max(0.2, round(haversine_km(ca["lat"], ca["lng"], cb["lat"], cb["lng"]) * 1.3, 1))
            estimated = True

        edges.append({"a": a, "b": b, "km": km, "estimated": estimated})

    OUT_PATH.write_text(json.dumps({"edges": edges}, indent=2) + "\n", encoding="utf-8")
    print(f"Built {len(edges)} edges across {len(centres)} centres -> {OUT_PATH.relative_to(ROOT)}")
    for e in edges:
        prefix = "~" if e["estimated"] else ""
        print(f"  {e['a']:>2} <-> {e['b']:<2} : {prefix}{e['km']:.1f} km (estimated={e['estimated']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
