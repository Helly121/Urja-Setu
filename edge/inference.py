"""
Edge Inference Engine Abstraction with ONNX Runtime Backend.
Loads INT8-quantized (or FP32) ONNX models under constrained CPU thread budgets.
"""

from __future__ import annotations

from pathlib import Path
import time
from typing import Protocol
import numpy as np
import onnxruntime as ort

from sensors.config import PlatformConfig, load_platform_config
from sensors.schemas import Vertical


class InferenceEngine(Protocol):
    """Protocol for local edge anomaly inference backends."""

    @property
    def model_version(self) -> str: ...

    @property
    def backend_name(self) -> str: ...

    def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
        """Run inference on 1D feature vector, returning (probability, latency_ms)."""
        ...


class OnnxInferenceEngine:
    """ONNX Runtime inference backend tuned for constrained edge devices."""

    def __init__(
        self,
        model_path: str | Path,
        *,
        model_version: str = "edge-onnx-int8-v1",
        intra_op_threads: int = 1,
    ) -> None:
        self.model_path = Path(model_path)
        if not self.model_path.exists():
            raise FileNotFoundError(
                f"ONNX model not found at '{self.model_path}'. Run 'python scripts/export_onnx.py' first."
            )
        self._model_version = model_version

        sess_opts = ort.SessionOptions()
        sess_opts.intra_op_num_threads = max(1, intra_op_threads)
        sess_opts.inter_op_num_threads = 1
        sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        self._session = ort.InferenceSession(
            str(self.model_path),
            sess_options=sess_opts,
            providers=["CPUExecutionProvider"],
        )
        self._input_name = self._session.get_inputs()[0].name
        self._output_name = self._session.get_outputs()[0].name

    @property
    def model_version(self) -> str:
        return self._model_version

    @property
    def backend_name(self) -> str:
        return "onnxruntime-cpu"

    def predict_batch(self, features: np.ndarray) -> tuple[np.ndarray, float]:
        """Run batched inference on shape (N, D) float32 array."""
        x = np.asarray(features, dtype=np.float32)
        if x.ndim == 1:
            x = x[None, :]
        t0 = time.perf_counter()
        out = self._session.run([self._output_name], {self._input_name: x})[0]
        latency_ms = (time.perf_counter() - t0) * 1000.0
        probs = np.clip(np.asarray(out, dtype=np.float32).reshape(-1), 0.0, 1.0)
        return probs, latency_ms

    def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
        """Run single-sample inference returning (anomaly_score in [0,1], latency_ms)."""
        probs, latency_ms = self.predict_batch(features)
        return float(probs[0]), latency_ms


def resolve_model_path(
    vertical: Vertical,
    *,
    prefer_int8: bool = True,
    config: PlatformConfig | None = None,
) -> Path:
    """Resolve exported ONNX model path (INT8 preferred, FP32 fallback)."""
    cfg = config or load_platform_config()
    models_dir = Path(cfg.edge.models_dir)
    int8_path = models_dir / f"{vertical}_anomaly_int8.onnx"
    fp32_path = models_dir / f"{vertical}_anomaly_fp32.onnx"
    if prefer_int8 and int8_path.exists():
        return int8_path
    if fp32_path.exists():
        return fp32_path
    return int8_path if prefer_int8 else fp32_path


def load_vertical_engine(
    vertical: Vertical,
    *,
    prefer_int8: bool = True,
    config: PlatformConfig | None = None,
) -> OnnxInferenceEngine:
    """Instantiate the ONNX Runtime inference engine for a given vertical."""
    cfg = config or load_platform_config()
    model_path = resolve_model_path(vertical, prefer_int8=prefer_int8, config=cfg)
    suffix = "int8" if "int8" in model_path.name else "fp32"
    return OnnxInferenceEngine(
        model_path=model_path,
        model_version=f"{cfg.edge.model_version}-{suffix}",
        intra_op_threads=cfg.edge.resource_budget.soft_cpu_threads,
    )
