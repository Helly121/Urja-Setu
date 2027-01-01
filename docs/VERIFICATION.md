# PS-06 software verification

Base 7162a60 on Windows, Python 3.11.4 (initial baseline on 3.11.16), Node 24.13.0, npm 11.6.2. No boards attached. No claim of physical safety, achieved device sampling rates, hardware accuracy, field performance, production security, differential privacy or secure aggregation from these checks.

## Repository audit and baseline

Reviewed the tracked project layout, CI, deployment, docs, tests, navigation and simulation fallback, Python sensors, feature and ONNX paths, Flower clients and orchestration, MQTT routing, control-plane storage, governance, credentials and audit. The existing sensor models target grid and industrial simulation ranges. platform/database.py and ingest.py mark records simulated. The existing MQTT actuator topic and browser replay credentials cannot authorize USB. The legacy Raspberry Pi porting guide described a conceptual actuator bridge unsuitable for this bench. Keep simulation endpoints and demo credentials isolated from any physical network.

The implementation uses separate FastAPI processes with same-origin polling and source-specific SQLite stores. It reuses the React shell, chained security/audit.py and in-process FL code. It deliberately excludes USB from the old MQTT, WebSocket, simulated decision and Flower control paths. Existing civic routes and replay fixtures remain. The prototype performs no civic inference or presentation. Its independent navigation entry leaves the original navigation list intact. The final diff against 7162a60 contains no civic or Amravati implementation or test changes. The two physical zones never aggregate their weights together.

- Original npm tests passed 16/16 and production build passed with chunk-size warning.
- Default Python 3.14 environment lacked dependencies, causing 10 collection errors. The original requirements were unsatisfiable due to amqtt and Flower Typer bounds. SQLAlchemy was imported without a direct requirement. Selected amqtt 0.11.3, Flower 1.32.0 and SQLAlchemy 2.0.59. Python 3.11 then showed 6 pre-existing collection errors from inheriting nn.Module when PyTorch was absent. Fixed the guard. All 55 original Python tests passed. No PyTorch installation required.
- Standalone PlatformIO dependency setup downloaded packages but rejected the install_dependencies build target. Normal PlatformIO run succeeded for both environments. Use the documented build commands.

## Final commands and results

| Check | Observed result |
|---|---|
| `python -m pip check` | No broken requirements |
| `python -m pytest -q` after installing requirements.txt and running `python scripts/generate_certs.py` | 105 passed, 0 failed, 60.66 s. One Starlette TestClient deprecation warning |
| `npm test` | 28 passed, 0 failed |
| `node --import tsx --test src/views/amravati/graph.test.mjs` | 3 passed, 0 failed |
| `npm run lint` | 0 errors, 3 existing warnings in Amravati files (down from 17 across the repository) |
| `npm run build` | TypeScript and Vite passed. Existing large bundle warning |
| `python -m scripts.prototype_browser` after installing playwright | 2 consecutive passes in headless Edge. On Linux install Chromium via playwright first |
| `python -m prototype.demo` | 10 scenario steps completed. Stop ACK mask 0, shed ACK mask 1, 3 isolated samples, duplicate 422 and unauthorized 401, three synthetic energy clients, overcurrent trip with both outputs off |
| `python -m platformio run -d firmware` in separate PlatformIO 6.1.18 environment | 4 succeeded, 0 failed. USB Industrial RAM 22,572 B, flash 299,793 B. USB Energy RAM 21,984 B, flash 291,549 B. Wi-Fi Industrial RAM 50,848 B, flash 917,357 B. Wi-Fi Energy RAM 50,260 B, flash 908,961 B. OneWire extra-token warnings on the clean build |
| Optional MLflow 2.22.2 local SQLite | Registered synthetic-industrial version 1. SQLAlchemy 2.1 initially failed the MLflow import, fixed with 2.0.x |

Default pytest discovery previously collected 88 tests and omitted the control-plane and end-to-end directories. The discovery fix raised that count to 97 before the eight wireless cases were added. The GitHub workflow and `make test` use the same discovery settings. The MinGW Make dry run resolved the three expected commands and `mingw32-make test-frontend` passed both JavaScript suites. These are local results.

