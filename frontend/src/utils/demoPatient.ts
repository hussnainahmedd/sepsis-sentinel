import type { Patient } from "../types/contracts";

/** Operational risk rank for showcase selection — mirrors the assistant's
 *  byRisk ordering so every surface picks the same representative patient. */
const RISK_RANK = { CRITICAL: 0, HIGH: 1, MODERATE: 2, LOW: 3 } as const;

/** Patients currently on the simulated board. Discharged patients are
 *  removed from the store, so this is a guard for transitional states. */
export function activePatients(patients: Patient[]): Patient[] {
  return patients.filter((p) => p.status === "MONITORING");
}

/**
 * Deterministic showcase-patient selection for demo controls and example
 * references. Picks the highest operational-risk active patient; ties break
 * by lowest display_id so the choice is stable across renders and reseeds.
 * Returns null when no active patient exists — callers must render a
 * meaningful fallback instead of inventing a patient.
 *
 * This replaces hardcoded "P-1047" references: P-1047 is the backend's
 * deterministic showcase patient, but turnover can discharge it, so UI
 * must never assume it exists.
 */
export function selectShowcasePatient(patients: Patient[]): Patient | null {
  const active = activePatients(patients);
  if (active.length === 0) return null;
  return [...active].sort(
    (a, b) =>
      RISK_RANK[a.risk_level] - RISK_RANK[b.risk_level] ||
      b.risk - a.risk ||
      (a.display_id < b.display_id ? -1 : a.display_id > b.display_id ? 1 : 0),
  )[0];
}

/**
 * True only when the patient's own trend data shows deterioration.
 * Used to gate "deteriorating" language — never describe a patient as
 * deteriorating unless their trend supports it.
 */
export function isDeteriorating(p: Patient): boolean {
  return p.trend_direction === "rising" || p.trend_direction === "rapidly_rising";
}
