"""Unit tests for NASA C-MAPSS loader & federated splitter in sensors/cmapss.py."""

from sensors.cmapss import parse_cmapss_lines, partition_cmapss_by_factory


def _make_fake_cmapss_lines(n_units: int = 6, cycles_per_unit: int = 10) -> list[str]:
    lines: list[str] = []
    for unit in range(1, n_units + 1):
        for cyc in range(1, cycles_per_unit + 1):
            ops = [0.001, 0.0002, 100.0]
            sensors = [500.0 + unit * 2.0 + cyc * 0.5 + s * 0.1 for s in range(21)]
            row = [str(unit), str(cyc)] + [f"{v:.4f}" for v in (ops + sensors)]
            lines.append(" ".join(row))
    return lines


def test_cmapss_parse_and_federated_partition() -> None:
    lines = _make_fake_cmapss_lines(n_units=6, cycles_per_unit=12)
    records = parse_cmapss_lines(lines, max_rul_cap=125)
    assert len(records) == 72
    assert records[0].true_rul == 11
    assert records[11].true_rul == 0
    assert {"vibration_rms", "motor_current", "temperature"}.issubset(records[0].metrics.keys())

    splits = partition_cmapss_by_factory(records, seed=42)
    assert len(splits) == 3
    unit_sets = [{r.unit_id for r in recs} for recs in splits.values()]
    # Zero unit leakage across federated factories
    assert all(len(u) >= 1 for u in unit_sets)
    assert len(set().union(*unit_sets)) == 6
    assert sum(len(u) for u in unit_sets) == 6
