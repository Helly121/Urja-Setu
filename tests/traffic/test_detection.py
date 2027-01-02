from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType

import pytest

from traffic.config import TrafficSettings
from traffic.detection import TrafficModelNotFound, TrafficModelUnavailable, TrafficVehicleDetector


def _settings(tmp_path: Path, model_path: Path) -> TrafficSettings:
    return TrafficSettings(storage_dir=tmp_path / "traffic", model_path=model_path)


def test_missing_local_weights_fail_without_downloading(tmp_path: Path) -> None:
    model_path = tmp_path / "missing.pt"
    detector = TrafficVehicleDetector(_settings(tmp_path, model_path))

    with pytest.raises(TrafficModelNotFound):
        detector.load()

    assert not model_path.exists()


def test_corrupt_local_weights_fail_as_model_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model_path = tmp_path / "corrupt.pt"
    model_path.write_bytes(b"not a model checkpoint")
    ultralytics = ModuleType("ultralytics")

    def reject_checkpoint(*args: object, **kwargs: object) -> None:
        raise RuntimeError("invalid checkpoint")

    ultralytics.YOLO = reject_checkpoint  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "ultralytics", ultralytics)
    detector = TrafficVehicleDetector(_settings(tmp_path, model_path))

    with pytest.raises(TrafficModelUnavailable, match="RuntimeError"):
        detector.load()


def test_checkpoint_with_incompatible_class_order_is_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model_path = tmp_path / "other-classes.pt"
    model_path.write_bytes(b"checkpoint")
    ultralytics = ModuleType("ultralytics")

    class WrongClassModel:
        names = {2: "bus", 3: "motorcycle", 5: "car", 7: "truck"}

    ultralytics.YOLO = lambda *args, **kwargs: WrongClassModel()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "ultralytics", ultralytics)
    detector = TrafficVehicleDetector(_settings(tmp_path, model_path))

    with pytest.raises(TrafficModelUnavailable, match="class mapping"):
        detector.load()
