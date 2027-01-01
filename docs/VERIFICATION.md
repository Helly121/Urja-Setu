# PS-06 software verification

Base 7162a60 on Windows, Python 3.11.16, Node 24.13.0, npm 11.6.2. No boards attached. No claim of physical safety, achieved device sampling rates, hardware accuracy, field performance, production security, differential privacy or secure aggregation from these checks.

## Repository audit and baseline

Reviewed the tracked project layout, CI, deployment, docs, tests, navigation and simulation fallback, Python sensors, feature and ONNX paths, Flower clients and orchestration, MQTT routing, control-plane storage, governance, credentials and audit. The existing sensor models target grid and industrial simulation ranges. platform/database.py and ingest.py mark records simulated. The existing MQTT actuator topic and browser replay credentials cannot authorize USB. The legacy Raspberry Pi porting guide described a conceptual actuator bridge unsuitable for this bench. Keep simulation endpoints and demo credentials isolated from any physical network.

The implementation uses separate FastAPI processes with same-origin polling and source-specific SQLite stores. It reuses the React shell, chained security/audit.py, civic simulator and in-process FL code. It deliberately excludes USB from the old MQTT, WebSocket, simulated decision and Flower control paths. Existing civic routes and replay fixtures remain. The two physical zones never aggregate their weights together.

- Original npm tests passed 16/16 and production build passed with chunk-size warning.
- Default Python 3.14 environment lacked dependencies, causing 10 collection errors. The original requirements were unsatisfiable due to amqtt and Flower Typer bounds. SQLAlchemy was imported without a direct requirement. Selected amqtt 0.11.3, Flower 1.32.0 and SQLAlchemy 2.0.59. Python 3.11 then showed 6 pre-existing collection errors from inheriting nn.Module when PyTorch was absent. Fixed the guard. All 55 original Python tests passed. No PyTorch installation required.
- Standalone PlatformIO dependency setup downloaded packages but rejected the install_dependencies build target. Normal PlatformIO run succeeded for both environments. Use the documented build commands.

## Final commands and results

| Check | Observed result |
|---|---|
| `python -m pip check` | No broken requirements |
| `python -m pytest tests src/fl_pipeline/test_fl.py -q` after installing requirements.txt and running `python scripts/generate_certs.py` | 77 passed, 0 failed, 51.15 s. One Starlette TestClient deprecation warning |
| `npm test` | 18 passed, 0 failed |
| `node --import tsx --test src/views/amravati/graph.test.mjs` | 3 passed, 0 failed |
| `npm run lint` | 0 errors, 17 warnings in existing files |
| `npm run build` | TypeScript and Vite passed. Existing large bundle warning |
| `python -m scripts.prototype_browser` after installing playwright | 1 passed in headless Edge. On Linux install Chromium via playwright first |
| `python -m prototype.demo` | 10 scenario steps completed. Stop ACK mask 0, shed ACK mask 1, 3 isolated samples, duplicate 422 and unauthorized 401, two synthetic energy clients, modeled queue 22.4 vs 12.3 |
| `python -m platformio run -d firmware` in separate PlatformIO 6.1.18 environment | 2 succeeded, 0 failed. Industrial RAM 22,572 B, flash 299,789 B. Energy RAM 21,984 B, flash 291,533 B. OneWire extra-token warnings |
| Optional MLflow 2.22.2 local SQLite | Registered synthetic-industrial version 1. SQLAlchemy 2.1 initially failed the MLflow import, fixed with 2.0.x |

The 22 prototype Python tests include strict wire framing and identity, a mocked pyserial port, reboot/link cases, stale, duplicate and unsupported tickets, manual cutoff, watchdog, rejection, loss of ACK, malformed input, sensor failures, thermal, stall and current trips, shutdown, recovery, scoped API, replay, privacy rejection, partition and fresh sync, verified loopback TLS, ONNX parity, corrupted profile rejection, local candidate selection and rollback. Physical-schema fixtures use synthetic data and temporary storage. Browser coverage runs the built React app against two virtual workers, checks charts, confirms reset/start/stop ACKs and a vibration alert, then signs in as viewer and checks raw and control elements are absent.

## Local ONNX microbenchmark

Single laptop CPUExecutionProvider, one FP32 graph call per synthetic frame. Values include call overhead and exclude feature extraction, serial, network and dashboard. Throughput is the reciprocal of mean call duration. Results vary between runs.

| Zone | Calls | p50 ms | p95 ms | p99 ms | Calls/s |
|---|---:|---:|---:|---:|---:|
| Industrial | 300 | 0.0355 | 0.1154 | 0.2008 | 19,289 |
| Energy | 600 | 0.0505 | 0.0920 | 0.2376 | 19,479 |

These runs matched the reference maximum deviation within test tolerance. No quantization, real failure labels or RUL evaluation. The dashboard reports separate live NumPy timings.

## Remaining work at the bench

Follow [the acceptance checklist](HARDWARE_SETUP.md) and [calibration](CALIBRATION.md). Verify the exact relay polarity, electrical limits, no-voltage release, contact behavior, startup, sample rates, disconnect timing, USB bridge resets and measured sensor performance. No physical wiring, upload or load tests were performed. The three-laptop topology was exercised using local HTTPS and mock failures only. Linux, real LAN, long-duration operation, DVC and external Prometheus/Grafana instances were not tested. Prometheus exposition was tested. Optional DVC and Grafana are documented operator workflows. The USB protocol trusts local port access. Keys identify roles, not individual humans. Control approval is a single local operator action. Disk retention, key distribution, physical isolation and certificate trust remain site responsibilities.
