"""Unit tests for X25519 pairwise-mask Secure Aggregation (security/secagg.py)."""

import numpy as np

from security.secagg import PairwiseSecAggClient, SecAggServerSession


def test_secagg_masks_cancel_to_float_tolerance() -> None:
    keys = ["w1", "b1"]
    rng = np.random.default_rng(42)
    clients = {
        nid: PairwiseSecAggClient(nid, mask_scale=2.5)
        for nid in ("NR", "WR", "SR")
    }
    pub_keys = {nid: c.public_bytes for nid, c in clients.items()}

    raw_updates = {
        nid: {
            "w1": rng.normal(0.0, 0.2, (30, 64)).astype(np.float32),
            "b1": rng.normal(0.0, 0.1, (64,)).astype(np.float32),
        }
        for nid in clients
    }
    expected_sum = {
        k: sum(raw_updates[nid][k] for nid in clients)
        for k in keys
    }

    masked_updates = {
        nid: clients[nid].mask_update(raw_updates[nid], keys, pub_keys, round_id=3)
        for nid in clients
    }

    # Individual masked updates must look dramatically different from raw updates (hiding from honest-but-curious server)
    assert np.linalg.norm(masked_updates["NR"]["w1"] - raw_updates["NR"]["w1"]) > 5.0

    session = SecAggServerSession(
        round_id=3,
        expected_peers=["NR", "WR", "SR"],
        keys=keys,
        min_survivors=2,
        mask_scale=2.5,
    )
    res = session.aggregate(masked_updates)
    assert res.aborted is False
    assert res.aggregated_sum is not None
    for k in keys:
        assert np.allclose(res.aggregated_sum[k], expected_sum[k], atol=1e-4)


def test_secagg_single_dropout_mask_recovery_and_abort_policy() -> None:
    keys = ["w1"]
    rng = np.random.default_rng(7)
    clients = {nid: PairwiseSecAggClient(nid, mask_scale=1.5) for nid in ("NR", "WR", "SR")}
    pub_keys = {nid: c.public_bytes for nid, c in clients.items()}
    raw_updates = {
        nid: {"w1": rng.normal(0.0, 0.2, (8, 8)).astype(np.float32)}
        for nid in ("NR", "WR")
    }

    # SR drops out after pubkey exchange; NR and WR masked with all 3 peers
    masked = {
        nid: clients[nid].mask_update(raw_updates[nid], keys, pub_keys, round_id=4)
        for nid in ("NR", "WR")
    }
    recovery_seeds = {
        nid: clients[nid].unmask_dropped_peer_seeds(["SR"], pub_keys, round_id=4)
        for nid in ("NR", "WR")
    }

    # 1. mask_recovery cancels orphaned SR masks cleanly
    rec_session = SecAggServerSession(
        round_id=4,
        expected_peers=["NR", "WR", "SR"],
        keys=keys,
        min_survivors=2,
        mask_scale=1.5,
        dropout_policy="mask_recovery",
    )
    rec_res = rec_session.aggregate(masked, recovery_seeds=recovery_seeds)
    assert rec_res.aborted is False
    assert rec_res.aggregated_sum is not None
    expected_two = raw_updates["NR"]["w1"] + raw_updates["WR"]["w1"]
    assert np.allclose(rec_res.aggregated_sum["w1"], expected_two, atol=1e-4)

    # 2. abort_and_retry aborts cleanly on dropout
    abort_session = SecAggServerSession(
        round_id=4,
        expected_peers=["NR", "WR", "SR"],
        keys=keys,
        min_survivors=2,
        mask_scale=1.5,
        dropout_policy="abort_and_retry",
    )
    abort_res = abort_session.aggregate(masked)
    assert abort_res.aborted is True
    assert abort_res.aggregated_sum is None
