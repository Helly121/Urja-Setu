"""Geocode Amravati centres via OpenStreetMap Nominatim once and cache offline.

Polite usage: 1 request per second with a descriptive User-Agent.
Output: src/data/amravatiGeocode.json
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = ROOT / "src" / "data" / "amravatiGeocode.json"

USER_AGENT = "UrjaSetu-Amravati-Geocoder/1.0 (hackathon-demo; offline-cache)"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"

# Plausible Amravati district bounding box (lat 20.7-21.6, lng 77.2-78.1)
LAT_MIN, LAT_MAX = 20.7, 21.6
LNG_MIN, LNG_MAX = 77.2, 78.1

# Candidate centres numbered 0..12 per M1.1 specification
CANDIDATES = [
    {
        "no": 0,
        "name": "Rajkamal Chowk",
        "kind": "hub",
        "lane": "hub",
        "siteIds": ["AMR-HUB", "AMR-JN-01", "AMR-SUB-01"],
        "queries": [
            "Rajkamal Chowk, Amravati, Maharashtra, India",
            "Rajkamal Square, Amravati, Maharashtra, India",
        ],
        "fallback": (20.9319, 77.7523),
    },
    {
        "no": 1,
        "name": "Jaistambh Chowk",
        "kind": "junction",
        "lane": "civic",
        "siteIds": ["AMR-JN-03"],
        "queries": [
            "Jaistambh Chowk, Amravati, Maharashtra, India",
            "Jaystambh Chowk, Amravati, Maharashtra, India",
        ],
        "fallback": (20.9333, 77.7501),
    },
    {
        "no": 2,
        "name": "Irwin Chowk",
        "kind": "junction",
        "lane": "civic",
        "siteIds": ["AMR-JN-02"],
        "queries": [
            "Irwin Chowk, Amravati, Maharashtra, India",
            "Irvin Hospital, Amravati, Maharashtra, India",
        ],
        "fallback": (20.9374, 77.7575),
    },
    {
        "no": 3,
        "name": "Panchwati Chowk",
        "kind": "junction",
        "lane": "civic",
        "siteIds": ["AMR-JN-04"],
        "queries": [
            "Panchwati Chowk, Amravati, Maharashtra, India",
            "Panchavati Square, Amravati, Maharashtra, India",
        ],
        "fallback": (20.9426, 77.7681),
    },
    {
        "no": 4,
        "name": "Rajapeth",
        "kind": "junction",
        "lane": "civic",
        "siteIds": ["AMR-JN-05"],
        "queries": [
            "Rajapeth, Amravati, Maharashtra, India",
        ],
        "fallback": (20.9225, 77.7570),
    },
    {
        "no": 5,
        "name": "Cotton Market",
        "kind": "junction",
        "lane": "civic",
        "siteIds": ["AMR-JN-06", "AMR-UTL-01"],
        "queries": [
            "Cotton Market, Amravati, Maharashtra, India",
            "Camp, Amravati, Maharashtra, India",
        ],
        "fallback": (20.9278, 77.7728),
    },
    {
        "no": 6,
        "name": "Badnera",
        "kind": "substation",
        "lane": "energy",
        "siteIds": ["AMR-SUB-02"],
        "queries": [
            "Badnera, Amravati, Maharashtra, India",
        ],
        "fallback": (20.8650, 77.7360),
    },
    {
        "no": 7,
        "name": "MIDC Amravati",
        "kind": "factory",
        "lane": "industrial",
        "siteIds": ["AMR-IND-01"],
        "queries": [
            "MIDC Amravati, Maharashtra, India",
            "Saturna MIDC, Amravati, Maharashtra, India",
            "Badnera Road, Amravati, Maharashtra, India",
        ],
        "fallback": (20.9050, 77.7810),
    },
    {
        "no": 8,
        "name": "Nandgaon Peth",
        "kind": "factory",
        "lane": "industrial",
        "siteIds": ["AMR-IND-02"],
        "queries": [
            "Nandgaon Peth, Amravati, Maharashtra, India",
        ],
        "fallback": (21.0280, 77.8320),
    },
    {
        "no": 9,
        "name": "Achalpur",
        "kind": "substation",
        "lane": "energy",
        "siteIds": ["AMR-SUB-03"],
        "queries": [
            "Achalpur, Amravati, Maharashtra, India",
        ],
        "fallback": (21.2570, 77.5100),
    },
    {
        "no": 10,
        "name": "Daryapur",
        "kind": "substation",
        "lane": "energy",
        "siteIds": ["AMR-SUB-04"],
        "queries": [
            "Daryapur, Amravati, Maharashtra, India",
        ],
        "fallback": (20.9230, 77.3260),
    },
    {
        "no": 11,
        "name": "Morshi",
        "kind": "substation",
        "lane": "energy",
        "siteIds": ["AMR-SUB-05"],
        "queries": [
            "Morshi, Amravati, Maharashtra, India",
        ],
        "fallback": (21.3260, 78.0120),
    },
    {
        "no": 12,
        "name": "Achalpur MIDC",
        "kind": "factory",
        "lane": "industrial",
        "siteIds": ["AMR-IND-03"],
        "queries": [
            "Achalpur MIDC, Amravati, Maharashtra, India",
            "Paratwada, Amravati, Maharashtra, India",
        ],
        "fallback": (21.2980, 77.5180),
    },
]


def query_nominatim(query: str) -> dict | None:
    params = urllib.parse.urlencode(
        {
            "q": query,
            "format": "jsonv2",
            "limit": 3,
            "addressdetails": 1,
        }
    )
    req = urllib.request.Request(
        f"{NOMINATIM_URL}?{params}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if not data:
            return None
        # Prefer result inside Amravati bounding box
        for item in data:
            lat = float(item["lat"])
            lng = float(item["lon"])
            if LAT_MIN <= lat <= LAT_MAX and LNG_MIN <= lng <= LNG_MAX:
                return item
        return data[0]


def main() -> int:
    results = []
    network_failed = False

    for c in CANDIDATES:
        matched = None
        used_query = c["queries"][0]
        if not network_failed:
            for q in c["queries"]:
                used_query = q
                try:
                    time.sleep(1.05)  # Polite 1 req/s rate limit
                    item = query_nominatim(q)
                    if item is not None:
                        lat = float(item["lat"])
                        lng = float(item["lon"])
                        if LAT_MIN <= lat <= LAT_MAX and LNG_MIN <= lng <= LNG_MAX:
                            matched = item
                            break
                        # Keep first hit if nothing better matches bbox, will verify false
                        if matched is None:
                            matched = item
                except (urllib.error.URLError, TimeoutError, OSError) as exc:
                    print(f"WARNING: Nominatim request failed for '{q}': {exc}", file=sys.stderr)
                    network_failed = True
                    break

        if matched is not None:
            lat = round(float(matched["lat"]), 6)
            lng = round(float(matched["lon"]), 6)
            in_bbox = LAT_MIN <= lat <= LAT_MAX and LNG_MIN <= lng <= LNG_MAX
            results.append(
                {
                    "no": c["no"],
                    "name": c["name"],
                    "kind": c["kind"],
                    "lane": c["lane"],
                    "siteIds": c["siteIds"],
                    "lat": lat,
                    "lng": lng,
                    "verified": bool(in_bbox),
                    "query": used_query,
                    "display_name": matched.get("display_name", ""),
                    "osm_type": matched.get("osm_type", ""),
                    "osm_id": matched.get("osm_id", None),
                }
            )
        else:
            fb_lat, fb_lng = c["fallback"]
            print(
                f"WARNING: Could not verify '{c['name']}' via Nominatim — marking verified=False.",
                file=sys.stderr,
            )
            results.append(
                {
                    "no": c["no"],
                    "name": c["name"],
                    "kind": c["kind"],
                    "lane": c["lane"],
                    "siteIds": c["siteIds"],
                    "lat": fb_lat,
                    "lng": fb_lng,
                    "verified": False,
                    "query": used_query,
                    "display_name": "FALLBACK (unverified)",
                    "osm_type": "",
                    "osm_id": None,
                }
            )

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps({"centres": results}, indent=2) + "\n", encoding="utf-8")

    print("\nAmravati Geocode Summary:")
    print(f"{'No':>2} | {'Name':<18} | {'Lat':>9} | {'Lng':>9} | {'Ver':<5} | OSM display_name")
    print("-" * 100)
    for r in results:
        print(
            f"{r['no']:>2} | {r['name']:<18} | {r['lat']:>9.6f} | {r['lng']:>9.6f} | "
            f"{str(r['verified']):<5} | {r['display_name'][:65]}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
