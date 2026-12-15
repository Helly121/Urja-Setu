"""
Unit tests for Ed25519 signing, anti-replay, hash-chained audit log,
Mosquitto topic ACLs, JWT device tokens, and privacy budget pause.
"""

import base64
import importlib.util
import json
from pathlib import Path
import numpy as np

from scripts.generate_certs import generate_all_security_artifacts
from security.acl import AclEnforcer
from security.audit import AuditLogger, verify_audit_log
from security.signing import (
    UpdateVerifier,
    generate_ed25519_keypair,
    load_private_key,
    load_public_key,
    sign_weights_update,
)
from security.tokens import issue_device_token, verify_device_token
from sensors.config import load_platform_config


def test_ed25519_signature_forged_and_replay_rejected(tmp_path: Path) -> None:
    priv_p, pub_p = generate_ed25519_keypair("NR", tmp_path)
    priv = load_private_key(priv_p)
    pub = load_public_key(pub_p)
    verifier = UpdateVerifier({"NR": pub})

    tensors = [np.ones((4, 4), dtype=np.float32)]
    env = sign_weights_update(node_id="NR", fl_round=1, arrays=tensors, private_key=priv)

    # Valid signature succeeds
    ok = verifier.verify(env, tensors, expected_round=1)
    assert ok.valid is True

    # Replay with exact same nonce & envelope must be rejected
    replay = verifier.verify(env, tensors, expected_round=1)
    assert replay.valid is False
    assert "Replay" in replay.reason

    # Forged signature must be rejected
    bad_sig_bytes = bytearray(base64.b64decode(env.signature_b64))
    bad_sig_bytes[0] ^= 0xFF
    forged = env.model_copy(
        update={
            "nonce": "fresh-nonce-1",
            "signature_b64": base64.b64encode(bytes(bad_sig_bytes)).decode("ascii"),
        }
    )
    forged_res = verifier.verify(forged, tensors, expected_round=1)
    assert forged_res.valid is False

    # Tampered weights with valid previous signature must fail checksum check
    tampered_tensors = [np.zeros((4, 4), dtype=np.float32)]
    env2 = sign_weights_update(node_id="NR", fl_round=2, arrays=tensors, private_key=priv)
    tamper_res = verifier.verify(env2, tampered_tensors, expected_round=2)
    assert tamper_res.valid is False
    assert "checksum" in tamper_res.reason


def test_tampered_audit_log_detected(tmp_path: Path) -> None:
    log_path = tmp_path / "audit.jsonl"
    logger = AuditLogger(log_path)
    logger.append(actor="NR", action="round_aggregated", fl_round=1, checksum="abc123")
    logger.append(actor="WR", action="round_aggregated", fl_round=2, checksum="def456")
    logger.append(actor="fl-server", action="model_exported", fl_round=2, checksum="ghi789")

    assert verify_audit_log(log_path).valid is True

    # Tamper with entry #1's checksum without updating chain
    lines = log_path.read_text(encoding="utf-8").splitlines()
    row1 = json.loads(lines[1])
    row1["checksum"] = "tampered999"
    lines[1] = json.dumps(row1)
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    res = verify_audit_log(log_path)
    assert res.valid is False
    assert res.broken_at_index == 1


def test_acl_blocks_cross_node_publishing_and_jwt_and_certs(tmp_path: Path) -> None:
    cfg = load_platform_config()
    generate_all_security_artifacts(cfg)
    acl = AclEnforcer.from_file(cfg.phase5.acl.mosquitto_acl_path)

    # Allowed: NR publishes to its own energy telemetry & edge-output
    assert acl.can_publish("NR", "urjasetu/energy/NR/MTR-NR-001/telemetry") is True
    assert acl.can_publish("NR", "urjasetu/energy/NR/edge-output") is True

    # Blocked: NR cannot publish to WR, industrial, or civic topics
    assert acl.can_publish("NR", "urjasetu/energy/WR/MTR-WR-001/telemetry") is False
    assert acl.can_publish("NR", "urjasetu/industrial/IND-AMR-TEX01/MTR-TEX-01/telemetry") is False
    assert acl.can_publish("IND-AMR-TEX01", "urjasetu/civic/CIV-AMR-CITY01/JNC-RAJKAMAL/telemetry") is False

    # JWT token verification
    secret = Path(cfg.phase5.signing.jwt_secret_file).read_text(encoding="utf-8")
    tok = Path(cfg.phase5.signing.tokens_dir, "NR.jwt").read_text(encoding="utf-8")
    claims = verify_device_token(tok, secret=secret)
    assert claims["sub"] == "NR"
    assert claims["vertical"] == "energy"


