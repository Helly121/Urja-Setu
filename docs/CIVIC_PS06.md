# UrjaSetu · Civic Intelligence V2 — PS-06 judge rehearsal

## 1. Purpose and scope

PS-06 (Privacy-Preserving Edge AI for Industrial & Civic Automation) asks for an end-to-end framework, not a single feature: real-time local processing, AI/ML, federated learning, secure processing, anomaly detection, intelligent automation, user roles and a working demo. Our civic prototype models adaptive traffic signals at three logical Amravati junctions. Industrial and Energy retain their existing ESP32 / software integration. The previous video-analytics implementation remains an optional authenticated workspace.

This civic module is a **synthetic digital twin**, not a live municipal traffic feed. Junction names are illustrative; geometry, demand, vehicle service and results are not calibrated to real roads. It has no route to a real signal controller. The existing Python civic telemetry simulation, Flower/ONNX platform and optional CCTV/YOLO pipeline are separate; they are not silently substituted for this data source.

## 2. Start and run

With Node.js 22.12+ (or 24), open PowerShell at the repository root:

```powershell
npm ci
npm test
npm run civic:demo
```

Open http://127.0.0.1:5179/#/civic-intelligence. Use this exact localhost URL: Web Crypto requires a secure context (localhost or HTTPS). No Python, Wi-Fi router, camera, API key or physical board is required for this civic demo. Keep the server terminal running. An existing session with a non-civic role can return to Landing and select Civic Intelligence + Platform Admin, Civic Authority or Security & Privacy Auditor. The landing selector uses existing demo account presets. The admin/civic role can run controls; the auditor can view the synthetic workspace but cannot initiate controls/training. This offline RBAC is UI-level demonstration, not a production login/security boundary. The existing integrated hardware prototype serves the same route at port 8765 after its usual setup.

## 3. Source, schema and data lifecycle

| Component | Exact implementation / source |
|---|---|
| Generator | `src/views/civic/engine.ts`: seeded LCG pseudorandom samples, one binary arrival per direction per simulated second; live synthetic arrivals, not a CSV or external API |
| Nodes | Rajkamal Chowk (scale 1.06), Irwin Chowk (0.90), Jaistambh Chowk (0.98). Separate browser Workers; demand seed = 729 + node index × 97 |
| Demand | Morning / evening asymmetric rates (0.32 vs 0.095 veh/s), balanced 0.20 veh/s per direction, plus sinusoidal variation and node scaling. Rates constrained to 0.03–0.43 veh/s. |
| Inputs | Two arrival flags per second; directional counts accumulated over 60 seconds. Physical analogy: IR/loop/edge-local camera counting results, not identities or frames. No real sensor is connected to this civic simulation. |
| Faults | East–west service capacity halved from 180 seconds in restriction scenario. Sensor flags stop reaching the forecast pipeline from 180 seconds in dropout. Simulation ground truth still advances so the experiment remains fair. |
| Data retention | Raw generated flags are processed in worker memory; only current cycle and two lagged aggregate directional rates are retained for live forecasting. No raw observations logged or exported. Local synthetic training examples reside in each worker during the session. |
| Training data | Per node: 18 independent generated episodes × 2 directions × 34 supervised next-cycle examples = 1,224. Total 3,672. Seed 4200 + node index × 97. |
| Held-out validation | Separate seed (training seed + 50,000), six episodes × two directions × 34 = 408 per node, total 1,224. Used for candidate deployment gate; not an untouched external real-world test set. |
| Coordinator-visible | Current source/tick, aggregate counts/queues, served vehicles, phase, timing, forecast and error summaries, sensor state, local inference timing; public keys and masked weighted model vectors, sample counts, aggregate evaluation statistics. Summary schema is an exact field allowlist. |
| Export | JSON includes selected synthetic summary, scenario results, validation metrics, privacy rejection/counts and operational events. No raw frames, training rows, private keys or individual unmasked updates. The payload byte count measures accepted summary JSON bytes, not actual network bandwidth. |

