# UrjaSetu Empirical Benchmarks

All metrics below are generated deterministically from committed JSON artifacts (`is_simulated=true`). Regenerate anytime via `make export-onnx`, `make bench-all`, `make attack-demo`, and `make scale-test`.

---

## 1. Edge ONNX Runtime Quantization (`edge/benchmarks.json`)

Measured across **500 timed inference runs** (after 30 warmup runs) under the constrained **Raspberry Pi 4 simulated profile** (`cpus: 1.0`, `mem_limit_mb: 512`, `soft_cpu_threads: 1`, latency budget $\le 20.0$ ms p95):

| Model Vertical | Input Dim | FP32 Size (KB) | INT8 Size (KB) | Size Reduction | FP32 p50 / p95 (ms) | INT8 p50 / p95 (ms) | Max \|FP32 - Source\| |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Energy MLP** | 30 | 17.33 | **7.55** | **56.43%** | 0.0455 / 0.0544 | **0.0545 / 0.0668** | `0.0` |
| **Industrial MLP (historical v1)** | 16 | 13.83 | **6.68** | **51.70%** | 0.0450 / 0.0536 | **0.0541 / 0.0653** | `0.0` |
| **Civic MLP** | 12 | 12.83 | **6.42** | **49.96%** | 0.0450 / 0.0548 | **0.0545 / 0.0673** | `0.0` |

Every INT8 model runs under **0.07 ms p95** (over 290x faster than the 20 ms real-time budget).

The Industrial row is a historical benchmark for the legacy 16-input schema. It is not
compatible with the current 13-feature Industrial extractor; no v2 ONNX model has been
trained or benchmarked yet.

---

## 2. Multi-Vertical Federated Learning Results (`src/data/verticalResults.json`)

Evaluated across **5 seeds** (`[42, 43, 44, 45, 46]`), **20 FL rounds**, **3 local epochs**, **DP ($\sigma=0.5$, $C=1.0$, $\delta=10^{-5}$, $\epsilon \approx 10.0$)**:

### Energy — Electricity Theft & Anomaly Decision Support
- **Calibrated DP-FedAvg (Primary Headline)**: F1 = `0.7123` (Precision = `1.000`, Recall = `0.5532`)
  - *Raw DP-FedAvg F1 before threshold/Platt calibration (preserved for transparency)*: `0.3009` (Precision = `0.1792`, Recall = `0.9362`)
- **5-Seed DP-FedAvg**: Platt-calibrated F1 = `0.7251 ± 0.0507` · Threshold-tuned F1 = `0.7120 ± 0.0695` · ROC-AUC = `0.8444 ± 0.0295`
- **Feeder Theft-Risk Ranking**: Precision@10% = `0.7873 ± 0.1128` · Precision@15% = `0.5462 ± 0.0719`

### Industrial — Predictive Maintenance (Non-IID Amravati MIDC Factories)

| Paradigm | Task A: Fault ROC-AUC | Task A: Fault F1 | Task B: RUL MAE (hrs) | Task B: Asymmetric Late Penalty |
|---|---:|---:|---:|---:|
| **Centralized (Upper Bound)** | `1.0000 ± 0.0000` | `0.9495 ± 0.0342` | `10.57 ± 4.29` | `1.31 ± 0.77` |
| **Local-Only (Isolated)** | `0.9869 ± 0.0101` | `0.8266 ± 0.0552` | `21.12 ± 2.36` | `18.26 ± 7.00` |
| **DP-FedAvg** | `0.9965 ± 0.0018` | `0.9197 ± 0.0208` | `20.25 ± 4.71` | `9.58 ± 5.72` |
| **DP-FedProx ($\mu$ proximal)** | `0.9964 ± 0.0020` | `0.9186 ± 0.0277` | **`19.89 ± 3.35`** | **`8.37 ± 3.20`** |

DP-FedAvg/DP-FedProx cut dangerous late-warning RUL penalties by more than **2x** compared to isolated factory-only training while keeping factory sensor traces local.

### Civic — Amravati Traffic Forecast & Resource Optimization
- **15-Min Queue Forecast MAE (vehicles/lane)**: Centralized `1.5309 ± 0.4245` · Local-only `2.4951 ± 0.5653` · DP-FedAvg `3.0157 ± 1.6161`
- **Webster Adaptive Signal Timing**: Fixed-time avg delay `38.39 ± 0.11 s` → Adaptive `33.40 ± 0.17 s` (**`12.99% ± 0.61%` delay reduction**)
- **Streetlight Dimming**: `407.0 kWh/night` baseline → `305.25 ± 11.15 kWh/night` (**`25.0% ± 2.74%` energy saved**)
- **Water-Tank Peak-Tariff Pump Scheduler**: `171.88 ± 1.69 kWh` peak baseline → **`0.0 kWh`** during peak hours (**`100.0%` peak energy shifted**, `6.06% ± 2.23%` tariff cost reduction)

---

## 3. Empirical Privacy Attack Evaluation (`src/data/attackResults.json`)

Measured against the Energy MLP (`seed=42`, $C=1.0$, $\sigma=0.5$, `mask_scale=1.0`):

| Defense Level | Gradient Inversion Corr ($\downarrow$ better) | Reconstruction L2 Error ($\uparrow$ better) | Reconstruction MSE | MIA ROC-AUC (~0.50 random) | MIA Advantage |
|---|---:|---:|---:|---:|---:|
| `no_protection` | **`0.9914`** (leaks curve) | `0.3723` | `0.005774` | `0.4829` | `0.1250` |
| `clipping_only` | `0.4192` | `1.5439` | `0.099315` | `0.4780` | `0.0625` |
| `clipping_plus_dp` | `-0.2973` | **`3.0590`** | `0.389884` | `0.4673` | `0.0625` |
| `clipping_plus_dp_plus_secagg` | `0.1658` | **`2.6833`** | `0.300005` | **`0.5000`** | **`0.0000`** |

Honest interpretation: An unprotected single-client gradient exposes the consumer's 24h diurnal curve at `0.9914` correlation; DP clipping + Gaussian noise destroys gradient correlation (`-0.2973` / `0.1658` and ~7–8x higher L2 reconstruction error), while per-sample loss-threshold MIA against a regularized (`LayerNorm` + `Dropout`) tabular MLP on synthetic curves stays near random chance (`0.50` under SecAgg).

---

## 4. 50-Node Scalability Benchmark (`docs/scalability_report.json`)

Measured via `python scripts/scale_load_test.py` (`50` concurrent simulated enclaves, `200` EdgeOutput ingests, and full 50-client `X25519` + `Ed25519` FL aggregation round):

| Metric | Measured Result |
|---|---:|
| Concurrent Simulated Edge Nodes | **50** |
| EdgeOutput Ingest Throughput | **127.75 events/sec** |
| Edge ONNX INT8 Inference Latency (p50 / p95) | **0.1333 ms / 0.2630 ms** |
| Control Plane `/ingest/edge-output` Latency (p50 / p95) | **6.61 ms / 12.76 ms** |
| Control Plane `/kpis` Read Latency (p50) | **4.91 ms** |
| 50-Client `X25519` SecAgg + `Ed25519` Sign/Verify FL Round | **194.20 ms total** (`4.12 ms` server verify+agg) |
| 50-Client Pairwise Mask Cancellation Error ($\max \|\Delta_{\text{agg}} - \Delta\|$) | **`3e-08`** |
