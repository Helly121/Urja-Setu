"""
Ed25519 Model Update Signing & Anti-Replay Verification (Phase 5).
Each client signs (node_id | fl_round | nonce | ts | weights_sha256) with Ed25519.
The server verifies the signature, payload checksum, and rejects replayed nonces.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import secrets
import threading
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
import numpy as np
from pydantic import BaseModel


def compute_weights_sha256(arrays: list[np.ndarray]) -> str:
    """Compute deterministic SHA-256 over serialized NumPy weight tensors."""
    hasher = hashlib.sha256()
    for arr in arrays:
        a = np.ascontiguousarray(arr, dtype=np.float32)
        hasher.update(str(a.shape).encode("utf-8"))
        hasher.update(a.tobytes())
    return hasher.hexdigest()


class SignedUpdateEnvelope(BaseModel):
    """Cryptographic provenance attached to each client FL update."""

    node_id: str
    fl_round: int
    nonce: str
    ts: str
    weights_sha256: str
    signature_b64: str


def _canonical_message(
    node_id: str,
    fl_round: int,
    nonce: str,
    ts: str,
    weights_sha256: str,
) -> bytes:
    return f"{node_id}|{fl_round}|{nonce}|{ts}|{weights_sha256}".encode("utf-8")


def generate_ed25519_keypair(
    node_id: str,
    keys_dir: str | Path,
) -> tuple[Path, Path]:
    """Generate and persist an Ed25519 private/public PEM pair for `node_id`."""
    out_dir = Path(keys_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    priv = ed25519.Ed25519PrivateKey.generate()
    pub = priv.public_key()

    priv_path = out_dir / f"{node_id}_priv.pem"
    pub_path = out_dir / f"{node_id}_pub.pem"

    priv_path.write_bytes(
        priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    pub_path.write_bytes(
        pub.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    return priv_path, pub_path


def load_private_key(path: str | Path) -> ed25519.Ed25519PrivateKey:
    key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
    if not isinstance(key, ed25519.Ed25519PrivateKey):
        raise TypeError(f"Expected Ed25519PrivateKey at {path}")
    return key


def load_public_key(path: str | Path) -> ed25519.Ed25519PublicKey:
    key = serialization.load_pem_public_key(Path(path).read_bytes())
    if not isinstance(key, ed25519.Ed25519PublicKey):
        raise TypeError(f"Expected Ed25519PublicKey at {path}")
    return key


def sign_weights_update(
    *,
    node_id: str,
    fl_round: int,
    arrays: list[np.ndarray],
    private_key: ed25519.Ed25519PrivateKey,
    nonce: str | None = None,
    ts: str | None = None,
) -> SignedUpdateEnvelope:
    """Create a signed Ed25519 envelope binding node_id, round, nonce, and weight checksum."""
    use_nonce = nonce or secrets.token_hex(16)
    use_ts = ts or datetime.now(timezone.utc).isoformat()
    w_hash = compute_weights_sha256(arrays)
    msg = _canonical_message(node_id, fl_round, use_nonce, use_ts, w_hash)
    sig = private_key.sign(msg)
    return SignedUpdateEnvelope(
        node_id=node_id,
        fl_round=fl_round,
        nonce=use_nonce,
        ts=use_ts,
        weights_sha256=w_hash,
        signature_b64=base64.b64encode(sig).decode("ascii"),
    )


@dataclass(frozen=True)
class VerificationResult:
    valid: bool
    reason: str


class UpdateVerifier:
    """Verifies Ed25519 signatures, tensor integrity, and prevents replay attacks."""

    def __init__(self, public_keys: dict[str, ed25519.Ed25519PublicKey] | None = None) -> None:
        self._pub_keys: dict[str, ed25519.Ed25519PublicKey] = dict(public_keys or {})
        self._lock = threading.Lock()
        self._seen_nonces: set[tuple[str, int, str]] = set()

    @classmethod
    def from_keys_dir(cls, keys_dir: str | Path) -> "UpdateVerifier":
        d = Path(keys_dir)
        pubs: dict[str, ed25519.Ed25519PublicKey] = {}
        if d.exists():
            for pub_file in sorted(d.glob("*_pub.pem")):
                node_id = pub_file.name.removesuffix("_pub.pem")
                pubs[node_id] = load_public_key(pub_file)
        return cls(pubs)

    def register_key(self, node_id: str, public_key: ed25519.Ed25519PublicKey) -> None:
        with self._lock:
            self._pub_keys[node_id] = public_key

    def verify(
        self,
        envelope: SignedUpdateEnvelope,
        arrays: list[np.ndarray],
        *,
        expected_round: int | None = None,
    ) -> VerificationResult:
        if expected_round is not None and envelope.fl_round != expected_round:
            return VerificationResult(
                valid=False,
                reason=f"Round mismatch: expected {expected_round}, got {envelope.fl_round}",
            )

        with self._lock:
            pub = self._pub_keys.get(envelope.node_id)
            if pub is None:
                return VerificationResult(valid=False, reason=f"Unknown signer '{envelope.node_id}'")
            nonce_key = (envelope.node_id, envelope.fl_round, envelope.nonce)
            if nonce_key in self._seen_nonces:
                return VerificationResult(valid=False, reason="Replay detected: duplicate (node_id, round, nonce)")

        actual_hash = compute_weights_sha256(arrays)
        if actual_hash != envelope.weights_sha256:
            return VerificationResult(valid=False, reason="Weights SHA-256 checksum mismatch")

        msg = _canonical_message(
            envelope.node_id,
            envelope.fl_round,
            envelope.nonce,
            envelope.ts,
            envelope.weights_sha256,
        )
        try:
            sig = base64.b64decode(envelope.signature_b64.encode("ascii"))
            pub.verify(sig, msg)
        except (InvalidSignature, Exception):
            return VerificationResult(valid=False, reason="Invalid Ed25519 signature")

        with self._lock:
            self._seen_nonces.add((envelope.node_id, envelope.fl_round, envelope.nonce))
        return VerificationResult(valid=True, reason="ok")