## 4. Edge algorithm and control

Each logical worker runs both the conventional fixed plan and adaptive plan on **exactly the same** generated arrivals/capacity. Arrived = served + queued, checked for both. The local regression predicts a directional arrival rate for the next cycle from features:

```text
x = [1, last directional arrival rate, prior directional arrival rate,
     sin(cycle_index / 6), direction (+1 NS / -1 EW)]
y = next cycle directional arrival rate
prediction = clip(dot(model_weights, x), 0, 0.75)
```

The worker trains with squared-error gradient descent (25 local epochs per round, learning rate .08). Persistence uses the previous observed rate as the forecast. The forecast is computed at a cycle boundary and expressed as vehicles per 60s on the dashboard. An alert is raised if the previous forecast misses an observed direction by more than 0.13 vehicles/s (7.8 vehicles/cycle); this is a synthetic detection threshold, not a calibrated safety classification. The forecast inspector reports the last complete observed counts, predicted counts for the current cycle, and previous two-direction MAE.

Adaptive timing uses demand pressure = predicted count + 0.65 × local queued vehicles + 1. Allocate 54 seconds of green across two competing directions in proportion to pressure, with minimum 12 seconds for either; a 0.18 normalized imbalance deadband retains 27/27 if balanced. Two three-second all-red intervals complete the 60-second cycle. Service is one vehicle every two green seconds (four on the restricted approach). A missing-sensor flag triggers an equal split at the cycle boundary. This is a simple two-direction model, not a real signal controller or certified road-safety design.

## 5. Secure-processing and FL demonstration

```text
Three isolated browser workers
  private synthetic episodes -> local gradient descent (5 parameters)
            |
  Web Crypto P-256 ECDH key agreement
  HMAC-SHA256 round-specific pairwise masks
            |
  masked weighted integer vectors + sample counts
            v
  browser coordinator: add 3 vectors modulo 2^32
  divide by quantization scale × total samples
            |
  global model -> all workers -> held-out validation
            |
  MAE <= persistence? deploy : retain previous model
```

Each training session generates fresh non-exportable private keys; public keys are relayed among three worker identities. For each pair, both clients derive the same round-specific vector with HMAC-SHA256 and add/subtract it in the uint32 ring. Pairwise masks cancel only in the sum of all three uploads. Local weights are sample-weighted and quantized at scale 10,000 before masking. Six rounds complete 18 masked updates; only the aggregate is recovered in the coordinator. The wire inspector displays a real masked packet, not invented security metrics. The three-client protocol is fail-closed on incomplete updates and does not deploy a partial candidate.

**Threat model:** honest-but-curious, non-colluding coordinator following the protocol; no independent public-key authentication, dropout recovery, model-poisoning resistance, differential privacy or defense against a compromised browser/coordinator or colluding clients. Web Workers are logical isolation, not separate physical computers. The role controls and communication are local, not an authenticated city network. Model parameters and aggregate statistics can still reveal information; do not claim absolute privacy or zero information leakage. The existing real multi-service Flower/TLS/DP experiments remain separate. The forbidden-field test sends a known synthetic sentinel on the actual worker channel; the receiver rejects the malformed summary. It never sends real raw records.

## 6. One-click presentation (recommended)

