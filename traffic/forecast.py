from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np

MODEL_VERSION = "traffic-linear-chronological-v1"
MINIMUM_OBSERVATIONS = 48
MINIMUM_SPAN_SECONDS = 3600.0
HORIZON_STEPS = 6


def forecast_visible_tracks(points: list[tuple[datetime, float]]) -> dict[str, object]:
    """Chronological linear fit. Returns an explicit unavailable result when data is too thin."""
    ordered = sorted(points, key=lambda item: item[0])
    deduped: list[tuple[datetime, float]] = []
    for timestamp, value in ordered:
        if deduped and deduped[-1][0] == timestamp:
            deduped[-1] = (timestamp, value)
        else:
            deduped.append((timestamp, float(value)))
    span = (deduped[-1][0] - deduped[0][0]).total_seconds() if len(deduped) >= 2 else 0.0
    if len(deduped) < MINIMUM_OBSERVATIONS or span < MINIMUM_SPAN_SECONDS:
        return {
            "available": False,
            "reason": "Insufficient historical data for reliable forecasting.",
            "minimum_observations": MINIMUM_OBSERVATIONS,
            "minimum_span_seconds": MINIMUM_SPAN_SECONDS,
            "observations": len(deduped),
            "span_seconds": span,
            "model_version": MODEL_VERSION,
        }

    split = int(len(deduped) * 0.8)
    if split < 2 or split >= len(deduped):
        return {
            "available": False,
            "reason": "Insufficient historical data for reliable forecasting.",
            "minimum_observations": MINIMUM_OBSERVATIONS,
            "minimum_span_seconds": MINIMUM_SPAN_SECONDS,
            "observations": len(deduped),
            "span_seconds": span,
            "model_version": MODEL_VERSION,
        }
    origin = deduped[0][0]

    def seconds(timestamp: datetime) -> float:
        return (timestamp - origin).total_seconds()

    train = deduped[:split]
    test = deduped[split:]
    train_x = np.asarray([seconds(item[0]) for item in train], dtype=float)
    train_y = np.asarray([item[1] for item in train], dtype=float)
    if float(np.ptp(train_x)) <= 0:
        return {
            "available": False,
            "reason": "Insufficient historical data for reliable forecasting.",
            "minimum_observations": MINIMUM_OBSERVATIONS,
            "minimum_span_seconds": MINIMUM_SPAN_SECONDS,
            "observations": len(deduped),
            "span_seconds": span,
            "model_version": MODEL_VERSION,
        }
    slope, intercept = (float(value) for value in np.polyfit(train_x, train_y, 1))

    def predict(offset: float) -> float:
        return max(0.0, intercept + slope * offset)

    actual = np.asarray([item[1] for item in test], dtype=float)
    predicted = np.asarray([predict(seconds(item[0])) for item in test], dtype=float)
    error = predicted - actual
    step = span / max(1, len(deduped) - 1)
    last_offset = seconds(deduped[-1][0])
    horizon = []
    for index in range(1, HORIZON_STEPS + 1):
        offset = last_offset + step * index
        horizon.append(
            {
                "timestamp": (origin + timedelta(seconds=offset)).isoformat(),
                "predicted_visible_tracks": predict(offset),
            }
        )
    return {
        "available": True,
        "reason": "Estimate only. This is a chronological linear fit, not a traffic simulation or signal plan.",
        "model_version": MODEL_VERSION,
        "metric": "visible_tracks",
        "observations": len(deduped),
        "span_seconds": span,
        "train_observations": split,
        "test_observations": len(test),
        "mae": float(np.mean(np.abs(error))),
        "rmse": float(np.sqrt(np.mean(error**2))),
        "horizon_seconds": step * HORIZON_STEPS,
        "actual_versus_predicted": [
            {
                "timestamp": item[0].isoformat(),
                "actual_visible_tracks": item[1],
                "predicted_visible_tracks": predict(seconds(item[0])),
            }
            for item in test
        ],
        "forecast": horizon,
        "minimum_observations": MINIMUM_OBSERVATIONS,
        "minimum_span_seconds": MINIMUM_SPAN_SECONDS,
    }
