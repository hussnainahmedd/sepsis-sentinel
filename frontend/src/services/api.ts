import type {
  Analytics, ClinicalAlert, DashboardSummary, Observation, Patient,
  RiskPoint, SimStatus, SystemStatus, TimelineEvent,
} from "../types/contracts";

const BASE = import.meta.env.VITE_API_URL ?? "";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) throw new Error(`API ${res.status}: ${path}`);
  return res.json() as Promise<T>;
}

export const api = {
  patients: () => req<Patient[]>("/api/v1/patients"),
  patient: (id: string) => req<Patient>(`/api/v1/patients/${id}`),
  observations: (id: string, hours: number, type?: string) =>
    req<Observation[]>(`/api/v1/patients/${id}/observations?hours=${hours}${type ? `&measurement_type=${type}` : ""}`),
  riskHistory: (id: string, hours: number) =>
    req<RiskPoint[]>(`/api/v1/patients/${id}/risk-history?hours=${hours}`),
  timeline: (id: string) => req<TimelineEvent[]>(`/api/v1/patients/${id}/timeline`),
  alerts: (status?: string) =>
    req<ClinicalAlert[]>(`/api/v1/alerts${status ? `?status=${status}` : ""}`),
  acknowledge: (id: number, actor = "Demo Clinician") =>
    req<ClinicalAlert>(`/api/v1/alerts/${id}/acknowledge`, {
      method: "POST", body: JSON.stringify({ actor }),
    }),
  escalate: (id: number, actor = "Demo Clinician") =>
    req<ClinicalAlert>(`/api/v1/alerts/${id}/escalate`, {
      method: "POST", body: JSON.stringify({ actor }),
    }),
  summary: () => req<DashboardSummary>("/api/v1/dashboard/summary"),
  analytics: () => req<Analytics>("/api/v1/analytics"),
  systemStatus: () => req<SystemStatus>("/api/v1/system/status"),
  simStatus: () => req<SimStatus>("/api/v1/simulation/status"),
  simStart: () => req<SimStatus>("/api/v1/simulation/start", { method: "POST" }),
  simPause: () => req<SimStatus>("/api/v1/simulation/pause", { method: "POST" }),
  simResume: () => req<SimStatus>("/api/v1/simulation/resume", { method: "POST" }),
  simReset: () => req<SimStatus>("/api/v1/simulation/reset", { method: "POST" }),
  demoStart: () => req<SimStatus>("/api/v1/simulation/demo/start", { method: "POST" }),
  demoStop: () => req<SimStatus>("/api/v1/simulation/demo/stop", { method: "POST" }),
  deteriorate: (id: string) =>
    req(`/api/v1/simulation/deteriorate/${id}`, { method: "POST" }),
};
