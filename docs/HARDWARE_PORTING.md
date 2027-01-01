> **Scope** · This older conceptual guide is for simulation infrastructure. For PS-06 use [the Wi-Fi and USB quickstart](QUICKSTART_HARDWARE.md). Never bridge the simulator actuator topic to real devices.

# Hardware Porting Guide: Deploying `edge/` to Raspberry Pi 4 & NVIDIA Jetson

UrjaSetu's edge runtime (`edge/`) is container-tested against a constrained **1 vCPU / 512 MB RAM** profile (`deploy/Dockerfile.edge`, `deploy/docker-compose.yml`). Follow these exact steps to move from simulated telemetry (`sensors/`) to physical edge hardware.

---

## 1. Target Hardware Profiles

| Device | Arch | OS | Recommended Inference EP | Expected Footprint |
|---|---|---|---|---|
| **Raspberry Pi 4 Model B (2/4 GB)** | `aarch64` | Raspberry Pi OS Lite (64-bit) / Ubuntu 22.04 | `onnxruntime` CPUExecutionProvider (`INT8` models) | ~95 MB RSS, <1 ms p95 |
| **NVIDIA Jetson Orin Nano** | `aarch64` | JetPack 6.x (L4T R36) | `onnxruntime-gpu` (`TensorrtExecutionProvider` / `CUDAExecutionProvider`) | ~180 MB RSS |

---

## 2. Bare-Metal Setup Steps (ARM64)

### Step A — System Dependencies & Python 3.11
```bash
sudo apt-get update && sudo apt-get install -y python3.11 python3.11-venv libsqlite3-0 openssl
mkdir -p /opt/urjasetu && cd /opt/urjasetu
git clone <repo-url> .
python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install numpy pydantic pyyaml paho-mqtt psutil onnxruntime flwr cryptography
```
*(For Jetson with GPU acceleration, install NVIDIA's Jetson wheel of `onnxruntime-gpu` matching your JetPack CUDA version instead of CPU `onnxruntime`.)*

### Step B — Provision Node Identity & mTLS Credentials
Generate node certificates and `Ed25519` signing keys on a secure provisioning host (or reuse `scripts/generate_certs.py` in lab testing), then copy **only that node's enclave files** to `/opt/urjasetu/deploy/certs/`:
- `/opt/urjasetu/deploy/certs/ca.crt`
- `/opt/urjasetu/deploy/certs/clients/<NODE_ID>.crt` & `<NODE_ID>.key`
- `/opt/urjasetu/deploy/certs/ed25519/<NODE_ID>_priv.pem`
- `/opt/urjasetu/deploy/certs/tokens/<NODE_ID>.jwt`

Set strict file permissions:
```bash
chmod 600 deploy/certs/ed25519/*_priv.pem deploy/certs/clients/*.key
```

### Step C — Configure `config/platform.yaml`
Point the node at your central Mosquitto TLS broker & Flower gRPC coordinator IP:
```yaml
mqtt:
  host: "<CENTRAL_BROKER_IP>"
  port: 8883
phase4:
  grpc_host: "<CENTRAL_FL_SERVER_IP>"
phase5:
  tls:
    enabled: true
```

### Step D — Replace Simulated Sensor Stream with Physical Field Adapters
Do **not** deploy `sensors/` simulators on field hardware. Instead, publish field readings directly to the **local loopback MQTT broker** (`127.0.0.1:1883`) on the Pi/Jetson conforming to [`sensors/schemas.py`](../sensors/schemas.py) (`SensorReading`, setting `is_simulated=false`):
- **Energy Meters (DLMS/COSEM or Modbus RS-485)**: Read active power/voltage via `pymodbus` or `gurux-dlms` every interval and publish JSON to `urjasetu/energy/<NODE_ID>/<METER_ID>/telemetry`.
- **Industrial IIoT (Accelerometer / VFD PLC)**: Read RMS vibration, kurtosis, motor current, temperature, and RPM via OPC-UA (`asyncua`) or Modbus TCP and publish to `urjasetu/industrial/<NODE_ID>/<MACHINE_ID>/telemetry`.
- **Civic Junctions / Water / Lights**: Bridge traffic loop/camera counter JSON, DALI streetlight controller telemetry, and ultrasonic tank sensors onto `urjasetu/civic/CIV-AMR-CITY01/<DEVICE_ID>/telemetry`.

Listen to `urjasetu/control/actuators` on the local hardware adapter and gate physical relays strictly through an emergency manual interlock.

### Step E — Run as a Persistent `systemd` Service
Create `/etc/systemd/system/urjasetu-edge.service`:
```ini
[Unit]
Description=UrjaSetu Edge AI Agent
After=network-online.target

[Service]
WorkingDirectory=/opt/urjasetu
ExecStart=/opt/urjasetu/.venv/bin/python -m edge.node --node-id IND-AMR-TEX01 --vertical industrial
Restart=always
RestartSec=5
MemoryMax=512M
CPUQuota=100%

[Install]
WantedBy=multi-user.target
```
Enable and monitor:
```bash
sudo systemctl daemon-reload && sudo systemctl enable --now urjasetu-edge
journalctl -u urjasetu-edge -f
```