def test_privacy_budget_ledger_pauses_at_threshold() -> None:
    import sys

    spec = importlib.util.spec_from_file_location("urjasetu_fl_server", Path("platform/fl_server.py"))
    assert spec is not None and spec.loader is not None
    fl_srv = importlib.util.module_from_spec(spec)
    sys.modules["urjasetu_fl_server"] = fl_srv
    spec.loader.exec_module(fl_srv)

    ledger = fl_srv.PrivacyBudgetLedger(
        vertical="energy",
        sigma=0.5,
        clip_norm_C=1.0,
        delta=1e-5,
        budget_threshold=8.0,
        pause_on_exceeded=True,
    )
    eps1 = ledger.record_round(1, 3)
    assert eps1 < 8.0
    assert ledger.paused is False

    eps2 = ledger.record_round(2, 3)
    assert eps2 >= 8.0
    assert ledger.budget_alert_triggered is True
    assert ledger.paused is True


def test_flower_tls_secagg_signed_e2e_and_audit_log_valid(tmp_path: Path) -> None:
    import socket
    import sys
    import threading
    import time
    from edge.fl_client import run_flower_client

    spec = importlib.util.spec_from_file_location("urjasetu_fl_server", Path("platform/fl_server.py"))
    assert spec is not None and spec.loader is not None
    fl_srv = importlib.util.module_from_spec(spec)
    sys.modules["urjasetu_fl_server"] = fl_srv
    spec.loader.exec_module(fl_srv)

    cfg = load_platform_config()
    generate_all_security_artifacts(cfg)
    cfg.phase4.round_db_path = str(tmp_path / "fl_rounds.db")
    cfg.phase4.round_json_dir = str(tmp_path)
    cfg.phase4.live_models_dir = str(tmp_path / "live_models")
    cfg.phase5.audit_log.path = str(tmp_path / "audit_log.jsonl")

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    addr = f"127.0.0.1:{port}"

    client_errors: list[Exception] = []

    def _run_c(node_id: str) -> None:
        time.sleep(0.7)
        try:
            run_flower_client(
                node_id,
                vertical="energy",
                server_address=addr,
                config=cfg,
                use_tls=True,
                max_retries=20,
            )
        except Exception as exc:
            client_errors.append(exc)

    threads = [
        threading.Thread(target=_run_c, args=("NR",), daemon=True),
        threading.Thread(target=_run_c, args=("WR",), daemon=True),
        threading.Thread(target=_run_c, args=("SR",), daemon=True),
    ]
    for t in threads:
        t.start()

    strat = fl_srv.run_flower_server(
        "energy",
        rounds=2,
        server_address=addr,
        config=cfg,
        dp_sigma=0.5,
        l2_clip_norm=0.5,
        local_epochs=1,
        min_fit_clients=3,
        min_available_clients=3,
        secure_aggregation=True,
        require_signatures=True,
        use_tls=True,
        enable_mqtt=False,
    )
    for t in threads:
        t.join(timeout=30.0)

    assert not client_errors, f"TLS+SecAgg+Signed client errors: {client_errors}"
    assert len(strat.round_history) == 2
    assert len(strat.rejected_updates) == 0
    audit_res = verify_audit_log(cfg.phase5.audit_log.path)
    assert audit_res.valid is True
    assert audit_res.entries_checked >= 2


def test_attack_results_artifact_exists_and_shows_protection_drop() -> None:
    p = Path("src/data/attackResults.json")
    assert p.exists(), "Run python scripts/attack_demo.py to generate src/data/attackResults.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    regimes = data["regimes"]
    for key in ("no_protection", "clipping_only", "clipping_plus_dp", "clipping_plus_dp_plus_secagg"):
        assert key in regimes
        assert "gradient_inversion" in regimes[key]
        assert "membership_inference" in regimes[key]
    unprot = regimes["no_protection"]["gradient_inversion"]
    prot = regimes["clipping_plus_dp_plus_secagg"]["gradient_inversion"]
    assert unprot["diurnal_shape_correlation"] > prot["diurnal_shape_correlation"] + 0.3
    assert prot["l2_reconstruction_error"] > unprot["l2_reconstruction_error"] * 2.0
