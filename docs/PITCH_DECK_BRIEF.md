# UrjaSetu PS-06 Pitch Brief, Results & Coverage Matrix

**One-Line Pitch:** *UrjaSetu turns edge sites—power feeders, Amravati MIDC factory motors, and smart-city intersections—into autonomous privacy-preserving enclaves that detect anomalies in under 0.1 ms, collaborate across silos via cryptographically masked Federated Learning, and close the automation loop under strict RBAC.*

---

## 1. Consolidated Results Summary (Pulled from Committed JSON Artifacts)

| Metric | Artifact Source | Measured Value |
|---|---|---|
| Energy Calibrated DP-FedAvg F1 / ROC-AUC | `src/data/verticalResults.json` | **`0.7123` F1** (`0.8444 ± 0.0295` 5-seed AUC; raw before calibration `0.3009`) |
| Energy Feeder Theft Precision@10% | `src/data/verticalResults.json` | **`78.73% ± 11.28%`** |
| Industrial Fault Classification (legacy 16-input schema) | `src/data/verticalResults.json` | **`0.9965 ± 0.0018` ROC-AUC · `0.9197 ± 0.0208` F1** |
| Industrial RUL Late-Warning Penalty (legacy 16-input schema) | `src/data/verticalResults.json` | **Cut from `18.26` (local-only) to `8.37` (DP-FedProx)** |
| Civic Adaptive Signal Avg Delay Drop | `src/data/verticalResults.json` | **`-12.99%` (`38.39 s` → `33.40 s`)** |
| Civic Streetlight / Water Peak Energy Saved | `src/data/verticalResults.json` | **`25.0%` streetlight kWh · `100.0%` peak-pump kWh shifted** |
| Edge ONNX INT8 Size & Latency (Pi-4 Sim; Industrial v1 is legacy 16-input) | `edge/benchmarks.json` | **`6.42–7.55 KB` (-50% to -56%) · `0.065–0.067 ms` p95** |
| Gradient Inversion Defense Impact | `src/data/attackResults.json` | **Corr drops `0.9914` → `-0.2973` (DP) / `0.1658` (DP+SecAgg)** |
| Loss-Threshold MIA under DP+SecAgg | `src/data/attackResults.json` | **`0.5000` ROC-AUC · `0.0000` Advantage** |
| 50-Node Scalability Throughput & SecAgg | `docs/scalability_report.json` | **`127.75 events/s` · `6.61 ms` API p50 · `194.2 ms` 50-client SecAgg round** |

---

## 2. PS-06 Problem Statement Coverage Matrix

| PS-06 Requirement | Concrete Implementation | Live UI Proof Screen (Hash Route) |
|---|---|---|
| **Edge AI & Local Processing** | `edge/node.py` sliding windows + `edge/inference.py` ONNX Runtime INT8 (`<0.07 ms p95`) + `assert_no_raw_fields()` filter | **Edge Fleet** (`#/edge-fleet`), **Impact KPIs** (`#/impact-kpis`) |
| **Federated Learning** | `platform/fl_server.py` + `edge/fl_client.py` (Flower gRPC FedAvg/FedProx + Gaussian DP + ONNX hot-swap) | **Federated Learning** (`#/federated-learning`, Live Flower API + 20-Round Replay) |
| **Secure Data Processing & Privacy** | `security/secagg.py` (`X25519` pairwise masks), `security/signing.py` (`Ed25519`), `security/audit.py` (SHA-256 chain), Mosquitto TLS+ACLs, `scripts/attack_demo.py` | **Privacy & Security Center** (`#/privacy-security-center`) |
| **Real-Time Anomaly Detection** | `sensors/` MQTT streams + `platform/ingest.py` + authenticated WebSocket `/ws/stream` | **Live Operations** (`#/live-operations`) |
| **Industrial Automation & Predictive Maintenance** | `sensors/industrial.py` + `src/fl_pipeline/industrial_fl.py` + C-MAPSS loader + RUL/motor-stop work orders | **Industrial Health** (`#/industrial-health`) & **Decisions** (`#/decisions`) |
| **Smart City & Traffic Management** | `sensors/civic.py` (8 Amravati junctions) + Webster adaptive split (`src/fl_pipeline/civic_fl.py`) | **Smart City** (`#/smart-city`) |
| **Smart Energy & Resource Optimization** | Feeder theft risk ranking (`energy_decision.py`), streetlight dimming & off-peak water pumping | **India Grid Explorer** (`#/india-grid-explorer`), **Smart City** (`#/smart-city`) |
| **Clear User Roles (RBAC)** | `platform/auth.py` 5 roles (`industry_operator`, `utility_admin`, `civic_authority`, `auditor`, `platform_admin`) on REST + WS | **Landing Role Login** (`#/` -> Explore) + Role-Gated Sidebar |
| **Working Demo & Resilience** | `scripts/demo.py`, `scripts/demo_scenario.py`, SQLite network-partition buffer (`edge/buffer.py`), UI **Replay Mode** | **Edge Fleet Cut Network** (`#/edge-fleet`) + Offline `make demo-offline` |
| **Scalable & Reliable** | `scripts/scale_load_test.py` (50 enclaves benchmarked) + CI E2E smoke test (`.github/workflows/ci.yml`) | `docs/BENCHMARKS.md` + `docs/HARDWARE_PORTING.md` |

