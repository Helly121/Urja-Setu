<div align="center">

# ⚡ UrjaSetu: Privacy-Preserving Edge AI Fabric for Energy, Industry and Cities

**PS-06 Solution — Real-time local ONNX Edge AI inference, Flower gRPC Federated Learning with Differential Privacy + X25519 Secure Aggregation, predictive maintenance, smart-city optimization, and RBAC-governed control.**

[![Python 3.11](https://img.shields.io/badge/Python-3.11-blue.svg)](https://www.python.org)
[![React 19](https://img.shields.io/badge/React-19-61DAFB.svg?logo=react)](https://react.dev)
[![TypeScript](https://img.shields.io/badge/TypeScript-6.0-3178C6.svg?logo=typescript)](https://www.typescriptlang.org)
[![Flower FL](https://img.shields.io/badge/Federated%20Learning-Flower%201.46-purple.svg)](https://flower.ai)
[![Privacy](https://img.shields.io/badge/Privacy-DP%20%2B%20X25519%20SecAgg%20%2B%20Ed25519-green.svg)](docs/THREAT_MODEL.md)
[![Simulated Data](https://img.shields.io/badge/Telemetry-100%25%20Simulated-amber.svg)](docs/LIMITATIONS.md)

</div>

---

## Architecture Overview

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

All telemetry, anomalies, machine degradation curves, traffic junctions, and actuator responses in this repository are **explicitly simulated** (`is_simulated=true`). No physical SCADA or hardware devices are attached.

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
make test                   # Python pytest + Phase 8 CI E2E smoke + npm test
make scale-test             # 50-node ONNX + API + X25519 SecAgg benchmark
```

---

## Port & Service Reference

| Port | Protocol | Service | Description |
|---:|---|---|---|
| `5173` | HTTP | Vite / React Frontend | Multi-vertical role-gated UI + Replay Mode fallback |
| `8000` | HTTP / WS | Control Plane (`platform/app.py`) | JWT RBAC REST API, `/ws/stream`, OpenAPI `/docs` |
| `8100` | HTTP | Sensor & Partition Control (`sensors/control.py`) | Fault injection (`/inject`), partition (`/partition`), `/actuator` |
| `1883` | MQTT | Eclipse Mosquitto / `amqtt` Fallback | Local telemetry (`urjasetu/#`) & derived edge outputs |
| `8883` | MQTT/TLS | Eclipse Mosquitto (Docker) | Mutual TLS + topic ACLs (`deploy/mosquitto/acl`) |
| `8081` | gRPC | Flower Server — Energy (`platform/fl_server.py`) | Energy federated training rounds |
| `8082` | gRPC | Flower Server — Industrial (`platform/fl_server.py`) | Predictive maintenance FL rounds |
| `8083` | gRPC | Flower Server — Civic (`platform/fl_server.py`) | Traffic forecast FL rounds |

---

## Demo RBAC Accounts (Seeded in `config/platform.yaml`)

| Username | Password | Role | Permitted Scope |
|---|---|---|---|
| `admin` | `urjasetu-platform-admin` | `platform_admin` | Full governance across all verticals, FL, & security |
| `utility_admin` | `urjasetu-utility-admin` | `utility_admin` | Energy grid, theft cases, Energy FL orchestration |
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
