export type Vertical = 'energy' | 'industrial' | 'civic';

export type UserRole =
  | 'industry_operator'
  | 'utility_admin'
  | 'civic_authority'
  | 'auditor'
  | 'platform_admin';

export interface AuthSession {
  accessToken: string;
  username: string;
  role: UserRole;
  allowedVerticals: string[];
  allowedNodes: string[];
  isReplayMode: boolean;
  selectedVertical: Vertical | 'all';
}

export interface EdgeHeartbeat {
  node_id: string;
  vertical: Vertical;
  ts: string;
  cpu_percent: number;
  memory_mb: number;
  memory_budget_mb: number;
  cpus_budget: number;
  resource_profile: string;
  inference_latency_p50_ms: number;
  inference_latency_p95_ms: number;
  queue_depth: number;
  industrial_observation_count?: number;
  model_version: string;
  inference_status?: 'available' | 'unavailable';
  last_fl_round: number;
  status: 'online' | 'offline_buffered';
  local_alerts_count: number;
  is_simulated: boolean;
}

export interface EdgeDeviceStatus {
  vertical: Vertical;
  node_id: string;
  device_id: string;
  ts: string;
  anomaly_score: number;
  alert_triggered: boolean;
  severity: 'normal' | 'warning' | 'critical';
  health_score: number;
  inference_latency_ms: number;
  quality_status: string;
  alert_reason: string | null;
  is_simulated: boolean;
}

export interface PlatformAlert {
  idempotency_key: string;
  vertical: Vertical;
  node_id: string;
  device_id: string;
  ts: string;
  anomaly_score: number;
  severity: 'normal' | 'warning' | 'critical';
  health_score: number;
  inference_latency_ms: number;
  quality_status: string;
  alert_reason: string | null;
  is_simulated: boolean;
}

export interface ContributingFeature {
  feature: string;
  value: number;
  contribution: number;
}

export interface PlatformDecision {
  decision_id: string;
  vertical: Vertical;
  node_id: string;
  device_id: string;
  action_type: string;
  title: string;
  description: string;
  confidence: number;
  contributing_features: ContributingFeature[];
  expected_benefit: string;
  risk_level: 'low' | 'high';
  status: 'proposed' | 'approved' | 'rejected' | 'executed';
  requires_approval: boolean;
  proposed_by: string;
  reviewed_by: string | null;
  executed_by: string | null;
  created_at: string;
  updated_at: string;
  executed_at: string | null;
  case_id: string | null;
  actuator_command: {
    command_id: string;
    decision_id?: string | null;
    vertical: Vertical;
    node_id: string;
    device_id: string;
    command_type: string;
    params: Record<string, unknown>;
    duration_s: number;
  };
  kpi_impact: Record<string, number>;
  is_simulated: boolean;
}

export interface ImpactKpiSummary {
  is_simulated: boolean;
  edge_outputs_ingested: number;
  alerts_triggered: number;
  decisions_proposed: number;
  decisions_executed: number;
  actuator_commands_dispatched: number;
  delay_reduction_pct: number;
  downtime_avoided_min: number;
  energy_saved_kwh: number;
  mean_detection_latency_ms: number;
  raw_bytes_kept_local: number;
  derived_bytes_transmitted: number;
  raw_bytes_not_transmitted: number;
}

export interface PrivacyLedgerVertical {
  rounds_completed: number;
  epsilon_spent: number;
  budget_threshold: number;
  budget_alert: boolean;
  paused: boolean;
}

export interface AuditVerifyResult {
  valid: boolean;
  entries_checked: number;
  broken_at_index: number | null;
  reason: string;
}

export interface AuditEntry {
  index: number;
  ts: string;
  actor: string;
  action: string;
  fl_round: number;
  checksum: string;
  prev_hash: string;
  entry_hash: string;
  details?: Record<string, unknown>;
}

export interface AttackRegimeMetrics {
  gradient_inversion: {
    diurnal_shape_correlation: number;
    l2_reconstruction_error: number;
    mse: number;
  };
  membership_inference: {
    mia_roc_auc: number;
    mia_advantage: number;
    mean_member_loss: number;
    mean_nonmember_loss: number;
  };
}

export interface AttackResultsPayload {
  metadata: {
    generated_at: string;
    is_simulated: boolean;
    seed: number;
    dp_clip_norm_C: number;
    dp_sigma: number;
    secagg_mask_scale: number;
    note: string;
  };
  regimes: Record<string, AttackRegimeMetrics>;
}

export interface IndustrialMachineTwin {
  node_id: string;
  factory_name: string;
  device_id: string;
  machine_type: 'motor' | 'cnc' | 'pump';
  vibration_rms: number;
  temperature_c: number;
  motor_current_a: number;
  rpm: number;
  rul_hours: number;
  health_score: number;
  vibration_trend: number[];
  temperature_trend: number[];
  status: 'healthy' | 'degrading' | 'critical' | 'stopped';
}

export interface CivicJunctionSnapshot {
  device_id: string;
  name: string;
  lat: number;
  lon: number;
  vehicles_per_lane: number;
  queue_length: number;
  avg_speed_kmph: number;
  current_ns_split_pct: number;
  recommended_ns_split_pct: number;
  fixed_delay_s: number;
  adaptive_delay_s: number;
  status: 'optimal' | 'congested' | 'incident';
}
