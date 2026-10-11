import type {
  Analytics, ClinicalAlert, DashboardSummary, HealthStatus, Observation, Patient,
  ResetAccepted, ResetStatus, RiskPoint, SimStatus, SystemStatus, TimelineEvent,
} from "../types/contracts";
import { getDemoToken } from "./demoToken";

const BASE = import.meta.env.VITE_API_URL ?? "";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) throw new Error(`API ${res.status}: ${path}`);
  return res.json() as Promise<T>;
}

/** Error taxonomy for protected demo-control requests. Callers map these
 *  to user-facing messages via demoErrorMessage — never raw errors. */
export class DemoTokenRequiredError extends Error {
  constructor() {
    super("Demo access token required.");
    this.name = "DemoTokenRequiredError";
  }
}
export class DemoAccessDeniedError extends Error {
  constructor() {
    super("Demo access token was rejected.");
    this.name = "DemoAccessDeniedError";
  }
}
export class DemoRequestFailedError extends Error {
  constructor() {
    super("Demo action failed.");
    this.name = "DemoRequestFailedError";
  }
}
/** Backend returned 5xx: reachable, but the operation failed server-side. */
export class DemoServerError extends Error {
  constructor() {
    super("Backend failed to complete the action.");
    this.name = "DemoServerError";
  }
}
/** Backend returned 409: a reset is already running. Not a failure —
 *  callers should track the in-progress reset instead of retrying. */
export class DemoResetConflictError extends Error {
  constructor() {
    super("A reset is already in progress.");
    this.name = "DemoResetConflictError";
  }
}
/** A background reset finished in the failed state (sanitized message). */
export class DemoResetFailedError extends Error {
  constructor(message: string) {
    super(message || "The reset failed.");
    this.name = "DemoResetFailedError";
  }
}

/** Centralized protected-request mechanism for demo-control endpoints.
 *  Reads the token from sessionStorage and sends it as X-Demo-Token.
 *  Never sends a request without a token, and never attaches the header
 *  to ordinary read-only requests. */
async function protectedReq<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getDemoToken();
  if (!token) throw new DemoTokenRequiredError();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...((init.headers as Record<string, string>) || {}),
    "X-Demo-Token": token, // last: callers cannot override or drop auth
  };
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { ...init, headers });
  } catch {
    throw new DemoRequestFailedError();
  }
  if (res.status === 401 || res.status === 403) throw new DemoAccessDeniedError();
  if (res.status === 409) throw new DemoResetConflictError();
  if (res.status >= 500) throw new DemoServerError();
  if (!res.ok) throw new DemoRequestFailedError();
  return res.json() as Promise<T>;
}

/** User-facing message for a protected-action outcome. Never exposes stack
 *  traces, response bodies, or security details. */
export function demoErrorMessage(err: unknown): string {
  if (err instanceof DemoTokenRequiredError)
    return "Demo access token required. Enter it in System → Demo Access to use demo controls.";
  if (err instanceof DemoAccessDeniedError)
    return "Demo access token was rejected. Check the token in System → Demo Access.";
  if (err instanceof DemoServerError)
    return "The backend failed to complete the action. Check the server logs and try again.";
  if (err instanceof DemoResetConflictError)
    return "A reset is already in progress. Tracking its progress below.";
  if (err instanceof DemoResetFailedError) return err.message;
  return "Demo action failed. Check the backend connection and try again.";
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
    protectedReq<ClinicalAlert>(`/api/v1/alerts/${id}/acknowledge`, {
      method: "POST", body: JSON.stringify({ actor }),
    }),
  escalate: (id: number, actor = "Demo Clinician") =>
    protectedReq<ClinicalAlert>(`/api/v1/alerts/${id}/escalate`, {
      method: "POST", body: JSON.stringify({ actor }),
    }),
  summary: () => req<DashboardSummary>("/api/v1/dashboard/summary"),
  analytics: (signal?: AbortSignal) => req<Analytics>("/api/v1/analytics", { signal }),
  systemStatus: () => req<SystemStatus>("/api/v1/system/status"),
  /** Phase 4 Stage 3A: backend health incl. perf_diagnostics flag. */
  health: () => req<HealthStatus>("/api/v1/health"),
  simStatus: () => req<SimStatus>("/api/v1/simulation/status"),
  simStart: () => req<SimStatus>("/api/v1/simulation/start", { method: "POST" }),
  simPause: () => req<SimStatus>("/api/v1/simulation/pause", { method: "POST" }),
  simResume: () => req<SimStatus>("/api/v1/simulation/resume", { method: "POST" }),
  simReset: () => protectedReq<ResetAccepted>("/api/v1/simulation/reset", { method: "POST" }),
  demoStart: () => protectedReq<ResetAccepted>("/api/v1/simulation/demo/start", { method: "POST" }),
  demoStop: () => req<SimStatus>("/api/v1/simulation/demo/stop", { method: "POST" }),
  /** Observable reset lifecycle for polling after a 202. Read-only. */
  resetStatus: () => req<ResetStatus>("/api/v1/simulation/reset/status"),
  deteriorate: (id: string) =>
    protectedReq(`/api/v1/simulation/deteriorate/${id}`, { method: "POST" }),
};
