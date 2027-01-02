# AquaSetu

AquaSetu is a simulation-first Civic water supply monitoring module inside the UrjaSetu control plane. Its source, treatment works, reservoirs, pumps, pipelines, zones, readings, anomaly evidence, and recommendations are explicitly illustrative simulated data. They are not official Amravati utility records, field sensor measurements, water quality certification, GPS locations, or physical control interfaces.

## Runtime

The control-plane app creates the AquaSetu tables in its existing SQLite database. A single lifecycle-managed backend loop advances a seeded simulation once per second. The water balance uses `volume += (inflow - outflow) * simulated_hours`; reservoir storage is bounded by illustrative capacity. Start, pause, resume, stop, reset, speed, and scenario changes persist across process restarts. Existing active simulation state is restored at startup.

The anomaly pipeline applies sustained engineering rules, rolling pressure statistics after the minimum history is available, and a diagonal Gaussian baseline density model trained reproducibly against synthetic normal telemetry. The ML artifact is versioned and stored at `edge/models/live/water_gaussian_baseline.json`; an incompatible artifact produces an explicit startup error. Each alert includes its detector method and measurement evidence. Recommendations are advisory and never actuate physical pumps.

## API

All `/api/water/*` routes require the normal UrjaSetu bearer token and Civic water node scope. Read routes are available to authorized Civic users; simulation and alert operations require `civic_authority` or `platform_admin`.

- `GET /overview`, `/topology`, `/assets`, `/zones`, `/sensors`, `/readings`, `/analytics`, `/alerts`, `/recommendations`, `/simulation/status`
- `POST /simulation/start`, `/pause`, `/resume`, `/stop`, `/reset`, `/speed`, `/scenario`
- `POST /alerts/{alert_id}/acknowledge`, `/resolve`, `/dismiss`

Live `water.*` events reuse the existing RBAC-scoped `/ws/stream` WebSocket. The dashboard also polls every three seconds to recover from a disconnected socket.

## Dashboard

The Civic `AquaSetu Water` navigation view shows a prominent interactive network. Clicking reservoirs opens live capacity, volume, inflow/outflow, level history and an animated water-level gauge. Clicking pipeline segments shows current endpoints, flow, pressure, status, and anomaly evidence. Pump nodes show operating state, simulated flow and power. SVG flow indicators animate only when the backend snapshot reports positive flow and the simulation is running. Every three seconds the dashboard polls as a recovery path; the RBAC-scoped WebSocket triggers immediate refreshes and reconnects after disconnects.

Scenario controls change backend state. Pipeline leakage changes the transfer segment's flow balance and pressure and creates a sustained alert/recommendation. Pump failure switches off the north booster and reduces north-zone delivery and pressure. Low reservoir begins below the configured warning threshold; high-demand scarcity increases demand and reduces supply. Reset creates initial conditions for the selected scenario; pause/resume freezes and continues the same state. A speed slider updates the backend tick multiplier.

The dashboard displays a simulated-data banner and does not claim field readiness. Queueing, water quality compliance, and real pump operation must be validated with authorized instruments and utility operators before any deployment.

## Checks

Run `python -m pytest tests/water -q` for focused simulation, persistence, anomaly, and authenticated API coverage. The tests use isolated temporary databases.
