# Civic Intelligence · PS-06 demonstration

The primary civic use case is an offline **synthetic adaptive-traffic simulation** for three logical junctions named Rajkamal Chowk, Irwin Chowk and Jaistambh Chowk. Names are illustrative; no actual traffic measurements, calibrated junction geometry or municipal signals are used. Industrial and Energy hardware integration is unchanged. The former camera/MP4 system remains an optional authenticated workspace.

## Scope and organizer alignment

The PS-06 brief asks for edge AI, privacy-preserving processing, federated learning, predictive/anomaly intelligence, and a working use-case demo. This civic module demonstrates the following locally:

| Theme | Demonstration |
|---|---|
| Real-time edge processing | Three independently running browser workers with their own generated directional observations and controller state |
| Civic optimization | Matched simulations comparing fixed timing against adaptive timing using identical arrival streams and service capacity |
| ML and anomaly detection | Lagged-count regression forecasts, forecast deviation alerts and fixed-plan fallback on simulated sensor loss |
| Federated learning | Six rounds of local regression training and sample-weighted FedAvg; 3 participants and 18 model updates, held-out evaluation before deployment |
| Privacy | Field allowlists on the coordinator boundary, raw-field rejection demonstration, no camera frames or training rows sent to the coordinator |
| Resilience | Simulated uplink partition; the worker keeps processing locally, then reconnects with its latest summary |
| Explainability and evaluation | Decision rationale, phase timing, queue chart, delay and served-vehicle comparison, summary report export |

The worker boundary demonstrates local data minimization, **not** cryptographic isolation against a malicious browser, secure aggregation, differential privacy, authenticated device networking or a physical network outage. The existing multi-service Flower/TLS/DP experiments remain separate and should be demonstrated independently for those claims. No municipal actuator is controlled. The simplified phase constraints are checks for this simulation only and not certified traffic safety rules.

## Run

With Node.js 22.12+ (or 24), at the repository root:

```sh
npm ci
npm test
npm run build
npm run preview -- --host 127.0.0.1 --port 5179
```

Visit http://127.0.0.1:5179/#/civic-intelligence. If the application requests sign-in, use the documented offline demo platform admin account or civic officer. The civic simulation needs no Python runtime, cameras, external basemap or hardware. The same route is available in the integrated prototype at port 8765 after the usual prototype setup.

## Recommended live demo

1. Open Civic Intelligence as platform admin or civic officer and pause the simulation. Select Morning rush and reset for a clean seeded experiment. Wait until all three workers show streaming.
2. Select **Train 6 federated rounds**. Show the reported actual parameters-only training progress and held-out MAE; the model deploys if it meets the synthetic persistence baseline.
3. Select **Run +15 min** once. Compare matched queues, cumulative queue delay and served vehicles at each junction. Use the scenario selector to repeat for evening rush and balanced traffic. A scenario change/reset clears prior measurements and the trained model; train again before comparing the model benchmark.
4. Resume playback, select **Pause simulated uplink** for one node, and observe its stale snapshot while other nodes continue. Restore the uplink and show the number of simulated seconds processed while the link was paused.
5. Select Sensor loss; run beyond 3 simulated minutes. Show that the controller selects the equal split at the cycle boundary and no longer uses unavailable sensor observations. Test raw-field rejection and export the summary JSON.
6. Explain the limitations without claiming actual Amravati delay savings, live camera measurements or encryption of worker messages.

## Reproducible evaluation

```sh
node --import tsx scripts/civic_benchmark.mjs
```

Six rounds from the persistence initialization produce a synthetic held-out MAE of **3.1804** vehicles/cycle vs **3.2443** for persistence, on 1,224 directional examples drawn from distinct deterministic synthetic episodes. The following 15-minute comparison aggregates across all three junctions by arrivals, with the candidate model deployed from the beginning and an identical demand stream for the two policies.

| Scenario | Arrivals | Fixed (s) | Adaptive (s) | Delay reduction |
|---|---:|---:|---:|---:|
| Morning rush | 1197 | 95.40 | 37.50 | 60.69% |
| Evening rush | 1219 | 127.58 | 56.42 | 55.78% |
| Balanced | 1147 | 28.58 | 29.58 | -3.50% |
| Capacity restriction | 1197 | 105.25 | 68.44 | 34.97% |
| Sensor loss | 1197 | 95.40 | 86.21 | 9.63% |

Delay means cumulative queued vehicle-seconds divided by all arrivals, including those still waiting at the measurement horizon. This is not mean travel time or mean completed-vehicle waiting time. Each junction has two competing directional queues, 60-second cycles, two 3-second all-red intervals, at least 12 seconds green per direction, and simplified service of one vehicle every 2 seconds during green (4 seconds for the restricted direction after 180 seconds). A deadband avoids reacting to nearly balanced pressure. Results can be worse than fixed timing, as the balanced example demonstrates. Do not extrapolate to real-world savings or emissions.

## Verification and limitations

The frontend test suite includes conservation, bounded mutually exclusive signal phases, deterministic demand, missing-sensor fallback, summary schema and raw-field rejection, compatible parameter aggregation, intended route access, and a Node worker-thread rehearsal executing the real worker module including partition/reconnection. Production TypeScript/Vite build passes; its large main-bundle warning remains. A visual browser end-to-end test could not be run in the development environment because a browser binary was unavailable, so complete a manual frontend rehearsal before the event. Real-world traffic calibration, multi-machine civic communication, actual field deployment and jurisdictional signal approval are outside this module.
