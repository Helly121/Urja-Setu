"""
NASA C-MAPSS Turbofan Degradation Dataset Loader & Federated Factory Splitter.
Allows swapping real C-MAPSS engine trajectories into the 3 federated industrial factory nodes.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
import numpy as np

from .config import PlatformConfig, load_platform_config


@dataclass(frozen=True)
class CmapssRecord:
    """Single cycle observation parsed from NASA C-MAPSS FD00x data."""

    unit_id: int
    cycle: int
    true_rul: int
    metrics: dict[str, float]


def parse_cmapss_lines(
    lines: Iterable[str],
    *,
    max_rul_cap: int = 125,
    sensor_indices: list[int] | None = None,
) -> list[CmapssRecord]:
    """
    Parse whitespace-delimited NASA C-MAPSS lines:
    [unit_id, cycle, op1, op2, op3, s1..s21].
    Maps 6 chosen sensors into industrial-compatible telemetry keys.
    """
    rows: list[list[float]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        parts = [float(tok) for tok in stripped.split()]
        if len(parts) < 26:
            raise ValueError(f"Expected >= 26 columns in C-MAPSS row, got {len(parts)}")
        rows.append(parts[:26])

    if not rows:
        return []

    arr = np.array(rows, dtype=np.float64)
    units = arr[:, 0].astype(int)
    cycles = arr[:, 1].astype(int)

    # Max cycle per engine unit for RUL calculation
    max_cycle_by_unit: dict[int, int] = {}
    for u, c in zip(units, cycles):
        if u not in max_cycle_by_unit or c > max_cycle_by_unit[u]:
            max_cycle_by_unit[u] = int(c)

    # Sensor columns start at index 5 (s1 = col 5, so 1-based sensor i is col 4 + i)
    idx_list = sensor_indices or [2, 3, 4, 7, 11, 12]
    if len(idx_list) < 6:
        raise ValueError("sensor_indices must contain at least 6 sensor indices")

    target_keys = [
        "temperature",
        "rpm",
        "vibration_rms",
        "motor_current",
        "vibration_kurtosis",
        "power_factor",
    ]
    raw_sensors = np.column_stack([arr[:, 4 + s_idx] for s_idx in idx_list[:6]])

    # Normalize each selected sensor column to [0, 1] for stable federated features
    mins = np.min(raw_sensors, axis=0)
    spans = np.maximum(np.max(raw_sensors, axis=0) - mins, 1e-6)
    norm_sensors = (raw_sensors - mins) / spans

    records: list[CmapssRecord] = []
    for i in range(len(arr)):
        u = int(units[i])
        c = int(cycles[i])
        rul = min(max_rul_cap, max_cycle_by_unit[u] - c)
        metrics = {
            key: round(float(norm_sensors[i, j]), 5)
            for j, key in enumerate(target_keys)
        }
        records.append(CmapssRecord(unit_id=u, cycle=c, true_rul=rul, metrics=metrics))
    return records


def load_cmapss_file(
    path: str | Path,
    config: PlatformConfig | None = None,
) -> list[CmapssRecord]:
    """Load and parse a local NASA C-MAPSS file using config/platform.yaml settings."""
    cfg = config or load_platform_config()
    cmapss_cfg = cfg.verticals.industrial.cmapss
    file_path = Path(path)
    with file_path.open("r", encoding="utf-8") as fh:
        return parse_cmapss_lines(
            fh,
            max_rul_cap=cmapss_cfg.max_rul_cap,
            sensor_indices=cmapss_cfg.sensor_indices,
        )


def partition_cmapss_by_factory(
    records: list[CmapssRecord],
    factory_ids: list[str] | None = None,
    *,
    alpha: float | None = None,
    seed: int | None = None,
    config: PlatformConfig | None = None,
) -> dict[str, list[CmapssRecord]]:
    """
    Non-IID Dirichlet partition of C-MAPSS engine units across federated factory enclaves.
    Guarantees all cycles of an engine unit stay within a single factory (zero leakage).
    """
    cfg = config or load_platform_config()
    factories = factory_ids or list(cfg.verticals.industrial.factories.keys())
    dir_alpha = alpha if alpha is not None else cfg.verticals.industrial.cmapss.dirichlet_alpha
    rng = np.random.default_rng(cfg.platform.seed if seed is None else seed)

    unique_units = sorted({r.unit_id for r in records})
    if not unique_units:
        return {fid: [] for fid in factories}

    probs = rng.dirichlet([dir_alpha] * len(factories))
    assignments: dict[int, str] = {}
    for idx, unit_id in enumerate(unique_units):
        # Guarantee each factory gets at least one unit when enough units exist
        if idx < len(factories):
            assignments[unit_id] = factories[idx]
        else:
            assignments[unit_id] = str(rng.choice(factories, p=probs))

    split: dict[str, list[CmapssRecord]] = {fid: [] for fid in factories}
    for rec in records:
        split[assignments[rec.unit_id]].append(rec)
    return split
