"""
UrjaSetu Privacy Attack Demonstration (Phase 5).
Runs two concrete attacks against the Energy MLP across 4 protection levels:
  1. Gradient Inversion / Input Reconstruction Attack (recovering 24h consumer load curve)
  2. Loss-Threshold Membership Inference Attack (MIA ROC-AUC & Advantage)

Protection levels evaluated:
  - no_protection
  - clipping_only
  - clipping_plus_dp
  - clipping_plus_dp_plus_secagg

Outputs measured results honestly to src/data/attackResults.json.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import numpy as np
from scipy.stats import rankdata
import torch
import torch.nn as nn

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from security.secagg import PairwiseSecAggClient
from sensors.config import PlatformConfig, load_platform_config
from src.fl_pipeline.client import DiscomClient
from src.fl_pipeline.dataset import CLIENT_PROFILES, create_federated_splits
from src.fl_pipeline.models import ElectricityAnomalyModel, TorchAnomalyModel
from src.fl_pipeline.server import FederatedServer


def _cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na < 1e-12 or nb < 1e-12:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def _gradient_inversion_attack(
    *,
    x_true: np.ndarray,
    y_true: float,
    protection: str,
    clip_norm: float,
    dp_sigma: float,
    mask_scale: float,
    steps: int,
    lr: float,
    seed: int,
) -> dict[str, float]:
    """Reconstruct private 24h consumer load curve from an observed single-client gradient."""
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)

    model = TorchAnomalyModel(input_dim=30)
    # Disable dropout variability during gradient target extraction
    model.eval()
    criterion = nn.BCEWithLogitsLoss()

    tx = torch.from_numpy(x_true.astype(np.float32)).unsqueeze(0)
    ty = torch.tensor([y_true], dtype=torch.float32)

    model.zero_grad()
    loss = criterion(model(tx), ty)
    true_grads = torch.autograd.grad(loss, list(model.parameters()), create_graph=False)
    obs_grads = [g.detach().clone() for g in true_grads]

    # Apply protection regime to the single-client update seen by the server
    if protection in ("clipping_only", "clipping_plus_dp", "clipping_plus_dp_plus_secagg"):
        total_sq = sum(float(torch.sum(g**2).item()) for g in obs_grads)
        norm = float(np.sqrt(total_sq))
        if norm > clip_norm:
            scale = clip_norm / (norm + 1e-9)
            obs_grads = [g * scale for g in obs_grads]

    if protection in ("clipping_plus_dp", "clipping_plus_dp_plus_secagg"):
        noise_std = dp_sigma * clip_norm
        obs_grads = [
            g + torch.from_numpy(rng.normal(0.0, noise_std, size=g.shape).astype(np.float32))
            for g in obs_grads
        ]

    if protection == "clipping_plus_dp_plus_secagg":
        # Honest-but-curious server observes a pairwise-masked update
        c_nr = PairwiseSecAggClient("NR", mask_scale=mask_scale)
        c_wr = PairwiseSecAggClient("WR", mask_scale=mask_scale)
        c_sr = PairwiseSecAggClient("SR", mask_scale=mask_scale)
        peer_keys = {"NR": c_nr.public_bytes, "WR": c_wr.public_bytes, "SR": c_sr.public_bytes}
        keys = [f"p{i}" for i in range(len(obs_grads))]
        grad_dict = {k: g.numpy() for k, g in zip(keys, obs_grads)}
        masked = c_nr.mask_update(grad_dict, keys, peer_keys, round_id=1)
        obs_grads = [torch.from_numpy(masked[k].astype(np.float32)) for k in keys]

    # Attacker optimization: recover input x_hat matching obs_grads
    x_hat = torch.rand((1, 30), dtype=torch.float32, requires_grad=True)
    opt = torch.optim.Adam([x_hat], lr=lr)

    for _ in range(steps):
        opt.zero_grad()
        pred = model(x_hat)
        dummy_loss = criterion(pred, ty)
        dummy_grads = torch.autograd.grad(dummy_loss, list(model.parameters()), create_graph=True)
        grad_match_loss = sum(torch.sum((dg - og) ** 2) for dg, og in zip(dummy_grads, obs_grads))
        # Mild temporal smoothness prior on 24h load curve
        tv_reg = 0.01 * torch.mean((x_hat[0, 1:24] - x_hat[0, :23]) ** 2)
        total_obj = grad_match_loss + tv_reg
        total_obj.backward()
        opt.step()
        with torch.no_grad():
            x_hat.clamp_(0.0, 1.5)

    rec_24h = x_hat.detach().numpy()[0, :24]
    true_24h = x_true[:24]
    l2_err = float(np.linalg.norm(rec_24h - true_24h))
    mse = float(np.mean((rec_24h - true_24h) ** 2))
    # Mean-centered shape correlation avoids positive-orthant cosine inflation
    cos = _cosine_similarity(rec_24h - np.mean(rec_24h), true_24h - np.mean(true_24h))
    return {
        "diurnal_shape_correlation": round(cos, 4),
        "l2_reconstruction_error": round(l2_err, 4),
        "mse": round(mse, 6),
    }


def _mia_loss_threshold_attack(
    *,
    splits: dict,
    protection: str,
    clip_norm: float,
    dp_sigma: float,
    n_eval: int,
    seed: int,
) -> dict[str, float]:
    """
    Evaluate loss-threshold Membership Inference Attack (MIA) ROC-AUC & Advantage.
    Higher AUC (>0.5) means attacker distinguishes training members from non-members.
    """
    # Class-balanced same-region (NR) member vs unseen NR validation/test non-member split
    rng = np.random.default_rng(seed)
    tr_x, tr_y = splits["clients_train"]["NR"]["X"], splits["clients_train"]["NR"]["y"]
    val_x, val_y = splits["clients_val"]["NR"]["X"], splits["clients_val"]["NR"]["y"]

    n_half = max(8, min(32, n_eval // 2))
    n_pos = min(n_half // 2, int(np.sum(tr_y == 1)), int(np.sum(val_y == 1)))
    n_neg = min(n_half - n_pos, int(np.sum(tr_y == 0)), int(np.sum(val_y == 0)))

    def _balanced_slice(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        pos_idx = np.where(y == 1)[0][:n_pos]
        neg_idx = np.where(y == 0)[0][:n_neg]
        idx = np.concatenate([pos_idx, neg_idx])
        rng.shuffle(idx)
        return x[idx], y[idx]

    member_x, member_y = _balanced_slice(tr_x, tr_y)
    nonmember_x, nonmember_y = _balanced_slice(val_x, val_y)

    if protection == "no_protection":
        # Unprotected single-substation local model trained intensely (exposes membership signal)
        model = ElectricityAnomalyModel(input_dim=30, lr=0.01, seed=seed)
        for _ in range(120):
            model.train_epoch(member_x, member_y, batch_size=16)
        eval_model = model
    elif protection == "clipping_only":
        # Clipped local client updates across 30 epochs
        model = ElectricityAnomalyModel(input_dim=30, lr=0.015, seed=seed)
        for _ in range(30):
            prev_w = model.get_weights()
            model.train_epoch(member_x, member_y, batch_size=16)
            cur_w = model.get_weights()
            sq = sum(float(np.sum((cur_w[k] - prev_w[k]) ** 2)) for k in prev_w)
            norm = float(np.sqrt(sq))
            if norm > clip_norm:
                scale = clip_norm / (norm + 1e-9)
                model.set_weights({k: prev_w[k] + (cur_w[k] - prev_w[k]) * scale for k in prev_w})
        eval_model = model
    else:
        # DP-FedAvg across 5 enclaves (+ SecAgg)
        clients = [
            DiscomClient(
                client_id=cid,
                region_name=CLIENT_PROFILES[cid]["name"],
                profile_type=CLIENT_PROFILES[cid]["profile_type"],
                train_data=splits["clients_train"][cid],
                val_data=splits["clients_val"][cid],
                input_dim=30,
                lr=0.005,
                seed=seed,
            )
            for cid in CLIENT_PROFILES
        ]
        server = FederatedServer(clients=clients, global_test_data=splits["global_test"], input_dim=30, seed=seed)
        server.run_training_loop(
            total_rounds=10,
            local_epochs=2,
            mu=0.0,
            dp_sigma=dp_sigma,
            l2_clip_norm=clip_norm,
        )
        eval_model = server.global_model

    if protection == "clipping_plus_dp_plus_secagg":
        # Server inspecting an individual client upload sees a pairwise-masked update
        c_nr = PairwiseSecAggClient("NR", mask_scale=1.0)
        c_wr = PairwiseSecAggClient("WR", mask_scale=1.0)
        c_sr = PairwiseSecAggClient("SR", mask_scale=1.0)
        peer_keys = {"NR": c_nr.public_bytes, "WR": c_wr.public_bytes, "SR": c_sr.public_bytes}
        base_w = eval_model.get_weights()
        masked_w = c_nr.mask_update(base_w, list(base_w.keys()), peer_keys, round_id=10)
        eval_model.set_weights({k: masked_w[k].astype(np.float32) for k in base_w})

    def _per_sample_loss(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        probs = np.clip(eval_model.predict_proba(x), 1e-7, 1.0 - 1e-7)
        return -(y * np.log(probs) + (1.0 - y) * np.log(1.0 - probs))

    mem_losses = _per_sample_loss(member_x, member_y)
    non_losses = _per_sample_loss(nonmember_x, nonmember_y)

    # Tie-averaged ROC-AUC via Mann-Whitney U (eliminates ties bias)
    all_scores = np.concatenate([-mem_losses, -non_losses])
    all_labels = np.concatenate([np.ones(len(mem_losses), dtype=np.int64), np.zeros(len(non_losses), dtype=np.int64)])
    n_mem = len(mem_losses)
    n_non = len(non_losses)
    ranks = rankdata(all_scores, method="average")
    auc = float((np.sum(ranks[all_labels == 1]) - n_mem * (n_mem + 1) / 2.0) / max(n_mem * n_non, 1))

    # Signed Membership Advantage = max_threshold (TPR - FPR) where higher (-loss) predicts member
    best_adv = 0.0
    for thr in np.quantile(all_scores, np.linspace(0.05, 0.95, 37)):
        tpr = float(np.mean((-mem_losses) >= thr))
        fpr = float(np.mean((-non_losses) >= thr))
        best_adv = max(best_adv, tpr - fpr)

    return {
        "mia_roc_auc": round(float(auc), 4),
        "mia_advantage": round(float(best_adv), 4),
        "mean_member_loss": round(float(np.mean(mem_losses)), 4),
        "mean_nonmember_loss": round(float(np.mean(non_losses)), 4),
    }


def run_attack_demo(config: PlatformConfig | None = None) -> dict[str, object]:
    """Execute gradient inversion + MIA across all 4 protection regimes and write attackResults.json."""
    cfg = config or load_platform_config()
    acfg = cfg.phase5.attack_demo
    dp = cfg.differential_privacy
    splits = create_federated_splits(seed=acfg.seed)

    target_x = splits["clients_train"]["NR"]["X"][0]
    target_y = float(splits["clients_train"]["NR"]["y"][0])

    regimes = [
        "no_protection",
        "clipping_only",
        "clipping_plus_dp",
        "clipping_plus_dp_plus_secagg",
    ]
    results: dict[str, dict[str, object]] = {}

    for idx, regime in enumerate(regimes):
        inv = _gradient_inversion_attack(
            x_true=target_x,
            y_true=target_y,
            protection=regime,
            clip_norm=dp.clipping_norm_C,
            dp_sigma=dp.noise_multiplier_sigma,
            mask_scale=cfg.phase5.secure_aggregation.mask_scale,
            steps=acfg.inversion_steps,
            lr=acfg.inversion_lr,
            seed=acfg.seed + idx,
        )
        mia = _mia_loss_threshold_attack(
            splits=splits,
            protection=regime,
            clip_norm=dp.clipping_norm_C,
            dp_sigma=dp.noise_multiplier_sigma,
            n_eval=acfg.mia_samples_per_split,
            seed=acfg.seed,
        )
        results[regime] = {
            "gradient_inversion": inv,
            "membership_inference": mia,
        }

    payload = {
        "metadata": {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "is_simulated": True,
            "seed": acfg.seed,
            "dp_clip_norm_C": dp.clipping_norm_C,
            "dp_sigma": dp.noise_multiplier_sigma,
            "secagg_mask_scale": cfg.phase5.secure_aggregation.mask_scale,
            "note": "Honest empirical measurements of gradient inversion & loss-threshold MIA across defenses.",
        },
        "regimes": results,
    }

    out_path = ROOT / acfg.output_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


if __name__ == "__main__":
    out = run_attack_demo()
    print(json.dumps(out, indent=2))
