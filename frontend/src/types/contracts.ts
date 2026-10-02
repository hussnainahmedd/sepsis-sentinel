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
}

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
