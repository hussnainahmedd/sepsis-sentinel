/* TypeScript mirrors of backend/app/schemas/contracts.py.
   Risk levels are decided by the backend; the UI only renders them. */

export type RiskLevel = "LOW" | "MODERATE" | "HIGH" | "CRITICAL";

export interface Contributor {
  key: string;
  label: string;
  direction: "up" | "down" | "stable";
  value: number | null;
  unit: string;
  delta: number | null;
  contribution: number; // 0..1
  severity: "high" | "moderate" | "contributing";
}

export interface Vitals {
  heart_rate: number | null;
  respiratory_rate: number | null;
  systolic_bp: number | null;
  diastolic_bp: number | null;
  mean_arterial_pressure: number | null;
  spo2: number | null;
  temperature: number | null;
  measured_at: string | null;
  data_quality?: "VALID" | "DEGRADED" | "MISSING";
}

export interface Lab {
  name: string;
  value: number;
  unit: string;
  measured_at: string;
  flag: "normal" | "high" | "low";
}

export interface Patient {
  display_id: string;
  bed: string;
  unit: string;
  age_group: string;
  sex: string;
  scenario: string;
  status: string;
  vitals: Vitals | null;
  labs: Lab[];
  risk: number; // 0..100
  risk_level: RiskLevel;
  risk_trend: number; // points over last 30 clinical minutes
  trend_direction: "rising" | "falling" | "stable" | "rapidly_rising";
  contributors: Contributor[];
  last_update: string | null;
  model_version: string;
  /** Latest frozen SEPSIS-SENTINEL-V1 hourly state. Null/absent until the
   *  patient has a scored clinical hour — never 0% risk. Additive: the
   *  existing DEMO fields above are unchanged. */
  v1?: V1RiskState | null;
}

/** Mirror of backend V1RiskStateOut. raw_score is the XGBoost
 *  binary:logistic decision score (0..1) — NOT a probability.
 *  calibrated_probability is the frozen Platt output (0..1).
 *  The locked threshold (0.60) applies to raw_score only. */
export interface V1RiskState {
  model_version: string;
  clinical_hour: number;
  clinical_timestamp: string;
  raw_score: number;
  calibrated_probability: number;
  threshold_positive: boolean;
  consecutive_positive_hours: number;
  elevated_state: boolean;
  persistent_alert_state: boolean;
  threshold: number;
}

/** Attention state derived from the locked V1 policy — never from
 *  arbitrary percentage bands. */
export type V1Attention = "persistent" | "elevated" | "normal" | "awaiting";

export interface Observation {
  timestamp: string;
  measurement_type: string;
  value: number | null;
  unit: string;
  source: string;
  quality: "VALID" | "MISSING" | "INVALID" | "DELAYED";
}

export interface RiskPoint {
  timestamp: string;
  risk_probability: number;
  risk_level: RiskLevel;
}

export type AlertStatus = "NEW" | "ACKNOWLEDGED" | "ESCALATED" | "RESOLVED";

export interface ClinicalAlert {
  id: number;
  patient_id: string;
  bed: string;
  unit: string;
  severity: "MODERATE" | "HIGH" | "CRITICAL";
  risk_probability: number;
  previous_risk: number;
  trigger_reason: string;
  contributors: Contributor[];
  status: AlertStatus;
  created_at: string;
  acknowledged_at: string | null;
  acknowledged_by: string | null;
  escalated_at: string | null;
  resolved_at: string | null;
  notification_routes: string[];
}

export interface DashboardSummary {
  total_patients: number;
  by_level: Record<RiskLevel, number>;
  active_alerts: number;
  new_alerts: number;
  stream_status: "LIVE" | "PAUSED" | "OFFLINE";
  sim_time: string | null;
  demo_mode: boolean;
  data_label: string;
}

export interface SimStatus {
  status: "RUNNING" | "PAUSED";
  mode: "STANDARD" | "EVENT_DEMO";
  speed_multiplier: number; // clinical minutes per real second
  sim_time: string | null;
  session_started_at: string | null;
  patient_count: number;
  /** Reset lifecycle: idle|running|completed|failed (absent on old builds). */
  reset_state?: string;
}

/** POST /simulation/reset and /simulation/demo/start return 202 with this. */
export interface ResetAccepted {
  accepted: boolean;
  state: "running";
}

/** GET /simulation/reset/status — observable reset lifecycle. */
export interface ResetStatus {
  state: "idle" | "running" | "completed" | "failed";
  started_at: string | null;
  finished_at: string | null;
  duration_s: number | null;
  /** Sanitized failure reason; never a traceback. */
  error: string | null;
  /** Reset stage while running (absent on old builds). "backfill" is the
   *  72-pass reseed that includes the V1 hourly inference. */
  stage?: "wait-for-clinical-pass" | "wipe" | "backfill" | "audit" | null;
  /** Backfill progress while running (absent on old builds). */
  pass_completed?: number;
  pass_total?: number;
}

