export interface TrafficVideoMetadata {
  format: 'mp4';
  width: number;
  height: number;
  frame_rate: number;
  decoded_frames: number;
  duration_seconds: number;
}

export interface TrafficVideoSession {
  session_id: string;
  source_type: 'uploaded_video' | 'browser_camera' | 'rtsp';
  status: 'validating' | 'ready' | 'failed' | 'expired';
  processing_status: 'not_started' | 'queued' | 'processing' | 'stopping' | 'completed' | 'stopped' | 'failed';
  original_filename: string;
  created_at: string;
  updated_at: string | null;
  video_expires_at: string;
  metadata_expires_at: string;
  file_size_bytes: number;
  video_metadata: TrafficVideoMetadata | null;
  error_message: string | null;
  processing_error: string | null;
  camera_configuration: TrafficCameraConfiguration | null;
  message: string;
}

export interface TrafficPoint {
  x: number;
  y: number;
}

export interface TrafficCameraConfiguration {
  name: string;
  junction_name?: string;
  lanes: Array<{
    lane_id: string;
    label: string;
    polygon: TrafficPoint[];
  }>;
  counting_lines: Array<{
    line_id: string;
    start: TrafficPoint;
    end: TrafficPoint;
    positive_direction: 'inbound' | 'outbound';
  }>;
  meters_per_pixel: number | null;
  low_max_vehicles: number;
  moderate_max_vehicles: number;
  high_max_vehicles: number;
  low_occupancy_percent?: number;
  moderate_occupancy_percent?: number;
  high_occupancy_percent?: number;
  latitude: number | null;
  longitude: number | null;
  location_verified: boolean;
}

export interface TrafficVehicleTrack {
  track_id: number;
  vehicle_class: 'car' | 'motorcycle' | 'bus' | 'truck';
  confidence: number;
  bbox_xyxy: [number, number, number, number];
  direction: 'left' | 'right' | 'up' | 'down' | 'unknown';
  lane_id: string | null;
  stopped: boolean;
  speed_kmh: number | null;
}

export interface TrafficMetrics {
  session_id: string;
  timestamp: string;
  source_type: 'uploaded_video' | 'browser_camera' | 'rtsp';
  detections_this_frame: number;
  visible_tracks: number;
  active_tracked_vehicles?: number;
  unique_tracked_vehicles: number;
  vehicle_counts_by_class: Record<string, number>;
  visible_counts_by_class?: Record<string, number>;
  lane_counts: Record<string, number>;
  lane_direction_counts?: Record<string, Record<string, number>>;
  lane_occupancy_percent: Record<string, number>;
  lane_queue_lengths?: Record<string, number>;
  lane_congestion?: Record<string, string>;
  line_crossing_counts?: Record<string, number>;
  line_crossings_by_class?: Record<string, number>;
  line_crossings_by_line?: Record<string, Record<string, number>>;
  inbound_flow_per_minute: number | null;
  outbound_flow_per_minute: number | null;
  stopped_vehicles: number;
  queue_length_vehicles: number | null;
  average_speed_kmh: number | null;
  congestion: 'low' | 'moderate' | 'high' | 'severe' | 'unavailable' | 'insufficient_data';
  congestion_provisional?: boolean;
  congestion_basis: string;
  congestion_indicators?: Record<string, number | string>;
  tracks: TrafficVehicleTrack[];
  model_name: string;
  is_simulated: false;
}

export interface TrafficRecommendation {
  recommendation_id: string;
  session_id: string;
  rule_key: string;
  timestamp: string;
  reason: string;
  supporting_metric: Record<string, number | string>;
  severity: 'low' | 'medium' | 'moderate' | 'high' | 'severe' | 'critical';
  suggested_action: string;
  evidence_level: 'low' | 'medium' | 'high';
  status: 'open' | 'acknowledged' | 'pending' | 'approved' | 'rejected' | 'resolved';
  camera_name?: string;
  junction_name?: string;
  lane_id?: string | null;
  acknowledged_by?: string | null;
  decision_by?: string | null;
  decision_at?: string | null;
  decision_note?: string | null;
}

export interface TrafficForecastResponse {
  available: boolean;
  reason: string;
  model_version?: string;
  metric?: string;
  observations?: number;
  span_seconds?: number;
  minimum_observations?: number;
  minimum_span_seconds?: number;
  mae?: number;
  rmse?: number;
  horizon_seconds?: number;
  forecast?: Array<{
    timestamp: string;
    predicted_visible_tracks: number;
  }>;
}

export interface TrafficModelStatus {
  file_present: boolean;
  model_name: string;
  model_path: string;
  device: string;
  class_mapping: Record<number, string>;
}

export interface TrafficVideoMetadataResponse {
  session_id: string;
  video_metadata: TrafficVideoMetadata;
}