## Wireless verification

The eight tests in `tests/prototype/test_wireless.py` cover provisioning for each zone, loopback TLS 1.2 wire compatibility, rejection of another client certificate and mismatched pins, bounded reads, a missing ACK, invalid command source, connection recovery, manual restart enforcement and simultaneous zone operation. The physical transport fixture uses temporary certificates, an isolated database and an emulated peer. No real hardware data was recorded. Both `python -m scripts.prototype_browser --wifi` and the default browser run passed. The wireless run verified both virtual Wi-Fi badges, mutual TLS and numeric ACK RTT display. No real hotspot, ESP32 TLS handshake, radio range, NVS storage, board memory under load or physical reconnect timing has been measured.

The 50 prototype Python tests include strict wire framing and identity, a mocked pyserial port, reboot/link cases, stale, duplicate and unsupported tickets, manual cutoff, watchdog, rejection, loss of ACK, malformed input, sensor failures, thermal, stall and current trips, shutdown, recovery, scoped API, replay, privacy rejection, partition and fresh sync, verified loopback TLS, ONNX parity, corrupted profile rejection, local candidate selection and rollback. Physical-schema fixtures use synthetic data and temporary storage. Browser coverage runs the built React app against two virtual workers, checks charts, confirms motor stop and energy shedding through the review workflow and subsequent output telemetry, verifies audit chains, runs synthetic training and benchmarking, downloads JSON and checks the 390 px mobile layout and viewer restrictions. Extra cases cover expired and consumed challenges, decline, timed fault recovery, explicit job isolation, audit corruption, domain separation and CSV export.

The bug-fix pass added checks for changed interlocks between approval and dispatch, consecutive commands before the next sample, manual cutoff after confirmation, storage failure during disconnect, duplicate JSON fields and separate replay windows after restart. The demo observes healthy sensors before approving recovery. Headless Edge also exercised shared shell routes, session recovery, district map switching, final-round playback, role switching and mocked HTTP failures from Flower. These HTTP cases exercise the client, without starting a live federation. The JavaScript suite checks login denial, malformed sessions, failed decision writes, source mismatches, inherited route names and polygon holes.

An earlier browser run lost its virtual link during startup and safely resynchronized off. The underlying cause was not isolated. We separated elapsed deadlines from wall-clock timestamps, serialized local SQLite writes and added closed error categories. A new test checks watchdog and challenge expiry against elapsed time. Two fresh browser runs then passed.

## Local ONNX microbenchmark

Single laptop CPUExecutionProvider, one FP32 graph call per synthetic frame. Values include call overhead and exclude feature extraction, serial, network and dashboard. Throughput is the reciprocal of mean call duration. Results vary between runs.

| Zone | Calls | p50 ms | p95 ms | p99 ms | Calls/s |
|---|---:|---:|---:|---:|---:|
| Industrial | 300 | 0.0355 | 0.1154 | 0.2008 | 19,289 |
| Energy | 600 | 0.0505 | 0.0920 | 0.2376 | 19,479 |

These runs matched the reference maximum deviation within test tolerance. No quantization, real failure labels or RUL evaluation. The dashboard reports separate live NumPy timings.

## Remaining work at the bench

Follow [the acceptance checklist](HARDWARE_SETUP.md) and [calibration](CALIBRATION.md). Verify the exact relay polarity, electrical limits, no-voltage release, contact behavior, startup, sample rates, disconnect timing, USB bridge resets, Wi-Fi provisioning, hotspot recovery and measured sensor performance. No physical wiring, upload or load tests were performed. The three-laptop topology was exercised using local HTTPS and mock failures only. Linux, real LAN, long-duration operation, DVC and external Prometheus/Grafana instances were not tested. Prometheus exposition was tested. Optional DVC and Grafana are documented operator workflows. The USB protocol trusts local port access. Keys identify roles, not individual humans. Control approval is a single local operator action. Disk retention, key distribution, physical isolation and certificate trust remain site responsibilities.
