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
  LOW: { label: "LOW", color: "#34d399", bg: "rgba(52,211,153,0.10)" },
  MODERATE: { label: "MODERATE", color: "#fbbf24", bg: "rgba(251,191,36,0.10)" },
  HIGH: { label: "HIGH", color: "#fb923c", bg: "rgba(251,146,60,0.12)" },
  CRITICAL: { label: "CRITICAL", color: "#f87171", bg: "rgba(248,113,113,0.12)" },
} as const;

export const RECOMMENDED_ACTION =
  "Pattern associated with elevated risk of sepsis-related deterioration. " +
  "Immediate clinical reassessment recommended.";

export const DISCLAIMER =
  "This system provides clinical decision support and does not replace physician diagnosis.";
