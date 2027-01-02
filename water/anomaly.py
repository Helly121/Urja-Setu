from __future__ import annotations

from pathlib import Path
import json
import math
import random
from typing import Any


class GaussianBaselineModel:
    """Small unsupervised density model trained on reproducible normal-operation telemetry."""

    VERSION = "water-gaussian-baseline-v1"
    FEATURES = ("flow_imbalance_m3h", "average_pressure_bar", "reservoir_level_pct",
                "pump_energy_intensity_kwh_m3", "quality_deviation")

    def __init__(self, artifact_path: Path | None = None) -> None:
        self.artifact_path = artifact_path
        self.means: list[float] = []
        self.scales: list[float] = []
        self.status = "unavailable"
        if artifact_path and artifact_path.is_file():
            try:
                payload = json.loads(artifact_path.read_text(encoding="utf-8"))
                if payload.get("version") != self.VERSION or payload.get("features") != list(self.FEATURES):
                    raise ValueError("Water anomaly model artifact version or feature schema is incompatible")
                self.means = [float(value) for value in payload["means"]]
                self.scales = [max(1e-6, float(value)) for value in payload["scales"]]
                if len(self.means) != len(self.FEATURES) or len(self.scales) != len(self.FEATURES):
                    raise ValueError("Water anomaly model artifact has an invalid feature count")
                self.status = "loaded"
            except Exception as exc:
                raise RuntimeError(f"Water ML anomaly model could not load ({type(exc).__name__})") from exc
        else:
            self.train(seed=731, samples=512)

    def train(self, *, seed: int, samples: int) -> None:
        """Fit a diagonal Gaussian normal-operation density model on simulated baseline telemetry."""
        rng = random.Random(seed)
        columns = [[] for _ in self.FEATURES]
        for _ in range(samples):
            row = (rng.gauss(0.0, 7.0), rng.gauss(3.2, 0.18), rng.gauss(62.0, 11.0),
                   rng.gauss(0.019, 0.0025), abs(rng.gauss(0.0, 0.38)))
            for index, value in enumerate(row):
                columns[index].append(value)
        self.means = [sum(values) / len(values) for values in columns]
        self.scales = [max(1e-6, math.sqrt(sum((value - mean) ** 2 for value in values) / len(values)))
                       for values, mean in zip(columns, self.means)]
        self.status = "trained"
        if self.artifact_path:
            self.artifact_path.parent.mkdir(parents=True, exist_ok=True)
            self.artifact_path.write_text(json.dumps({"version": self.VERSION, "features": list(self.FEATURES),
                "means": self.means, "scales": self.scales, "training_samples": samples,
                "training_seed": seed, "source_type": "simulated_baseline"}, indent=2), encoding="utf-8")

    def score(self, values: dict[str, float]) -> float:
        if len(self.means) != len(self.FEATURES):
            raise RuntimeError("Water ML anomaly model is not initialized")
        terms = []
        for index, feature in enumerate(self.FEATURES):
            value = float(values[feature])
            if not math.isfinite(value):
                raise ValueError(f"Water ML input '{feature}' must be finite")
            terms.append(((value - self.means[index]) / self.scales[index]) ** 2)
        return sum(terms) / len(terms)


