<div align="center">

# ⚡ UrjaSetu: Privacy-Preserving Edge AI Fabric for Energy, Industry and Cities

**PS-06 · Wi-Fi and USB bench prototype, local anomaly detection, Amravati civic simulation and separate Flower learning experiments.**

[![Python 3.11](https://img.shields.io/badge/Python-3.11-blue.svg)](https://www.python.org)
[![React 19](https://img.shields.io/badge/React-19-61DAFB.svg?logo=react)](https://react.dev)
[![TypeScript](https://img.shields.io/badge/TypeScript-6.0-3178C6.svg?logo=typescript)](https://www.typescriptlang.org)
[![Flower FL](https://img.shields.io/badge/Federated%20Learning-Flower%201.32-purple.svg)](https://flower.ai)
[![Privacy](https://img.shields.io/badge/Privacy-DP%20%2B%20X25519%20SecAgg%20%2B%20Ed25519-green.svg)](docs/THREAT_MODEL.md)

</div>

---

## Live Prototype · Industrial and Energy

Start in an activated Python 3.11 environment at the repository root with Node 22.12+ or 24.

```bash
python -m pip install -r requirements-prototype.txt
npm ci
npm run prototype
```

Open [Live Prototype](http://127.0.0.1:8765/#/live-prototype) and enter the local key from `.prototype/virtual-operator.key`. Both virtual boards start off. Reset the latch, wait for ok, then approve a start. Use `.prototype/viewer.key` to see summaries only. For subsequent offline launches run `python -m prototype.server virtual`. Run `python -m prototype.demo` for ten software scenarios.

Digital twin shows board output states and local sensor traces. Scenario lab injects virtual faults. Decisions records manual review and compares board replies with subsequent telemetry. Models & FL runs separate synthetic experiments. Devices, Privacy and Reports expose service health, audit verification and summary-only downloads. The prototype has no civic data dependency.

For a wireless rehearsal run `npm run prototype:wifi`. It uses two virtual ESP32 peers over mutually authenticated TLS on loopback. For real boards use the [offline hotspot and pairing guide](docs/WIFI_SETUP.md). After one-time provisioning, each board connects to its own laptop without a USB data cable.

[Quickstart and LAN deployment](docs/QUICKSTART_HARDWARE.md) · [Wiring and physical acceptance](docs/HARDWARE_SETUP.md) · [Protocol](docs/PROTOCOL.md) · [Calibration](docs/CALIBRATION.md) · [Model operations](docs/MLOPS.md) · [Demo](docs/DEMO_GUIDE.md) · [Verification](docs/VERIFICATION.md)

All four USB and Wi-Fi firmware targets compile. Physical safety, wiring, measurements and response times still need bench verification. Physical control requires an explicitly paired Wi-Fi identity or USB port and a separate local operator key. The simulator, replay data, MQTT decisions and FL experiments have no route to the physical outputs.

## Civic Intelligence · PS-06 judge demo

Run `npm ci` followed by `npm run civic:demo`, then open [Civic Intelligence](http://127.0.0.1:5179/#/civic-intelligence). Select **Run complete judge demo** for six pairwise-masked federated rounds, held-out validation, five matched synthetic scenarios (fixed / adaptive persistence / adaptive FedAvg), a forbidden-field rejection probe and simulated link-loss recovery. Live twins and a data-lineage inspector explain the synthetic input, forecast, decisions and accepted summaries. Use localhost or HTTPS for Web Crypto.

The civic demo requires no camera or Python runtime; its three logical browser workers are not real municipal sensors. The integrated prototype also serves the route at port 8765. [Data source, algorithm, threat model, results and presentation guide](docs/CIVIC_PS06.md). Run `npm run civic:benchmark` for a reproducible three-worker CLI evaluation. The previous camera/MP4 analysis remains optional at authenticated `#/traffic-video`.

## Simulation architecture

```mermaid
flowchart LR
    subgraph SIM["Simulated IoT Verticals (sensors/)"]
        E["Energy Grid (NR/WR/SR/ER/NER)"]
        I["Amravati MIDC Industry (3 Factories, 9 Machines)"]
        C["Amravati Smart City (8 Junctions, Lights, Water)"]
    end

    subgraph EDGE["Autonomous Edge Enclaves (edge/)"]
        EW["Sliding Windows + Feature Extraction"]
        ONNX["ONNX Runtime INT8 Inference (<1 ms p95)"]
        BUF["SQLite Store-and-Forward + Privacy Filter"]
        FLC["Flower Client + L2 Clip + Ed25519 + X25519 Mask"]
    end

    subgraph CP["FastAPI Control Plane + FL Coordinator (platform/)"]
        MQTT["MQTT Broker (Mosquitto TLS 8883 / amqtt 1883)"]
        FLS["Flower Server + DP + SecAgg + Privacy Ledger"]
        DEC["Decision Engine + Closed-Loop Actuators"]
        RBAC["JWT RBAC API (8000) + WebSocket (/ws/stream)"]
        AUD["SHA-256 Hash-Chained Audit Log"]
    end

    subgraph UI["React + TypeScript Dashboard (src/)"]
        ROLES["5 Role Views + Live Ops + Fleet + Smart City + Security Center"]
    end

    SIM -->|"Raw Telemetry (local enclave only)"| EW
    EW --> ONNX --> BUF -->|"Derived EdgeOutput ONLY (zero raw fields)"| MQTT
    MQTT --> DEC
    DEC -->|"ActuatorCommand (approved / low-risk)"| SIM
    BUF --> FLC -->|"gRPC TLS + Masked Signed Delta"| FLS
    FLS -->|"INT8 ONNX Hot-Swap Manifest"| FLC
    FLS --> AUD
    DEC --> RBAC --> ROLES
```


---

## Quickstart

### Prerequisites
- Python 3.11 (`pip install -r requirements.txt`)
- Node.js 20+ (`npm install`)
- Optional: Docker & Docker Compose (for containerized Mosquitto/edge services; Windows & headless environments automatically fall back to embedded `amqtt` + subprocesses).

### 1. One-Command Live Demo
```bash
make demo
```
Runs `scripts/demo.py`: generates dev CA/Ed25519/JWT keys if missing, launches MQTT (`amqtt`), Sensor Control API (`8100`), Control Plane API (`8000`), all 3 telemetry simulators, edge AI runtimes, a live Flower SecAgg FL warmup round, and Vite (`5173`), then opens your browser.

### 2. Offline Replay Demo (No Wi-Fi / No Docker Required)
```bash
make demo-offline
```
Starts the Vite dashboard backed by bundled deterministic replay snapshots and verified JSON artifacts with a visible **Replay mode** banner.

### 3. Scripted 7-Act Pitch Walkthrough
```bash
make demo-scenario          # ~2-minute paced live walkthrough
make demo-scenario-5min     # ~5-minute deep technical walkthrough
```

### 4. Run Full Test Suite & 50-Node Scalability Benchmark
```bash
make test                   # Python, prototype, E2E, frontend and graph tests
make scale-test             # 50-node ONNX + API + X25519 SecAgg benchmark
```

For PowerShell or Linux without Make, install `requirements.txt` in the active Python 3.11 environment and run `npm ci`. In a fresh development checkout, generate the test certificates with `python scripts/generate_certs.py`. Run the same suites with these commands.

```sh
python -m pytest -v
npm test
node --import tsx --test src/views/amravati/graph.test.mjs
```

---

## Port & Service Reference

| Port | Protocol | Service | Description |
|---:|---|---|---|
| `5173` | HTTP | Vite / React Frontend | Multi-vertical role-gated UI + Replay Mode fallback |
| `8000` | HTTP / WS | Control Plane (`platform/app.py`) | JWT RBAC REST API, `/ws/stream`, OpenAPI `/docs` |
| `8100` | HTTP | Sensor & Partition Control (`sensors/control.py`) | Fault injection (`/inject`), partition (`/partition`), `/actuator` |

## Optional Public Traffic video analytics

Public Traffic is isolated from Civic anomaly inference and all Energy/Industrial federated-learning flows. It supports authenticated MP4 uploads, browser webcam capture, and authorized RTSP/RTSPS sources; uses Ultralytics YOLO detection and its ByteTrack tracker; and stores session state, traffic metrics and operator acknowledgements in a separate SQLite schema. It does not actuate traffic signals or fabricate metrics when a source/model is unavailable.

Install the optional traffic runtime into the Python environment used to run the control plane:

```powershell
python -m venv .venv-traffic
.\.venv-traffic\Scripts\python.exe -m pip install -r requirements.txt -r requirements-traffic.txt
.\.venv-traffic\Scripts\python.exe platform\app.py --no-mqtt
```

The runtime uses Ultralytics 8.4.271 under AGPL-3.0. Review that license and its deployment implications before distributing or commercially deploying the application. The application never downloads weights automatically. The official `yolo11n.pt` detection weights can be downloaded from `https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11n.pt`; provide that compatible local checkpoint and set `URJASETU_TRAFFIC_MODEL_PATH` if it is not at the default `%LOCALAPPDATA%\UrjaSetu\models\yolo11n.pt` on Windows or `~/.cache/urjasetu/models/yolo11n.pt` on other platforms. The COCO mapping reports cars, motorcycles, buses and trucks; it does not claim auto-rickshaw detection.

Temporary video files default to the operating system temp directory under `urjasetu-public-traffic`. Configure `URJASETU_TRAFFIC_STORAGE_DIR`, `URJASETU_TRAFFIC_VIDEO_RETENTION_HOURS`, `URJASETU_TRAFFIC_METADATA_RETENTION_DAYS`, and `URJASETU_TRAFFIC_CLEANUP_INTERVAL_SECONDS` for deployment policy. The server removes expired files on startup, requests and its periodic cleanup task; metric, recommendation and processing-event history is also pruned to the configured metadata-retention window. Browser-camera sessions fail if no frame arrives within `URJASETU_TRAFFIC_WEBCAM_IDLE_TIMEOUT_SECONDS` (30 seconds by default).

For RTSP source persistence, set `URJASETU_TRAFFIC_CREDENTIAL_KEY` to a Fernet key managed outside the repository/environment file. Generate a key with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` and store it using the deployment secret manager. Keep the key stable; rotating it makes previously saved RTSP URLs undecryptable, so reconfigure those sources after rotation. RTSP URLs are encrypted in the Traffic database. RTSP creation is denied unless the hostname is listed in the comma-separated `URJASETU_TRAFFIC_RTSP_ALLOWED_HOSTS`; also restrict network access at the host/firewall level. Browser webcam use requires a browser-supported secure context (HTTPS or localhost) and the operator's explicit camera permission.

Camera lanes, counting lines, meters-per-pixel and congestion thresholds are operator-provided settings. Threshold defaults are heuristics, not calibrated municipal standards. Without configured lane polygons, queue length is unavailable and congestion uses visible tracked vehicles; physical speed is omitted without a measured scale. Face/license-plate blurring is not implemented. Use only authorized footage, and do not treat the advisory recommendations as automatic traffic-control instructions.
| `1883` | MQTT | Eclipse Mosquitto / `amqtt` Fallback | Local telemetry (`urjasetu/#`) & derived edge outputs |
| `8883` | MQTT/TLS | Eclipse Mosquitto (Docker) | Mutual TLS + topic ACLs (`deploy/mosquitto/acl`) |
| `8081` | gRPC | Flower Server — Energy (`platform/fl_server.py`) | Energy federated training rounds |
| `8082` | gRPC | Flower Server — Industrial (`platform/fl_server.py`) | Predictive maintenance FL rounds |
| `8083` | gRPC | Flower Server — Civic (`platform/fl_server.py`) | Traffic forecast FL rounds |

---

## Demo RBAC Accounts (Seeded in `config/platform.yaml`)

| Username | Password | Role | Permitted Scope |
|---|---|---|---|
| `admin` | `admin` | `platform_admin` | Full governance across all verticals, FL, & security |
| `utility_admin` | `admin` | `utility_admin` | Energy grid, theft cases, Energy FL orchestration |
| `operator_tex` | `urjasetu-tex-op` | `industry_operator` | Factory `IND-AMR-TEX01` machines, RUL & work orders |
| `civic_officer` | `urjasetu-civic-auth` | `civic_authority` | Amravati junctions, Webster signals, streetlights & water |
| `auditor` | `urjasetu-auditor` | `auditor` | Read-only privacy ledger, audit log, attack results, benchmarks |

---

## Documentation Suite

- [System Architecture & Data Boundaries](docs/ARCHITECTURE.md)
- [Threat Model & Cryptographic Controls](docs/THREAT_MODEL.md)
- [Multi-Vertical, Edge ONNX, Attack & Scalability Benchmarks](docs/BENCHMARKS.md)
- [Raspberry Pi 4 / NVIDIA Jetson Hardware Porting Guide](docs/HARDWARE_PORTING.md)
- [Scope, Assumptions & Honest Limitations](docs/LIMITATIONS.md)
- [Pitch Deck Brief, Results & PS-06 Coverage Matrix](docs/PITCH_DECK_BRIEF.md)
- [One-Page Architecture Diagram (SVG)](docs/architecture_onepager.svg)
- [OpenAPI Schema](docs/openapi.json) · [Postman v2.1 Collection](docs/UrjaSetu_ControlPlane.postman_collection.json) · [HTTPie Examples](docs/httpie_examples.sh)
