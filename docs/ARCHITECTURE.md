# UrjaSetu System Architecture

All configuration (ports, MQTT topic conventions, DP parameters, model paths, RBAC demo users, and actuator policies) lives in [`config/platform.yaml`](../config/platform.yaml).

## High-Level Privacy-Preserving Architecture

```mermaid
flowchart TB
    subgraph L1["Layer 1: Local Simulated Physical Domains (sensors/)"]
        S_E["Energy Meters (5 Regions, 20 Meters)"]
        S_I["Amravati MIDC Machinery (3 Factories, 9 Assets)"]
        S_C["Amravati Civic Infrastructure (8 Junctions, 2 Streetlight Corridors, 2 Water Tanks)"]
    end

    subgraph L2["Layer 2: On-Premise Edge Enclaves (edge/)"]
        WIN["Sliding Window + Domain Feature Extractors"]
        INF["ONNX Runtime INT8 Engine (Pi-4 Budget: 1 vCPU / 512 MB / <20ms p95)"]
        GUARD["assert_no_raw_fields() Privacy Filter"]
        SQL["Local SQLite Store-and-Forward Buffer (Survives Partition)"]
        FLC["Flower NumPyClient + L2 Delta Clipping + X25519 Mask + Ed25519 Sign"]
    end

    subgraph L3["Layer 3: Control Plane & FL Aggregation (platform/, security/)"]
        BRK["MQTT Broker (1883 / TLS 8883 + ACLs)"]
        FLS["Flower Strategy + DP Gaussian Noise + PrivacyBudgetLedger"]
        ING["ControlPlaneIngestor -> SQLAlchemy DB (platform/data/control_plane.db)"]
        DEC["DecisionEngine + ActuatorDispatcher"]
        API["FastAPI RBAC REST API (8000) + /ws/stream"]
        LOG["SHA-256 Hash-Chained Audit Log"]
    end

    L1 -->|"Raw SensorReading (stays in enclave)"| WIN
    WIN --> INF --> GUARD
    GUARD -->|"Derived EdgeOutput + Heartbeat only"| SQL
    SQL -->|"QoS 1 Store-and-Forward"| BRK --> ING
    ING --> DEC
    DEC -->|"ActuatorCommand -> urjasetu/control/actuators"| L1
    SQL -->|"Local self-labeled vectors"| FLC
    FLC -->|"gRPC TLS (8081-8083)"| FLS
    FLS -->|"Export + INT8 Quantize + SHA-256 Manifest"| FLC
    FLS --> LOG
    ING --> API
```

## Strict Privacy Boundary

1. **Zero Raw Telemetry Off-Node**:
   - Raw sensor payloads (`urjasetu/{vertical}/{node_id}/{device_id}/telemetry`) are consumed **only** inside that enclave's `EdgeNodeAgent` process.
   - Outbound publishes on `urjasetu/{vertical}/{node_id}/edge-output` pass `assert_no_raw_fields()` ([`edge/schemas.py`](../edge/schemas.py)), rejecting any forbidden raw keys (`metrics`, `load_kw`, `vibration_rms`, `vehicles_per_lane`, etc.).
2. **Cryptographic & DP Protections (`security/`)**:
   - **L2 Clipping + Gaussian DP**: Bounds single-enclave influence ($C=1.0$, $\sigma=0.5$, $\delta=10^{-5}$) and tracks cumulative $\epsilon$ per vertical in `PrivacyBudgetLedger`.
   - **Pairwise Secure Aggregation (`X25519`)**: Client pairs derive shared seeds via `X25519` Diffie-Hellman and add $\pm$ PRG masks that cancel exactly ($\le 3 \times 10^{-8}$ float tolerance across 50 clients) in `SecAggServerSession`.
   - **Update Authenticity & Auditability (`Ed25519` + SHA-256 Chain)**: Every update carries a nonce, round ID, payload SHA-256, and `Ed25519` signature (`UpdateVerifier`), logged into an append-only hash-chained audit trail (`AuditLogger`).

## Closed-Loop Decision & Actuator Flow

```mermaid
sequenceDiagram
    participant Sim as Simulator (sensors/)
    participant Edge as EdgeNodeAgent (ONNX INT8)
    participant API as FastAPI Control Plane
    participant Op as Authorized Human Reviewer
    participant Act as ActuatorRegistry

    Sim->>Edge: Faulted telemetry (e.g. bearing_wear)
    Edge->>Edge: Window extract + INT8 inference (<1 ms)
    Edge->>API: EdgeOutput (no raw fields) via MQTT/HTTP
    API->>API: DecisionEngine proposes Maintenance Work Order (high risk)
    API-->>Op: Real-time alert over RBAC /ws/stream
    Op->>API: POST /decisions/{id}/approve or /reject
    API->>API: Verify vertical role, tenant scope, and proposed state
    API->>API: Append review action to hash-chained audit log
    Op->>API: POST /decisions/{id}/execute (approved decisions only)
    API->>API: Atomically claim execution and audit the outcome
    API->>Act: ActuatorCommand(stop_motor) on urjasetu/control/actuators
    Act->>Sim: Set rpm=0, motor_current=0, freeze RUL wear
    API->>API: Increment honest KPI counters (downtime avoided, raw bytes kept local)
```

High-risk decisions remain `proposed` until a reviewer authorized for the
decision's vertical approves or rejects them. Industry operators review
industrial decisions, utility administrators review energy decisions, and civic
authorities review civic decisions; platform administrators can review across
verticals, subject to tenant scope. Only an approved high-risk decision can be
executed, and each successful review and execution is recorded in the existing
hash-chained audit log. Low-risk actions continue to auto-execute when policy
allows; all actuator effects remain simulated.
