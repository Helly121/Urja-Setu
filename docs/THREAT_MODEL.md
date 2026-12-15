# UrjaSetu Threat Model (PS-06: Privacy-Preserving Edge AI)

**Version:** 1.0 (Phase 5)  
**Scope:** Simulated IoT ingestion (`sensors/`), constrained edge runtime (`edge/`), Flower gRPC federated learning (`platform/`), and cryptographic controls (`security/`).

---

## 1. Protected Assets

| Asset | Location / Flow | Sensitivity |
|---|---|---|
| Raw IoT telemetry (24h meter loads, industrial vibration/current, traffic counts) | Sensor → local Edge Node (`urjasetu/{vertical}/{node_id}/+/telemetry`) | **High** — reveals household occupancy, industrial production schedules, and civic patterns |
| Local SQLite window buffers & training samples | `edge/buffers/{node_id}.db` | **High** — contains extracted sliding-window features on node |
| Individual client model weight deltas ($\Delta w_k$) | Edge Node → Flower Server (`gRPC`) | **Medium-High** — susceptible to gradient inversion & membership inference if unprotected |
| Global ONNX models & SHA-256 manifests | Server → Edge Nodes (`urjasetu/fl/{vertical}/model-available`) | **High** — integrity critical; malicious model swap could blind anomaly detection |
| Cryptographic keys, mTLS certs, JWT tokens | `deploy/certs/` | **Critical** — device identity and transport trust |
| Append-only FL audit log | `platform/data/audit_log.jsonl` | **High** — forensic accountability and DP budget governance |
| Privacy budget ($\epsilon$) ledger | `PrivacyBudgetLedger` & `fl_rounds.db` | **High** — bounds cumulative privacy leakage |

---

## 2. Adversary Profiles

1. **Honest-but-Curious Aggregation Server**
   - Follows the FedAvg/FedProx protocol but attempts to reconstruct raw consumer load curves from a single client's weight update (gradient inversion) or determine whether a record was in a client's training set (membership inference).
2. **Malicious / Compromised Edge Client**
   - Attempts to impersonate another regional enclave or factory, replay stale round updates, tamper with serialized weight tensors, or publish telemetry to another node's MQTT topic.
3. **Passive Network Eavesdropper / Active MITM**
   - Sniffs MQTT or Flower gRPC traffic between edge nodes and the control plane, or attempts to inject unverified ONNX models over the model-push channel.
4. **Log / Governance Tamperer**
   - Attempts to retroactively alter round history or suppress privacy-budget exhaustion events in `audit_log.jsonl`.

---

## 3. Implemented Mitigations

| Threat | Mitigation Implemented | Module / File |
|---|---|---|
| Raw data exfiltration | Edge nodes perform sliding-window feature extraction and ONNX INT8 inference locally; outbound `edge-output` enforces `assert_no_raw_fields` | [edge/node.py](edge/node.py), [edge/schemas.py](edge/schemas.py) |
| Gradient inversion & MIA on updates | L2 delta clipping ($C=1.0$) + server-side Gaussian DP noise ($\sigma=0.5$) + X25519 pairwise-mask Secure Aggregation (`PairwiseSecAggClient`) | [security/secagg.py](security/secagg.py), [platform/fl_server.py](platform/fl_server.py) |
| Transport eavesdropping / spoofing | Dev CA + TLS certs for Mosquitto (`8883`) and Flower gRPC, per-node mTLS client certs, and HS256 JWT device tokens | [scripts/generate_certs.py](scripts/generate_certs.py), [security/tokens.py](security/tokens.py) |
| Cross-node MQTT spoofing | Per-node Mosquitto topic ACLs (`deploy/mosquitto/acl`) restricting publish rights to `urjasetu/{vertical}/{node_id}/#` | [security/acl.py](security/acl.py) |
| Forged or replayed FL updates | Every client update is signed with Ed25519 over `(node_id, round, nonce, ts, weights_sha256)`; server verifies & rejects unknown keys, tampered tensors, and duplicate nonces | [security/signing.py](security/signing.py) |
| Poisoned / corrupted ONNX model push | Edge nodes verify SHA-256 checksum of quantized INT8 ONNX artifacts before atomic engine hot-swap | [edge/node.py](edge/node.py) |
| Audit log tampering | Append-only SHA-256 hash-chained JSONL log with `python -m security.audit verify` integrity check | [security/audit.py](security/audit.py) |
| Silent privacy-budget overrun | Per-vertical `PrivacyBudgetLedger` tracks cumulative $\epsilon$ monotonically and triggers alert + auto-pause at configured threshold | [platform/fl_server.py](platform/fl_server.py), [platform/orchestrator.py](platform/orchestrator.py) |

---

## 4. Residual Risks & Out-of-Scope Assumptions

- **Colluding Majority under SecAgg**: Pairwise masking hides an individual client's update from the server as long as clients do not collude; if $K-1$ clients collude with the server, the remaining client's update can be isolated.
- **Targeted Model / Backdoor Poisoning**: L2 norm clipping bounds update magnitude ($C=1.0$) and Ed25519 guarantees provenance, but robust Byzantine aggregators (e.g., Krum / coordinate-wise trimmed mean) are not yet enabled for subtle direction-aligned poisoning.
- **Physical Endpoint Compromise**: Private keys (`deploy/certs/`) are stored on the local filesystem rather than hardware TPM/HSM enclaves in this simulated prototype.
- **Simulation Disclaimer**: All IoT sensor feeds, regional power profiles, MIDC machine degradations, and Amravati civic streams are synthetic simulations for research demonstration and do not represent live utility SCADA telemetry.