---

## 3. Speaker Notes Script (2-Minute & 5-Minute Versions)

Run `python scripts/demo_scenario.py --mode 2min` (or `--mode 5min`) side-by-side with the browser UI:

### 2-Minute Express Pitch
1. **0:00–0:25 — Problem & Edge Boundary (`#/` -> Role Login -> `#/edge-fleet`)**:
   "Factories, power DISCOMs, and city intersections won't ship raw SCADA/meter telemetry to the cloud. In UrjaSetu, every enclave runs an **INT8 ONNX model (<0.07 ms p95)** inside a 512 MB Pi-4 budget and strips raw fields before anything leaves the node."
2. **0:25–0:55 — Live Fault -> Human-Approved Closed Loop (`#/live-operations` -> `#/industrial-health` -> `#/decisions`)**:
   "Let's inject `bearing_wear` on MIDC motor `MTR-TEX-01`. Within a second, the local edge flags a critical RUL drop, creates a maintenance work order, and once `operator_tex` approves it, dispatches an MQTT `stop_motor` actuator—dropping RPM to 0 and adding 95 min of downtime avoided to Impact KPIs."
3. **0:55–1:25 — Smart City & Network Resilience (`#/smart-city` -> `#/edge-fleet` Cut Network)**:
   "The same fabric optimizes Amravati's 8 intersections (-12.99% delay via Webster splits), streetlights (-25% energy), and off-peak water pumps. Clicking **Cut Network** isolates a node—it keeps detecting locally in SQLite and replays cleanly on reconnect."
4. **1:25–2:00 — Provable Security & Attack Proof (`#/privacy-security-center`)**:
   "We prove privacy empirically: unprotected gradients leak consumer load curves at **0.99 correlation**, while our **DP + X25519 Secure Aggregation + Ed25519 + SHA-256 Audit Log** drops reconstruction to noise (`-0.30` / `0.17`) and MIA to random `0.50`—scaling to **50 nodes at 127.75 events/sec**."

### 5-Minute Deep Walkthrough Add-Ons
- **Show `auditor` vs `operator_tex` login**: Demonstrate tenant isolation returning `403` across factories and hiding operational pages from the read-only auditor.
- **Show Energy Feeder Theft Case (`#/investigations` + `#/india-grid-explorer`)**: Trigger a `bypass` meter tamper and inspect the linked inspection case + calibrated `0.7123` F1 score (transparently contrasting raw `0.3009` uncalibrated F1).
- **Show FL Lab Live Mode (`#/federated-learning`)**: Toggle between the 20-round playback and live Flower gRPC rounds with ONNX hot-swap + hardware porting steps in `docs/HARDWARE_PORTING.md`.
