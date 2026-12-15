"""
Export OpenAPI 3.1 schema, Postman Collection v2.1, and HTTPie examples
for UrjaSetu's Phase 6 FastAPI Control Plane.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sensors.config import load_platform_config


def _load_app_module():
    spec = importlib.util.spec_from_file_location("urjasetu_platform_app", ROOT / "platform" / "app.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["urjasetu_platform_app"] = mod
    spec.loader.exec_module(mod)
    return mod


def build_postman_collection(base_url: str, version: str) -> dict:
    def _req(name: str, method: str, path: str, body: dict | None = None, auth: bool = True) -> dict:
        headers = [{"key": "Content-Type", "value": "application/json"}]
        if auth:
            headers.append({"key": "Authorization", "value": "Bearer {{jwtToken}}"})
        url_path = [p for p in path.strip("/").split("/") if p]
        item: dict = {
            "name": name,
            "request": {
                "method": method,
                "header": headers,
                "url": {
                    "raw": f"{{{{baseUrl}}}}{path}",
                    "host": ["{{baseUrl}}"],
                    "path": url_path,
                },
            },
        }
        if body is not None:
            item["request"]["body"] = {"mode": "raw", "raw": json.dumps(body, indent=2)}
        return item

    return {
        "info": {
            "name": f"UrjaSetu Control Plane API (v{version})",
            "_postman_id": "7f3f3a9e-8b4e-4b3a-9c71-060606060606",
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
            "description": "PS-06 Privacy-Preserving Edge AI Control Plane (all data simulated).",
        },
        "variable": [
            {"key": "baseUrl", "value": base_url},
            {"key": "jwtToken", "value": ""},
            {"key": "decisionId", "value": "DEC-IND-00000000"},
        ],
        "item": [
            _req("Health Check", "GET", "/health", auth=False),
            _req(
                "Login (Platform Admin)",
                "POST",
                "/auth/login",
                {"username": "admin", "password": "urjasetu-platform-admin"},
                auth=False,
            ),
            _req(
                "Login (Industry Operator - IND-AMR-TEX01)",
                "POST",
                "/auth/login",
                {"username": "operator_tex", "password": "urjasetu-tex-op"},
                auth=False,
            ),
            _req("Current User", "GET", "/auth/me"),
            _req(
                "Inject Simulated Fault (Bearing Wear)",
                "POST",
                "/sensors/inject",
                {
                    "vertical": "industrial",
                    "node_id": "IND-AMR-TEX01",
                    "device_id": "MTR-TEX-01",
                    "fault": "bearing_wear",
                    "duration": 120,
                },
            ),
            _req("Fleet Status", "GET", "/fleet/status"),
            _req("Live Alerts", "GET", "/alerts"),
            _req("List Decisions", "GET", "/decisions"),
            _req("Approve Decision", "POST", "/decisions/{{decisionId}}/approve", {"execute": False}),
            _req("Execute Decision (Dispatch Actuator)", "POST", "/decisions/{{decisionId}}/execute"),
            _req("Energy Theft Cases", "GET", "/cases"),
            _req("Platform KPIs", "GET", "/kpis"),
            _req(
                "Start Energy Federation",
                "POST",
                "/fl/start",
                {"vertical": "energy", "rounds": 5, "algorithm": "fedavg", "secure_aggregation": True},
            ),
            _req("FL Status", "GET", "/fl/status"),
            _req("Privacy Budget Ledger", "GET", "/security/ledger"),
            _req("Tamper-Evident Audit Log", "GET", "/security/audit"),
            _req("Privacy Attack Results", "GET", "/security/attack-results"),
            _req("Vertical & Edge ONNX Benchmarks", "GET", "/benchmarks"),
        ],
    }


def build_httpie_script(base_url: str) -> str:
    return f"""#!/usr/bin/env bash
# UrjaSetu Phase 6 Control Plane HTTPie Quickstart (all telemetry is simulated)
set -euo pipefail
BASE="{base_url}"

# 1. Authenticate as platform_admin (or operator_tex / utility_admin / civic_officer / auditor)
TOKEN=$(http --body POST "$BASE/auth/login" username=admin password=urjasetu-platform-admin | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

# 2. Fleet health, alerts, decisions & KPIs
http GET "$BASE/fleet/status" "Authorization:Bearer $TOKEN"
http GET "$BASE/alerts" "Authorization:Bearer $TOKEN"
http GET "$BASE/decisions" "Authorization:Bearer $TOKEN"
http GET "$BASE/kpis" "Authorization:Bearer $TOKEN"

# 3. Approve & execute a decision (e.g. DEC-IND-XXXXXXXX)
# http POST "$BASE/decisions/DEC-IND-XXXXXXXX/approve" "Authorization:Bearer $TOKEN" execute:=false
# http POST "$BASE/decisions/DEC-IND-XXXXXXXX/execute" "Authorization:Bearer $TOKEN"

# 4. Security & Privacy Audit (auditor or platform_admin)
http GET "$BASE/security/ledger" "Authorization:Bearer $TOKEN"
http GET "$BASE/security/audit" "Authorization:Bearer $TOKEN"
http GET "$BASE/security/attack-results" "Authorization:Bearer $TOKEN"
"""


def main() -> int:
    cfg = load_platform_config()
    app_mod = _load_app_module()

    with tempfile.TemporaryDirectory() as tmpdir:
        app = app_mod.create_control_plane_app(
            config=cfg,
            db_path=Path(tmpdir) / "openapi_export.db",
            enable_mqtt=False,
        )
        schema = app.openapi()
        app.state.store.close()

    openapi_out = ROOT / cfg.phase6.openapi_path
    postman_out = ROOT / cfg.phase6.postman_collection_path
    httpie_out = ROOT / cfg.phase6.httpie_script_path
    openapi_out.parent.mkdir(parents=True, exist_ok=True)

    openapi_out.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    base_url = f"http://127.0.0.1:{cfg.ports.platform_api}"
    postman_out.write_text(
        json.dumps(build_postman_collection(base_url, cfg.platform.schema_version), indent=2) + "\n",
        encoding="utf-8",
    )
    httpie_out.write_text(build_httpie_script(base_url), encoding="utf-8")
    print(f"[OK] Exported {openapi_out}, {postman_out}, and {httpie_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
