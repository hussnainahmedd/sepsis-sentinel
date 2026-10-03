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
