"""
Generalized Multi-Vertical Model Registry for UrjaSetu Federated Learning (Phase 3).
Each vertical task declares its model class/factory, feature schema, loss, metrics,
and non-IID partitioner while sharing the FedAvg / FedProx / DP-Gaussian code paths.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Literal

from .dataset import FEATURE_NAMES as ENERGY_FEATURE_NAMES, create_federated_splits
from .models import ElectricityAnomalyModel


TaskType = Literal["binary", "regression"]


@dataclass(frozen=True)
class VerticalSpec:
    """Declarative specification for a federated vertical model task."""

    vertical_id: str
    task_id: str
    task_type: TaskType
    feature_schema: tuple[str, ...]
    loss_name: str
    metric_names: tuple[str, ...]
    model_factory: Callable[..., ElectricityAnomalyModel]
    partitioner: Callable[..., dict[str, Any]]
    is_simulated: bool = True


INDUSTRIAL_FEATURE_SCHEMA: tuple[str, ...] = (
    "vib_mean_norm",
    "vib_std_norm",
    "vib_max_norm",
    "kurtosis_mean_norm",
    "current_mean_norm",
    "current_std_norm",
    "temp_mean_norm",
    "temp_slope",
    "rpm_mean_norm",
    "pf_mean",
    "dropout_fraction",
    "vib_x_temp",
    "spectral_energy",
    "dom_freq_ratio",
    "high_freq_ratio",
    "spectral_entropy",
)

CIVIC_FEATURE_SCHEMA: tuple[str, ...] = (
    "vehicles_mean_norm",
    "vehicles_std_norm",
    "queue_mean_norm",
    "queue_max_norm",
    "queue_slope_norm",
    "speed_mean_norm",
    "speed_min_norm",
    "congestion_idx",
    "power_ratio",
    "flow_imbalance",
    "pressure_ratio",
    "dropout_fraction",
)


def _energy_model_factory(input_dim: int = 30, lr: float = 0.005, seed: int = 42) -> ElectricityAnomalyModel:
    return ElectricityAnomalyModel(input_dim=input_dim, lr=lr, seed=seed, task="binary")


def _industrial_fault_model_factory(input_dim: int = 16, lr: float = 0.008, seed: int = 42) -> ElectricityAnomalyModel:
    return ElectricityAnomalyModel(input_dim=input_dim, lr=lr, seed=seed, task="binary")


def _industrial_rul_model_factory(input_dim: int = 16, lr: float = 0.008, seed: int = 42) -> ElectricityAnomalyModel:
    return ElectricityAnomalyModel(input_dim=input_dim, lr=lr, seed=seed, task="regression")


def _civic_forecast_model_factory(input_dim: int = 12, lr: float = 0.008, seed: int = 42) -> ElectricityAnomalyModel:
    return ElectricityAnomalyModel(input_dim=input_dim, lr=lr, seed=seed, task="regression")


def _lazy_industrial_fault_partitioner(**kwargs: Any) -> dict[str, Any]:
    from .industrial_fl import create_industrial_splits
    return create_industrial_splits(target="fault", **kwargs)


def _lazy_industrial_rul_partitioner(**kwargs: Any) -> dict[str, Any]:
    from .industrial_fl import create_industrial_splits
    return create_industrial_splits(target="rul", **kwargs)


def _lazy_civic_partitioner(**kwargs: Any) -> dict[str, Any]:
    from .civic_fl import create_civic_forecast_splits
    return create_civic_forecast_splits(**kwargs)


MODEL_REGISTRY: dict[str, VerticalSpec] = {
    "energy_theft": VerticalSpec(
        vertical_id="energy",
        task_id="energy_theft",
        task_type="binary",
        feature_schema=tuple(ENERGY_FEATURE_NAMES),
        loss_name="BCEWithLogitsLoss",
        metric_names=("roc_auc", "f1_score", "precision", "recall", "precision_at_k"),
        model_factory=_energy_model_factory,
        partitioner=create_federated_splits,
    ),
    "industrial_fault": VerticalSpec(
        vertical_id="industrial",
        task_id="industrial_fault",
        task_type="binary",
        feature_schema=INDUSTRIAL_FEATURE_SCHEMA,
        loss_name="BCEWithLogitsLoss",
        metric_names=("roc_auc", "f1_score", "precision", "recall"),
        model_factory=_industrial_fault_model_factory,
        partitioner=_lazy_industrial_fault_partitioner,
    ),
    "industrial_rul": VerticalSpec(
        vertical_id="industrial",
        task_id="industrial_rul",
        task_type="regression",
        feature_schema=INDUSTRIAL_FEATURE_SCHEMA,
        loss_name="MSELoss",
        metric_names=("mae_hours", "rmse_hours", "asymmetric_late_penalty", "late_warning_rate"),
        model_factory=_industrial_rul_model_factory,
        partitioner=_lazy_industrial_rul_partitioner,
    ),
    "civic_traffic_forecast": VerticalSpec(
        vertical_id="civic",
        task_id="civic_traffic_forecast",
        task_type="regression",
        feature_schema=CIVIC_FEATURE_SCHEMA,
        loss_name="MSELoss",
        metric_names=("mae_vehicles", "rmse_vehicles"),
        model_factory=_civic_forecast_model_factory,
        partitioner=_lazy_civic_partitioner,
    ),
}


def get_vertical_spec(task_id: str) -> VerticalSpec:
    """Lookup a registered vertical model specification."""
    if task_id not in MODEL_REGISTRY:
        raise KeyError(f"Unknown vertical task '{task_id}'. Registered: {list(MODEL_REGISTRY.keys())}")
    return MODEL_REGISTRY[task_id]


def list_registered_models() -> list[str]:
    """Return all registered vertical task IDs."""
    return list(MODEL_REGISTRY.keys())