1. Open Civic Intelligence; confirm three streaming nodes and SIMULATION ONLY.
2. Click **Run complete judge demo**. Local playback pauses; new keys are exchanged, six rounds train from persistence, the candidate passes the held-out MAE gate, and all five scenarios run on the three workers from fresh seeded conditions. The UI also sends a prohibited synthetic-field probe and performs a real worker-message simulated uplink pause, advances all nodes by 120 simulated seconds, restores the link, and reports the number of seconds the paused node progressed. No internet outage is claimed.
3. Show top validation cards and the benchmark charts. The chart includes **fixed**, **adaptive persistence**, and **adaptive FedAvg**, so judges can separate the effect of adaptive timing from the model. The benchmark is independent of the live simulation clock.
4. Click **Run +15 min** to advance the currently selected interactive scenario. Show two side-by-side signal twins, queue trend (intermediate real summaries), directional forecast inspector, sensor readings and privacy packet. Select another junction to show independent state.
5. Manually pause an uplink, advance time and reconnect to repeat resilience proof. Select Sensor loss, advance beyond 3 minutes and point to equal green fallback and unavailable forecast. Scenario changes/reset clear the prior model/results; rerun the judge demo if needed. Export JSON before resetting.
6. Explain that a real deployment needs authorized directional detector counts, calibration of arrival/saturation models, authenticated endpoint identities, independent edge hosts, verified secure aggregation and municipal permission.

## 7. Measured results

Reproduce the actual worker-message flow with `npm run civic:benchmark`.

Six masked rounds: held-out MAE **3.1804** vehicles/cycle vs persistence **3.2443** (1.97% improvement), 1,224 held-out direction examples. Model quality is modest; adaptive control itself is the main traffic benefit in this synthetic experiment.

| Scenario | Arrivals | Fixed delay (s) | Adaptive persistence (s) | Adaptive FedAvg (s) | FedAvg vs fixed | Adaptive / fixed served |
|---|---:|---:|---:|---:|---:|---:|
| Morning rush | 1197 | 95.40 | 37.57 | 37.50 | 60.69% lower | 1117 / 926 |
| Evening rush | 1219 | 127.58 | 55.88 | 56.42 | 55.78% lower | 1122 / 925 |
| Balanced | 1147 | 28.58 | 29.66 | 29.58 | 3.50% higher | 1076 / 1079 |
| Capacity restriction | 1197 | 105.25 | 67.91 | 68.44 | 34.97% lower | 1015 / 906 |
| Sensor loss | 1197 | 95.40 | 86.21 | 86.21 | 9.63% lower | 941 / 926 |

Each 15-minute benchmark row is weighted by total arrivals from three nodes; same input streams for all three policies and candidate model available from time zero. Delay = total accumulated queued vehicle-seconds / all arrivals, including those still waiting. It is not completed-trip travel time. Some scenarios favor a simpler policy: no claim of universal superiority, actual city savings, emissions reductions or field accuracy.

## 8. PS-06 evidence checklist

| Organizer concept | Evidence |
|---|---|
| Real-time edge processing | Selected node's generated count, local processing time and advancing live series |
| AI/ML | Lagged-count learned forecast, held-out loss, deployment gate and reasoning |
| Federated learning | Six real local rounds, three key exchanges and 18 masked updates |
| Secure data processing | Strict summary and masked update schemas, actual malformed worker probe rejected, pairwise-mask sum |
| Traffic management | Two matched signal twins and five experiment outcomes |
| Anomaly/fault monitoring | Forecast deviation and sensor-loss fallback |
| Reliability | Independent worker state progresses through simulated uplink loss |
| Clear roles | Admin and civic authority initiate; auditor observes |
| Scalability | Three logical nodes work independently; real multi-host/load scaling is future validation |

## 9. Verification and remaining limitations

Automated JS suite covers phase safety, conservation, reproducibility, sensor loss, rejected raw fields, masked aggregation round cancellation on three clients, refusal of missing participants, real worker exchange and all five scenarios. Production build passes with existing large main-bundle warning. The browser rendering/shell interaction could not be run here because the environment lacks a usable Chromium binary. Run the manual presentation checklist on the target laptop before judging. For optional automated browser validation, run `python -m pip install playwright`, `python -m playwright install chromium`, then (while the preview server is running) `python scripts/civic_browser.py`. The script is provided but its browser execution is unverified here. CLI worker rehearsal is not a full browser E2E, real-world traffic experiment or hardware validation.
