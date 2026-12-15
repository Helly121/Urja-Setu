"""
Typed configuration loader for config/platform.yaml.
All platform constants, ports, topics, nodes, and physics parameters live in platform.yaml.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any
import yaml
from pydantic import BaseModel, Field


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "platform.yaml"


class PlatformMetaConfig(BaseModel):
    name: str
    phase: int
    simulation_mode: bool
    seed: int
    schema_version: str


class PortsConfig(BaseModel):
    mqtt: int
    sensor_control_api: int
    platform_api: int
    edge_metrics_base: int


class MqttConfig(BaseModel):
    host: str
    docker_host: str
    port: int
    username: str
    password: str
    qos: int
    keepalive_s: int
    topic_prefix: str
    topic_template: str
    control_topic: str
    partition_topic: str = "urjasetu/control/partition"
    actuator_topic: str = "urjasetu/control/actuators"


class EdgeResourceBudgetConfig(BaseModel):
    profile_name: str
    cpus: float
    mem_limit_mb: int
    soft_cpu_threads: int


class EdgeThresholdsConfig(BaseModel):
    energy_anomaly_score: float
    industrial_anomaly_score: float
    civic_anomaly_score: float


class EdgeBenchmarkConfig(BaseModel):
    warmup_runs: int
    timed_runs: int
    latency_budget_ms_p95: float


class EdgeNodeTargetConfig(BaseModel):
    node_id: str
    vertical: str


class EdgeConfig(BaseModel):
    models_dir: str
    benchmarks_path: str
    sqlite_dir: str
    output_topic_template: str
    heartbeat_topic_template: str
    model_update_topic_template: str
    subscribe_topic_template: str
    energy_window_size: int
    industrial_window_size: int
    civic_window_size: int
    heartbeat_interval_s: float
    replay_interval_s: float
    replay_batch_size: int
    model_version: str
    resource_budget: EdgeResourceBudgetConfig
    thresholds: EdgeThresholdsConfig
    benchmark: EdgeBenchmarkConfig
    default_nodes: list[EdgeNodeTargetConfig]


class DifferentialPrivacyConfig(BaseModel):
    clipping_norm_C: float
    noise_multiplier_sigma: float
    target_delta: float
    fedprox_mu: float


class EnergyNodeConfig(BaseModel):
    name: str
    profile_type: str
    base_load_mean: float
    base_load_std: float
    anomaly_rate: float
    peak_hours: list[int]
    offpeak_hours: list[int]


class EnergyVerticalConfig(BaseModel):
    emit_interval_s: float
    fast_forward_step_s: float
    meters_per_node: int
    base_voltage_v: float
    voltage_jitter_v: float
    nominal_power_factor: float
    background_anomaly_prob: float
    fault_types: list[str]
    nodes: dict[str, EnergyNodeConfig]


class MachineProfileConfig(BaseModel):
    vibration_rms: float
    vibration_kurtosis: float
    motor_current: float
    temperature: float
    rpm: float
    power_factor: float
    initial_rul_min_h: float
    initial_rul_max_h: float


class IndustrialPhysicsConfig(BaseModel):
    wear_vib_gain: float
    wear_kurtosis_gain: float
    wear_temp_gain: float
    noise_fraction: float
    bearing_wear_rul_accel: float
    bearing_wear_vib_mult: float
    bearing_wear_kurtosis_add: float
    bearing_wear_temp_add: float
    overload_rul_accel: float
    overload_current_mult: float
    overload_temp_add: float
    overload_rpm_mult: float
    overload_pf_drop: float
    imbalance_vib_mult: float
    imbalance_kurtosis_add: float
    imbalance_osc_amp: float


class IndustrialDeviceConfig(BaseModel):
    device_id: str
    machine_type: str


class IndustrialFactoryConfig(BaseModel):
    name: str
    location: str
    devices: list[IndustrialDeviceConfig]


class CmapssConfig(BaseModel):
    subset: str
    local_dir: str
    download_urls: list[str]
    dirichlet_alpha: float
    max_rul_cap: int
    sensor_indices: list[int]


class IndustrialVerticalConfig(BaseModel):
    emit_interval_s: float
    fast_forward_step_s: float
    ambient_temp_c: float
    fault_types: list[str]
    machine_profiles: dict[str, MachineProfileConfig]
    physics: IndustrialPhysicsConfig
    factories: dict[str, IndustrialFactoryConfig]
    cmapss: CmapssConfig


class TrafficParamsConfig(BaseModel):
    lanes: int
    cycle_seconds: int
    base_vehicles_per_lane: float
    morning_peak_hour: float
    morning_peak_width: float
    morning_peak_amp: float
    evening_peak_hour: float
    evening_peak_width: float
    evening_peak_amp: float
    free_flow_speed_kmph: float
    min_speed_kmph: float
    accident_speed_mult: float
    accident_queue_mult: float
    road_block_speed_kmph: float
    road_block_queue_mult: float


class StreetlightParamsConfig(BaseModel):
    sunrise_hour: float
    sunset_hour: float
    nominal_power_kw: float
    daytime_standby_kw: float
    fault_power_drop_mult: float


class WaterParamsConfig(BaseModel):
    nominal_level_pct: float
    nominal_inflow_lpm: float
    nominal_outflow_lpm: float
    nominal_pressure_bar: float
    leak_outflow_mult: float
    leak_pressure_mult: float
    tank_capacity_liters: float


class CivicDeviceLocationConfig(BaseModel):
    device_id: str
    name: str
    lat: float | None = None
    lon: float | None = None
    traffic_weight: float | None = None


class CivicVerticalConfig(BaseModel):
    emit_interval_s: float
    fast_forward_step_s: float
    node_id: str
    node_name: str
    fault_types: list[str]
    traffic_params: TrafficParamsConfig
    streetlight_params: StreetlightParamsConfig
    water_params: WaterParamsConfig
    junctions: list[CivicDeviceLocationConfig]
    streetlights: list[CivicDeviceLocationConfig]
    water_tanks: list[CivicDeviceLocationConfig]


class VerticalsConfig(BaseModel):
    energy: EnergyVerticalConfig
    industrial: IndustrialVerticalConfig
    civic: CivicVerticalConfig


class Phase3FactoryProfileConfig(BaseModel):
    name: str
    machine_type: str
    load_scale: float
    noise_scale: float
    failure_rate: float


class Phase3IndustrialConfig(BaseModel):
    samples_per_factory: int
    global_test_ratio: float
    client_val_ratio: float
    max_rul_hours: float
    late_warning_alpha: float
    early_warning_beta: float
    factories: dict[str, Phase3FactoryProfileConfig]


class Phase3CivicClusterConfig(BaseModel):
    name: str
    demand_scale: float


class Phase3WebsterConfig(BaseModel):
    cycle_seconds: float
    lost_time_s: float
    min_green_s: float
    max_green_s: float
    fixed_ns_green_s: float
    saturation_flow_veh_per_hr: float
    sim_hours: int


class Phase3StreetlightConfig(BaseModel):
    dimmed_power_ratio: float
    low_traffic_threshold_veh_per_lane: float
    night_hours: list[int]
    corridor_count: int


class Phase3WaterPumpConfig(BaseModel):
    peak_tariff_hours: list[int]
    peak_tariff_inr_per_kwh: float
    offpeak_tariff_inr_per_kwh: float
    pump_power_kw: float
    pump_flow_lpm: float
    min_tank_pct: float
    max_tank_pct: float
    initial_tank_pct: float


class Phase3CivicConfig(BaseModel):
    horizon_minutes: int
    samples_per_cluster: int
    global_test_ratio: float
    client_val_ratio: float
    clusters: dict[str, Phase3CivicClusterConfig]
    webster: Phase3WebsterConfig
    streetlight: Phase3StreetlightConfig
    water_pump: Phase3WaterPumpConfig


class Phase3EnergyConfig(BaseModel):
    feeder_count: int
    top_k_fractions: list[float]
    forecast_epochs: int


class Phase3Config(BaseModel):
    output_path: str
    seeds: list[int]
    fl_rounds: int
    local_epochs: int
    batch_size: int
    lr: float
    regression_dp_sigma: float
    regression_clip_norm_C: float
    industrial: Phase3IndustrialConfig
    civic: Phase3CivicConfig
    energy: Phase3EnergyConfig


class Phase4Config(BaseModel):
    grpc_host: str
    ports_by_vertical: dict[str, int]
    default_rounds: int
    local_epochs: int
    batch_size: int
    lr: float
    min_fit_clients: int
    min_available_clients: int
    round_db_path: str
    round_json_dir: str
    live_models_dir: str
    round_metrics_topic_template: str
    model_available_topic_template: str
    default_straggler_delay_s: float
    default_dropout_prob: float
    min_local_samples: int


class Phase5TlsConfig(BaseModel):
    enabled: bool
    certs_dir: str
    ca_cert: str
    server_cert: str
    server_key: str
    client_certs_dir: str
    tls_mqtt_port: int


class Phase5SecAggConfig(BaseModel):
    enabled: bool
    mask_scale: float
    dropout_policy: str


class Phase5SigningConfig(BaseModel):
    keys_dir: str
    tokens_dir: str
    jwt_secret_file: str
    token_ttl_hours: int


class Phase5AclConfig(BaseModel):
    mosquitto_acl_path: str


class Phase5AuditConfig(BaseModel):
    path: str


class Phase5PrivacyLedgerConfig(BaseModel):
    pause_on_budget_exceeded: bool
    budget_thresholds: dict[str, float]


class Phase5AttackDemoConfig(BaseModel):
    output_path: str
    seed: int
    inversion_steps: int
    inversion_lr: float
    mia_samples_per_split: int


class Phase5Config(BaseModel):
    tls: Phase5TlsConfig
    secure_aggregation: Phase5SecAggConfig
    signing: Phase5SigningConfig
    acl: Phase5AclConfig
    audit_log: Phase5AuditConfig
    privacy_ledger: Phase5PrivacyLedgerConfig
    attack_demo: Phase5AttackDemoConfig


class SeededUserConfig(BaseModel):
    username: str
    password: str
    role: str
    allowed_verticals: list[str]
    allowed_nodes: list[str]


class Phase6AuthConfig(BaseModel):
    jwt_secret_file: str
    token_ttl_hours: int
    seeded_users: list[SeededUserConfig]


class Phase6DecisionsConfig(BaseModel):
    auto_execute_low_risk: bool
    energy_theft_score_threshold: float
    energy_high_priority_threshold: float
    industrial_anomaly_threshold: float
    industrial_rul_warning_hours: float
    civic_congestion_threshold: float
    civic_low_traffic_threshold: float
    civic_low_tank_threshold_pct: float
    default_actuator_duration_s: float
    dim_light_ratio: float
    webster_ns_green_ratio: float
    pump_boost_inflow_mult: float


class Phase6KpiConfig(BaseModel):
    raw_reading_bytes_est: int
    downtime_avoided_min_per_action: float
    signal_delay_reduction_pct_per_plan: float
    streetlight_energy_saved_kwh_per_action: float
    pump_energy_saved_kwh_per_action: float
    industrial_energy_saved_kwh_per_stop: float


class Phase6Config(BaseModel):
    db_path: str
    openapi_path: str
    postman_collection_path: str
    httpie_script_path: str
    auth: Phase6AuthConfig
    decisions: Phase6DecisionsConfig
    kpi: Phase6KpiConfig


class PlatformConfig(BaseModel):
    platform: PlatformMetaConfig
    ports: PortsConfig
    mqtt: MqttConfig
    edge: EdgeConfig
    differential_privacy: DifferentialPrivacyConfig
    verticals: VerticalsConfig
    phase3: Phase3Config
    phase4: Phase4Config
    phase5: Phase5Config
    phase6: Phase6Config
    raw: dict[str, Any] = Field(default_factory=dict, exclude=True)


def load_platform_config(config_path: str | Path | None = None) -> PlatformConfig:
    """Load and validate config/platform.yaml."""
    env_path = os.environ.get("URJASETU_CONFIG")
    resolved = Path(config_path or env_path or DEFAULT_CONFIG_PATH)
    data = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    return PlatformConfig(**data, raw=data)


@lru_cache(maxsize=4)
def get_cached_config(config_path: str | None = None) -> PlatformConfig:
    """Cached accessor for platform configuration."""
    return load_platform_config(config_path)
