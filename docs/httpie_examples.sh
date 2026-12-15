#!/usr/bin/env bash
# UrjaSetu Phase 6 Control Plane HTTPie Quickstart (all telemetry is simulated)
set -euo pipefail
BASE="http://127.0.0.1:8000"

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
