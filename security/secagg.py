"""
Simplified Bonawitz-style Pairwise-Mask Secure Aggregation using X25519 ECDH.

Protocol per round r:
  1. Each client i holds an X25519 private key and shares its public key.
  2. For each active peer j != i, client i derives shared_ij via X25519 + HKDF-SHA256,
     producing a deterministic PRG seed for round r and pair (min(i,j), max(i,j)).
  3. Client i generates mask M_{i,j} ~ N(0, mask_scale^2) per tensor:
       if i < j: adds +M_{i,j}
       if i > j: subtracts -M_{i,j}
     Every pair (i, j) cancels to float tolerance in the server sum!
  4. Dropout handling:
       - "mask_recovery": surviving clients share ONLY the pairwise shared seeds for
         dropped peer(s) d so the server cancels orphaned masks without ever seeing
         surviving clients' individual updates.
       - "abort_and_retry": if fewer than min_clients survive or recovery is disabled,
         the round aborts cleanly and retries next round.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from typing import Iterable
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import x25519
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
import numpy as np


def _derive_pair_seed(
    shared_secret: bytes,
    round_id: int,
    node_a: str,
    node_b: str,
) -> int:
    lo, hi = (node_a, node_b) if node_a < node_b else (node_b, node_a)
    info = f"urjasetu-secagg-r{round_id}-{lo}-{hi}".encode("utf-8")
    derived = HKDF(
        algorithm=hashes.SHA256(),
        length=8,
        salt=None,
        info=info,
    ).derive(shared_secret)
    return int.from_bytes(derived, byteorder="big", signed=False)


def _tensor_mask(seed: int, tensor_idx: int, shape: tuple[int, ...], scale: float) -> np.ndarray:
    sub_seed = int.from_bytes(
        hashlib.sha256(f"{seed}:{tensor_idx}".encode("utf-8")).digest()[:8],
        byteorder="big",
    )
    rng = np.random.default_rng(sub_seed)
    return rng.normal(0.0, scale, size=shape).astype(np.float64)


class PairwiseSecAggClient:
    """Client-side X25519 pairwise masking engine."""

    def __init__(self, node_id: str, *, mask_scale: float = 1.0) -> None:
        self.node_id = node_id
        self.mask_scale = mask_scale
        self._priv = x25519.X25519PrivateKey.generate()
        self.public_bytes = self._priv.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )

    def derive_shared_seed(self, peer_id: str, peer_public_bytes: bytes, round_id: int) -> int:
        peer_pub = x25519.X25519PublicKey.from_public_bytes(peer_public_bytes)
        shared = self._priv.exchange(peer_pub)
        return _derive_pair_seed(shared, round_id, self.node_id, peer_id)

    def mask_update(
        self,
        weighted_deltas: dict[str, np.ndarray],
        keys: list[str],
        peer_public_keys: dict[str, bytes],
        round_id: int,
    ) -> dict[str, np.ndarray]:
        """Add pairwise +/- PRG masks across all peers in `peer_public_keys`."""
        masked = {k: np.asarray(weighted_deltas[k], dtype=np.float64).copy() for k in keys}
        for peer_id, peer_pub_bytes in peer_public_keys.items():
            if peer_id == self.node_id:
                continue
            seed = self.derive_shared_seed(peer_id, peer_pub_bytes, round_id)
            sign = 1.0 if self.node_id < peer_id else -1.0
            for t_idx, k in enumerate(keys):
                masked[k] += sign * _tensor_mask(seed, t_idx, masked[k].shape, self.mask_scale)
        return masked

    def unmask_dropped_peer_seeds(
        self,
        dropped_peers: Iterable[str],
        peer_public_keys: dict[str, bytes],
        round_id: int,
    ) -> dict[str, int]:
        """Reveal ONLY pairwise seeds involving dropped peers so the server can cancel orphaned masks."""
        revealed: dict[str, int] = {}
        for d_id in dropped_peers:
            if d_id != self.node_id and d_id in peer_public_keys:
                revealed[d_id] = self.derive_shared_seed(d_id, peer_public_keys[d_id], round_id)
        return revealed


@dataclass
class SecAggRoundResult:
    aborted: bool
    reason: str
    aggregated_sum: dict[str, np.ndarray] | None
    surviving_clients: list[str]
    dropped_clients: list[str]


class SecAggServerSession:
    """Server-side pairwise-masked aggregator with dropout recovery or abort-and-retry."""

    def __init__(
        self,
        *,
        round_id: int,
        expected_peers: list[str],
        keys: list[str],
        min_survivors: int = 2,
        mask_scale: float = 1.0,
        dropout_policy: str = "mask_recovery",
    ) -> None:
        self.round_id = round_id
        self.expected_peers = list(expected_peers)
        self.keys = keys
        self.min_survivors = min_survivors
        self.mask_scale = mask_scale
        self.dropout_policy = dropout_policy

    def aggregate(
        self,
        masked_updates: dict[str, dict[str, np.ndarray]],
        recovery_seeds: dict[str, dict[str, int]] | None = None,
    ) -> SecAggRoundResult:
        """
        Sum masked client updates.
        If any expected peer dropped out:
          - In 'mask_recovery' mode, subtract surviving clients' orphaned masks for dropped peers.
          - In 'abort_and_retry' mode (or if survivors < min_survivors), abort cleanly.
        """
        survivors = [p for p in self.expected_peers if p in masked_updates]
        dropped = [p for p in self.expected_peers if p not in masked_updates]

        if len(survivors) < self.min_survivors:
            return SecAggRoundResult(
                aborted=True,
                reason=f"Insufficient survivors ({len(survivors)} < {self.min_survivors}); aborting round for retry.",
                aggregated_sum=None,
                surviving_clients=survivors,
                dropped_clients=dropped,
            )

        if dropped and self.dropout_policy == "abort_and_retry":
            return SecAggRoundResult(
                aborted=True,
                reason=f"Dropout detected ({dropped}) under abort_and_retry policy.",
                aggregated_sum=None,
                surviving_clients=survivors,
                dropped_clients=dropped,
            )

        first = masked_updates[survivors[0]]
        total = {k: np.zeros_like(first[k], dtype=np.float64) for k in self.keys}
        for cid in survivors:
            for k in self.keys:
                total[k] += np.asarray(masked_updates[cid][k], dtype=np.float64)

        # Cancel orphaned masks contributed by surviving clients toward dropped peers
        if dropped:
            seeds_by_survivor = recovery_seeds or {}
            for surv_id in survivors:
                surv_seeds = seeds_by_survivor.get(surv_id, {})
                for drop_id in dropped:
                    if drop_id not in surv_seeds:
                        return SecAggRoundResult(
                            aborted=True,
                            reason=f"Missing recovery seed from {surv_id} for dropped {drop_id}; aborting.",
                            aggregated_sum=None,
                            surviving_clients=survivors,
                            dropped_clients=dropped,
                        )
                    seed = surv_seeds[drop_id]
                    sign = 1.0 if surv_id < drop_id else -1.0
                    for t_idx, k in enumerate(self.keys):
                        total[k] -= sign * _tensor_mask(seed, t_idx, total[k].shape, self.mask_scale)

        return SecAggRoundResult(
            aborted=False,
            reason="ok",
            aggregated_sum={k: total[k].astype(np.float32) for k in self.keys},
            surviving_clients=survivors,
            dropped_clients=dropped,
        )
