export function fmtClock(iso: string | null | undefined, seconds = false): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleTimeString("en-GB", {
    hour: "2-digit", minute: "2-digit", ...(seconds ? { second: "2-digit" } : {}),
  });
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return `${d.toLocaleDateString("en-GB", { day: "2-digit", month: "short" })} ${fmtClock(iso)}`;
}

/** Minutes between two ISO timestamps (b - a). */
export function minutesBetween(a: string, b: string): number {
  return (new Date(b).getTime() - new Date(a).getTime()) / 60000;
}

export function fmtAgo(iso: string | null | undefined, nowIso: string | null | undefined): string {
  if (!iso || !nowIso) return "";
  const mins = Math.max(0, Math.round(minutesBetween(iso, nowIso)));
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const h = Math.floor(mins / 60);
  return `${h}h ${mins % 60}m ago`;
}

export function fmtVital(v: number | null | undefined, digits = 0): string {
  if (v === null || v === undefined) return "—";
  return digits ? v.toFixed(digits) : `${Math.round(v)}`;
}

export const RISK_META = {
  LOW: { label: "LOW", color: "#17875a", bg: "rgba(30,158,106,0.10)" },
  MODERATE: { label: "MODERATE", color: "#b45309", bg: "rgba(217,119,6,0.12)" },
  HIGH: { label: "HIGH", color: "#bc4c08", bg: "rgba(217,108,27,0.12)" },
  CRITICAL: { label: "CRITICAL", color: "#c22e22", bg: "rgba(207,53,39,0.10)" },
} as const;

export const RECOMMENDED_ACTION =
  "Pattern associated with elevated risk of sepsis-related deterioration. " +
  "Immediate clinical reassessment recommended.";

export const DISCLAIMER =
  "This system provides clinical decision support and does not replace physician diagnosis.";

/* ------------------------------------------------------------------ */
/* SEPSIS SENTINEL V1 — safe risk communication (Stage 3).              */
/*                                                                     */
/* Two model outputs, never conflated:                                 */
/*  - raw_score: XGBoost binary:logistic decision score (0..1).        */
/*    Displayed ONLY as a technical score, NEVER as a percentage.      */
/*  - calibrated_probability: frozen Platt output (0..1), shown as a   */
/*    cautious "calibrated risk estimate", never as a diagnosis.       */
/* Attention state comes from the locked policy (consecutive hourly    */
/* positives), never from arbitrary percentage bands.                  */
/* ------------------------------------------------------------------ */

import type { ClinicalAlert, V1Attention, V1RiskState } from "../types/contracts";

/** Calibrated model estimate as a cautious percentage: 0.032322… → "3.2%". */
export function fmtCalibrated(p: number | null | undefined): string {
  if (p === null || p === undefined || Number.isNaN(p)) return "—";
  return `${(p * 100).toFixed(1)}%`;
}

/** Raw decision score as a technical value: 0.6 → "0.6000". NEVER a %. */
export function fmtRawScore(r: number | null | undefined): string {
  if (r === null || r === undefined || Number.isNaN(r)) return "—";
  return r.toFixed(4);
}

/** Derive the attention state from the locked V1 policy state. */
export function v1StateOf(v1: V1RiskState | null | undefined): V1Attention {
  if (!v1) return "awaiting";
  if (v1.persistent_alert_state) return "persistent";
  if (v1.elevated_state) return "elevated";
  return "normal";
}

export const V1_STATE_META: Record<
  V1Attention,
  { label: string; short: string; color: string; bg: string }
> = {
  persistent: {
    label: "Persistent elevated risk",
    short: "Persistent",
    color: "#bc4c08",
    bg: "rgba(217,108,27,0.12)",
  },
  elevated: {
    label: "Elevated — 1 of 2 hourly assessments",
    short: "Elevated",
    color: "#b45309",
    bg: "rgba(217,119,6,0.10)",
  },
  normal: {
    label: "Normal V1 signal",
    short: "Normal",
    color: "#5b6b62",
    bg: "rgba(120,135,128,0.10)",
  },
  awaiting: {
    label: "Awaiting hourly V1 assessment",
    short: "Awaiting assessment",
    color: "#7a8791",
    bg: "rgba(122,135,145,0.10)",
  },
};

/** V1 persistent alerts are distinguishable by their trigger prefix. */
export function isV1Alert(alert: Pick<ClinicalAlert, "trigger_reason">): boolean {
  return alert.trigger_reason.startsWith("V1_PERSISTENT_RISK");
}

/** Human-readable alert labels. Raw trigger codes stay in API data;
 *  UI displays these labels. Unknown codes fall back to the raw reason. */
const ALERT_LABELS: Array<[RegExp, string]> = [
  [/^V1_PERSISTENT_RISK/, "Persistent elevated risk (research model)"],
  [/^V1_ELEVATED_RISK/, "Elevated risk (research model)"],
  [/^RISK_SPIKE/, "Rapid operational risk increase"],
  [/^HIGH_RISK/, "High operational risk"],
  [/^DETERIORATION/, "Patient deterioration"],
];

export function alertLabel(triggerReason: string): string {
  for (const [pattern, label] of ALERT_LABELS) {
    if (pattern.test(triggerReason)) {
      // Preserve numeric details after the code prefix (e.g. "+16 points in 30m")
      const detail = triggerReason.replace(pattern, "").replace(/^[:\s]+/, "").trim();
      return detail ? `${label} — ${detail}` : label;
    }
  }
  return triggerReason; // safe fallback: show raw reason
}

/** Explains where an alert's severity comes from. */
export function alertSeveritySource(alert: Pick<ClinicalAlert, "trigger_reason" | "severity">): string {
  if (isV1Alert(alert)) {
    return "Severity from V1 persistence policy (2 consecutive hourly assessments above threshold). " +
      "The V1 calibrated probability is a research estimate, not the severity driver.";
  }
  return "Severity from DEMO-RISK-v1 operational score. " +
    "Independent of the V1 research model.";
}

export const V1_PROTOTYPE_NOTE = "Research Prototype — Not for Clinical Use";

export const V1_POLICY_WHY =
  "Model score exceeded the frozen V1 decision threshold during 2 consecutive hourly assessments.";

export const V1_ELEVATED_WHY =
  "Model score exceeded the frozen V1 decision threshold in the latest hourly assessment (1 of 2 required for a persistent alert).";
