from __future__ import annotations

import threading
from typing import Any

import numpy as np

from traffic.config import TrafficSettings


VEHICLE_CLASS_NAMES = {
    2: "car",
    3: "motorcycle",
    5: "bus",
    7: "truck",
}


class TrafficModelUnavailable(RuntimeError):
    pass


class TrafficModelNotFound(TrafficModelUnavailable):
    pass


class TrafficVehicleDetector:
    """Lazy, explicit-path YOLO detector; never downloads weights during application startup."""

    def __init__(self, settings: TrafficSettings) -> None:
        self.settings = settings
        self._model: Any | None = None
        self._device: str | None = None
        self._load_lock = threading.Lock()
        self._predict_lock = threading.Lock()

    @property
    def device(self) -> str | None:
        return self._device

    @property
    def model_name(self) -> str:
        return self.settings.model_path.stem

    def load(self) -> None:
        if self._model is not None:
            return
        with self._load_lock:
            if self._model is not None:
                return
            if not self.settings.model_path.is_file():
                raise TrafficModelNotFound(
                    f"YOLO model file is missing: {self.settings.model_path}. "
                    "Set URJASETU_TRAFFIC_MODEL_PATH to an existing compatible model."
                )
            try:
                import torch
                from ultralytics import YOLO
            except (ImportError, OSError, RuntimeError) as exc:
                raise TrafficModelUnavailable(
                    "Ultralytics and PyTorch are required for Public Traffic inference"
                ) from exc

            device = "cuda:0" if torch.cuda.is_available() else "cpu"
            try:
                model = YOLO(str(self.settings.model_path), task="detect")
            except Exception as exc:
                raise TrafficModelUnavailable(
                    f"YOLO model could not be loaded ({type(exc).__name__})"
                ) from exc
            self._validate_class_mapping(model)
            self._model = model
            self._device = device

    @staticmethod
    def _validate_class_mapping(model: Any) -> None:
        names = getattr(model, "names", None)
        if isinstance(names, dict):
            actual = {class_id: str(names.get(class_id, "")).lower() for class_id in VEHICLE_CLASS_NAMES}
        elif isinstance(names, (list, tuple)):
            actual = {
                class_id: str(names[class_id]).lower() if class_id < len(names) else ""
                for class_id in VEHICLE_CLASS_NAMES
            }
        else:
            actual = {}
        expected = {class_id: name for class_id, name in VEHICLE_CLASS_NAMES.items()}
        if actual != expected:
            raise TrafficModelUnavailable(
                "YOLO checkpoint class mapping is incompatible with the configured vehicle classes"
            )

    def predict(
        self,
        frame: np.ndarray,
        *,
        confidence_floor: float,
        image_size: int | None = None,
    ) -> tuple[Any, int]:
        self.load()
        if self._model is None or self._device is None:
            raise TrafficModelUnavailable("YOLO model did not initialize")
        with self._predict_lock:
            results = self._model.predict(
                source=frame,
                conf=confidence_floor,
                imgsz=image_size or self.settings.image_size,
                device=self._device,
                verbose=False,
            )
        if not results:
            raise TrafficModelUnavailable("YOLO returned no frame result")
        boxes = results[0].boxes
        if boxes is None:
            from ultralytics.engine.results import Boxes

            boxes = Boxes(np.empty((0, 6), dtype=np.float32), frame.shape[:2])
        cpu_boxes = boxes.cpu().numpy()
        class_ids = np.asarray(cpu_boxes.cls, dtype=np.int32)
        vehicle_mask = np.isin(class_ids, tuple(VEHICLE_CLASS_NAMES))
        return cpu_boxes[vehicle_mask], int(np.count_nonzero(vehicle_mask))


class ByteTrackSession:
    """One independent Ultralytics ByteTrack state machine per processing session."""

    def __init__(self, confidence_threshold: float) -> None:
        from ultralytics.cfg import IterableSimpleNamespace, YAML
        from ultralytics.trackers.byte_tracker import BYTETracker
        from ultralytics.utils.checks import check_yaml

        tracker_path = check_yaml("bytetrack.yaml")
        args = YAML.load(tracker_path)
        args["track_high_thresh"] = confidence_threshold
        args["new_track_thresh"] = confidence_threshold
        args["track_low_thresh"] = min(float(args["track_low_thresh"]), confidence_threshold * 0.8)
        self._tracker = BYTETracker(IterableSimpleNamespace(**args))

    def update(self, detections: Any, frame: np.ndarray) -> np.ndarray:
        return self._tracker.update(detections, frame)

