# Offline model operations

The local scorer uses robust per-state median and median absolute deviation profiles. Feature names and minimum scales live in prototype/model.py under schema 1. Industrial features include vibration RMS and peak, RPM, absolute RPM change, temperature and its slope. Energy uses volts, mA, mW and power slope. Session Wh uses trapezoidal integration across consecutive healthy intervals of at most 2 s. Derivatives restart across gaps and load transitions. Board windows provide no uniformly timestamped waveform for spectral inference.

Each contribution is absolute deviation divided by the larger of 1.4826 × MAD and its floor. A maximum of 4 or above warns. The chart shows ten times the maximum, rounded and capped at 100. The top feature explains the result. Drift is the proportion of alerts over up to 60 valid scores, a proxy that can also reflect genuine faults. Firmware safety rules act independently. Uncalibrated physical zones have no score. Stored RUL and federated results elsewhere in the UI concern simulations only.

## Reproduce and review

```bash
python -m pip install -r requirements.txt
python -m prototype.model train industrial
python -m prototype.model train energy
python -m prototype.demo
```

Each virtual training job regenerates seeded normal data (27, 150 records per mask), records the input SHA-256 and evaluates normal alert rate using seed 177. Seed 77 supplies independent synthetic ONNX parity inputs. The rate covers only synthetic normals. No field precision, recall or lifetime claims. Export produces a standard FP32 ONNX deviation graph with runtime profile inputs. Runtime scoring uses NumPy. No quantization was approved. Benchmark timings cover the session call only. The exported graph is generic and contains no observations. Local profile JSON is private. See [Calibration](CALIBRATION.md) for physical data.

The ignored .prototype/source/zone directory stores profile and graph, JSONL run history, checksums and approval log. Use the full hash printed by train and specify --source physical for local hardware versions. Example shell commands assume VERSION and PREVIOUS are set to reviewed hashes.

```bash
python -m prototype.model approve energy --version "$VERSION"
python -m prototype.model rollback energy --version "$PREVIOUS"
```

Only a verified, matching profile can be selected. Restart to activate. Protect filesystem permissions and back up approved profiles locally. A checksum detects changes but does not authenticate an administrator. Review failed samples, stale status, drift, timing and version before each demo. For optional DVC use a separate synthetic-only directory with no remotes. Generate with `python -c "import json; from prototype.model import synthetic; print(json.dumps(list(synthetic('energy'))))" > synthetic-energy.json` then `dvc add synthetic-energy.json`. Never add .prototype, hardware data or physical models to DVC or Git.

## Interactive virtual experiments

Open Models & FL as a virtual operator. Choose one zone. Each run creates three isolated clients of that same domain, with 192 labelled training frames per client (seeds 100–102), independent validation batches and a held-out 192-frame test batch (seed 999). Four rounds of in-process FedAvg use two local epochs per round. All clients share the same public synthetic feature scaling. The CLI rehearsal runs a single round. No physical data, live profile weights or mixed-domain aggregation enter these experiments. This uses the repository's in-process server and does not demonstrate networked Flower privacy guarantees.

Reports benchmarks the synthetic reference profile on the same held-out generator, measuring scoring time and confusion counts. Windows alternate 12 normal frames and 12 injected fault frames. The motor is enabled and the energy fixtures have both loads on. Synthetic faults are vibration and unstable speed for industrial, peak and unexpected consumption for energy. These intentionally distinct patterns do not estimate hardware accuracy. The latest 16 runs are saved locally in .prototype/virtual-experiments.json. The service serializes experiments and never promotes them. Live model deployment and rollback remain separate operator actions.

## Optional services

In a separate Python 3.11 venv run the following from the project root. SQLAlchemy 2.0 is intentional for MLflow 2.22.2. Keep MLflow bound to loopback.

```bash
python -m pip install -r requirements-tracking.txt
python -m prototype.model train industrial --mlflow
mlflow ui --backend-store-uri sqlite:///.prototype/mlflow.db --host 127.0.0.1
```

Only synthetic runs may use this flag. Local MLflow logs parameters, timings, synthetic profile and ONNX model under synthetic-industrial or synthetic-energy. The registry does not deploy to boards. Keep deployment approval separate.

Prometheus can scrape the loopback service using [this example](../deploy/prototype-prometheus.yml). Use a protected viewer key file at the configured path. For a remote central scrape use HTTPS and a trusted certificate. Grafana can use a Prometheus data source with time series queries `prototype_p95`, `prototype_drift`, `prototype_network_errors`, `prototype_error_rate` and `time() - prototype_ts / 1000`. Group by zone, source and version where available. p50/p99 and compute-only scores per second are local. Network errors count failed sync attempts. Frame errors count failed worker cycles. Storage is append-only on disk, bounded in memory. Monitor free space and define a local retention and purge policy before sustained deployment.
