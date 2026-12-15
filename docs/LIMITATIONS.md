# Scope, Assumptions & Honest Limitations

UrjaSetu is an end-to-end prototype built for Hackathon PS-06. Every claim in the UI, benchmarks, and documentation respects the following explicit boundaries:

1. **All Telemetry, Devices & Actuators Are Simulated (`is_simulated: true`)**
   - No live utility SCADA endpoints, physical relays, traffic signal cabinets, or industrial PLCs are attached.
   - Smart-meter curves come from parametric diurnal load generators (`src/fl_pipeline/dataset.py`); Amravati MIDC industrial wear and hidden Remaining Useful Life come from physics-inspired wear equations (`sensors/industrial.py`, plus an optional NASA C-MAPSS loader in `sensors/cmapss.py`); Amravati civic streams model rush-hour Gaussians, Webster signal splits, streetlights, and water tanks (`sensors/civic.py`).

2. **Differential Privacy Guarantees & Composition Assumptions**
   - Server-side Gaussian DP (`sigma=0.5`, `C=1.0`, `delta=1e-5`) assumes honest execution of L2 norm clipping before noise addition and treats per-round accounting via `PrivacyBudgetLedger` conservatively (linear step composition vs tighter RDP amplification when client sampling is sub-100%).
   - Utility vs privacy trade-off is real: before Platt/threshold calibration, raw uncalibrated DP-FedAvg F1 on imbalanced Energy theft (`0.3009`) trails calibrated performance (`0.7123`) — both values are preserved transparently in `verticalResults.json`.
   - Under `no_protection` on synthetic tabular meter features with `LayerNorm + Dropout(0.2)`, gradient inversion leaks the consumer load curve strongly (`0.9914` correlation), while single-sample loss-threshold MIA sits near `~0.48–0.50` AUC because `Dropout + LayerNorm` on synthetic curves already limits per-sample memorization.

3. **Pairwise Secure Aggregation Trust & Dropout Assumptions**
   - `PairwiseSecAggClient` / `SecAggServerSession` implements simplified Bonawitz-style `X25519` pairwise masking with one-dropout mask recovery (`mask_recovery`) or round abort (`abort_and_retry`).
   - Assumes an honest-but-curious aggregator does not collude with a majority of clients to reconstruct recovery seeds, and does not yet include zero-knowledge range proofs that individual local gradients were honestly clipped before masking.

4. **Edge Self-Labeling & Production Deployment Readiness**
   - During live simulated edge operation, local SQLite training buffers record `local_label = 1.0` when faults/dropouts occur. In real field deployments, ground-truth labels (confirmed electricity theft inspections, verified bearing replacements) arrive asynchronously from work-order resolution (`ControlPlaneStore.cases` / maintenance logs).
   - Operational control-plane safety: AI anomaly scores and decisions are **advisory decision support**; high-impact actuators (`stop_motor`, `update_signal_timing`, `isolate_feeder`) explicitly require authenticated human approval (`requires_approval: true`).

5. **Single-Host Concurrency vs Distributed Scale**
   - The 50-node benchmark (`docs/scalability_report.json`) validates 50 concurrent simulated edge enclaves (`127.75 events/sec`, `194.20 ms` 50-client SecAgg+Ed25519 round) on a single SQLite/FastAPI host. Multi-city production scale (>500 nodes) should swap `sqlite` for PostgreSQL/TimescaleDB and cluster Mosquitto + Flower SuperLink horizontally.