class WaterAnomalyDetector:
    def __init__(self, model: GaussianBaselineModel) -> None:
        self.model = model

    def evaluate(self, snapshot: dict[str, Any], runtime: dict[str, Any]) -> list[dict[str, Any]]:
        streaks: dict[str, int] = runtime.setdefault("anomaly_streaks", {})
        findings: list[dict[str, Any]] = []

        def sustained(key: str, condition: bool, count: int = 2) -> bool:
            streaks[key] = streaks.get(key, 0) + 1 if condition else 0
            return streaks[key] >= count

        reservoirs = snapshot["reservoirs"]
        mbr_pct = reservoirs["MBR-AMR-01"]["level_pct"]
        if sustained("low_reservoir", mbr_pct < 20.0):
            findings.append(self._finding("low_reservoir", "MBR-AMR-01", "high" if mbr_pct < 10 else "moderate",
                "rule_based", {"level_pct": mbr_pct, "threshold_pct": 20.0, "unit": "%"},
                "Review source replenishment and distribution schedules for the master balancing reservoir."))

        leak = snapshot["leak_evidence"]
        residual = leak["unaccounted_flow_m3h"]
        if sustained("pipeline_leak", residual > 55.0, count=3):
            findings.append(self._finding("suspected_pipeline_leak", "PIPE-MBR-TRANSFER", "high",
                "rule_based", {**leak, "threshold_m3h": 55.0, "sustained_ticks": streaks["pipeline_leak"]},
                "Investigate the sustained unexplained flow imbalance and compare upstream/downstream pressure."))

        for zone in snapshot["zones"]:
            pressure = zone["pressure_bar"]
            key = f"low_pressure:{zone['zone_id']}"
            if sustained(key, pressure < 2.0, count=2):
                findings.append(self._finding("low_pressure", zone["reservoir_id"], "moderate", "rule_based",
                    {"zone_id": zone["zone_id"], "pressure_bar": pressure, "threshold_bar": 2.0},
                    "Inspect pumping and downstream distribution conditions in the affected illustrative zone.", zone["zone_id"]))

        for pump in snapshot["pumps"]:
            key = f"pump_failure:{pump['asset_id']}"
            if sustained(key, pump["status"] == "off" and pump["expected_flow_m3h"] > 0, count=2):
                findings.append(self._finding("pump_failure", pump["asset_id"], "high", "rule_based",
                    {"pump_status": pump["status"], "observed_flow_m3h": pump["flow_m3h"],
                     "expected_flow_m3h": pump["expected_flow_m3h"]},
                    "Schedule an operator inspection of the pump and verify downstream delivery."))

        quality = snapshot["quality"]
        for parameter, value, bad, threshold, unit in (
            ("ph", quality["ph"], not 6.5 <= quality["ph"] <= 8.5, "6.5–8.5", "pH"),
            ("turbidity", quality["turbidity_ntu"], quality["turbidity_ntu"] > 5.0, 5.0, "NTU"),
            ("residual_chlorine", quality["residual_chlorine_mg_l"], quality["residual_chlorine_mg_l"] < 0.2,
             0.2, "mg/L"),
        ):
            if sustained(f"quality:{parameter}", bad, count=2):
                findings.append(self._finding("water_quality_threshold", "WTP-TAPOVAN-01", "high", "rule_based",
                    {"parameter": parameter, "value": value, "threshold": threshold, "unit": unit,
                     "sensor_status": "simulated; not laboratory-certified"},
                    "Flag this simulated sensor reading for operator review and appropriate verification."))

        pressure_history = runtime.setdefault("pressure_history", [])
        average_pressure = snapshot["analytics"]["average_pressure_bar"]
        if len(pressure_history) >= 8:
            baseline = pressure_history[-20:]
            mean = sum(baseline) / len(baseline)
            variance = sum((value - mean) ** 2 for value in baseline) / len(baseline)
            deviation = (average_pressure - mean) / max(0.08, math.sqrt(variance))
            if abs(deviation) >= 3.0 and sustained("statistical_pressure", True, count=2):
                findings.append(self._finding("pressure_statistical_deviation", "MBR-AMR-01", "moderate",
                    "statistical", {"average_pressure_bar": average_pressure, "rolling_mean_bar": mean,
                                    "z_score": deviation, "window_samples": len(baseline)},
                    "Review the pressure change against the recent rolling baseline."))
            else:
                sustained("statistical_pressure", False)
        pressure_history.append(average_pressure)
        del pressure_history[:-60]

        features = snapshot["ml_features"]
        score = self.model.score(features)
        if score >= 18.0 and sustained("ml_baseline", True, count=2):
            findings.append(self._finding("baseline_distribution_anomaly", "MBR-AMR-01", "moderate", "ml_based",
                {"model": GaussianBaselineModel.VERSION, "mean_squared_standardized_distance": score,
                 "threshold": 18.0, "features": features},
                "Review the multivariate telemetry pattern that differs from the trained simulated normal baseline."))
        elif score < 18.0:
            sustained("ml_baseline", False)
        return findings

    @staticmethod
    def _finding(kind: str, asset_id: str, severity: str, method: str,
                 evidence: dict[str, Any], action: str, zone_id: str | None = None) -> dict[str, Any]:
        return {"anomaly_type": kind, "asset_id": asset_id, "zone_id": zone_id,
                "severity": severity, "detection_method": method, "evidence": evidence,
                "reason": f"{kind.replace('_', ' ').capitalize()} persisted across the configured detector window.",
                "action": action}