export interface TimelineEvent {
  timestamp: string;
  kind: string;
  title: string;
  detail: string;
  severity: string;
}

export interface Analytics {
  by_level: Record<RiskLevel, number>;
  alerts_over_time: { timestamp: string; count: number }[];
  top_risers: {
    patient_id: string; bed: string; unit: string; delta: number;
    risk: number; level: RiskLevel; direction: string;
  }[];
  unit_comparison: {
    unit: string; patients: number; avg_risk: number;
    by_level: Record<RiskLevel, number>;
  }[];
  recent_events: TimelineEvent[];
}

export interface SystemStatus {
  services: { name: string; status: string; detail: string }[];
  simulation: SimStatus;
  recent_audit: { timestamp: string; event_type: string; actor: string; metadata: Record<string, unknown> }[];
  prototype_label: string;
  data_label: string;
}

export interface WsEvent {
  type: string;
  timestamp: string;
  patient_id: string | null;
  payload: Record<string, unknown>;
}

/** Backend health response (GET /api/v1/health). */
export interface HealthStatus {
  status: string;
  database: string;
  simulation: string;
  websocket_clients: number;
  prototype: string;
  risk_model_mode: string;
  /** Phase 4 Stage 3A: true when the backend emits perf.update events. */
  perf_diagnostics: boolean;
}

/** Per-pass performance record from a perf.update WS event payload.
 *  All durations in milliseconds. sql_ms is database *interaction* time
 *  (server + network + driver), not isolated PostgreSQL execution time.
 *  Phase durations overlap sql_ms and pass_ms — do not sum them. */
export interface PerfPassMetrics {
  ok: boolean;
  pass_ms: number;
  pass_start_interval_ms: number;
  sql_count: number;
  sql_ms: number;
  /** First statement of the pass; includes connection checkout (NullPool). */
  first_sql_ms: number;
  /** Previous pass's WebSocket broadcast time (null when unavailable). */
  ws_publish_ms: number | null;
  phases: Record<string, number>;
}

/** Stage 3 (V2 camera channel): one active camera alert, as produced
 *  by the backend NEWS2 / sepsis / cardiac / trend rules over
 *  CAMERA_OCR readings. Deliberately carries NO disease probability. */
export interface CameraAlertTrigger {
  field: string;
  current: number;
  previous: number | null;
  threshold: string;
  detail: string;
}

export interface CameraAlert {
  id: string;
  patient_id: string;
  camera_source: string;
  kind: "news2" | "sepsis" | "cardiac" | "trend";
  level: 1 | 2 | 3;
  level_label: string;
  title: string;
  recommendation: string;
  triggers: CameraAlertTrigger[];
  news2: {
    total: number;
    complete: boolean;
    basis: string;
    per_parameter: Record<string, number>;
    missing: string[];
  } | null;
  snapshot: Record<string, number>;
  status: "ACTIVE" | "ACKNOWLEDGED" | "SILENCED";
  raised_at: string;
  updated_at: string;
  acknowledged_by: string | null;
  silenced_by: string | null;
  channel: "CAMERA_OCR";
}

/** Latest camera-channel state for one patient (status endpoint /
 *  camera.reading WS event payload). */
export interface CameraReading {
  patient_id: string;
  channel: "LIVE" | "STALE" | "OFFLINE" | "STANDBY";
  monitoring?: string;
  note?: string;
  camera_source?: string;
  layout?: string | null;
  freshness?: string;
  values: Record<string, number>;
  field_status?: Record<string, string>;
  news2?: CameraAlert["news2"];
  received_at_real?: string;
  age_seconds?: number;
}

/** Manual monitoring control state (persisted server-side in the
 *  simulation_sessions table; survives backend restarts). STANDBY
 *  means the backend generates NO observations, predictions or
 *  camera alerts — it is never a synonym for "patient is normal". */
export interface MonitoringState {
  state: "RUNNING" | "STANDBY";
  session_id: number | null;
  last_started_at: string | null;
  last_stopped_at: string | null;
  source: string;
  worker_running: boolean;
  /** Total stored observations (all channels), server-counted. */
  observations_saved?: number;
  /** MONITORING_MAX_OBSERVATIONS on the server; 0/absent = no cap. */
  retention_max_observations?: number;
  /** Storage retention: newest N complete passes kept (Task 2).
   *  Null/absent = retention off. Distinct from the cap above. */
  retention_passes?: number | null;
  prototype: string;
}
