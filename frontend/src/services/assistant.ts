import type { ClinicalAlert, Patient } from "../types/contracts";
import { fmtVital, RECOMMENDED_ACTION } from "../utils/format";

/**
 * Clinical Assistant — question answering over the LIVE patient board.
 *
 * Today this runs on the live simulated patient context plus the
 * DEMO-RISK-v1 engine output that already flows through the store.
 * It is deliberately deterministic: every number below is read from the
 * current patient/alert state, never invented.
 *
 * The frozen SEPSIS-SENTINEL-V1 model (XGBoost, trained on the PhysioNet
 * Computing in Cardiology Challenge 2019 dataset) is integrated alongside
 * DEMO-RISK-v1 and can score hourly in parallel mode. Production default
 * remains DEMO-RISK-v1 — V1 cutover has not occurred. Until then this service
 * answers from the live board and DEMO-RISK-v1 and must never claim to be
 * the trained model.
 */

export interface AssistantContext {
  patients: Patient[];
  alerts: ClinicalAlert[];
  simTime: string | null;
}

export interface AssistantReply {
  text: string;
  /** When the answer is about one patient, offer a link to their page. */
  patientId?: string;
}

const RANK = { CRITICAL: 0, HIGH: 1, MODERATE: 2, LOW: 3 } as const;

function byRisk(list: Patient[]): Patient[] {
  return [...list].sort(
    (a, b) => RANK[a.risk_level] - RANK[b.risk_level] || b.risk - a.risk,
  );
}

function vitalsLine(p: Patient): string {
  const v = p.vitals;
  if (!v || v.data_quality === "MISSING")
    return "Vitals unavailable right now — sensor feed interrupted.";
  return (
    `HR ${fmtVital(v.heart_rate)}/min · RR ${fmtVital(v.respiratory_rate)}/min · ` +
    `BP ${fmtVital(v.systolic_bp)}/${fmtVital(v.diastolic_bp)} mmHg · ` +
    `SpO₂ ${fmtVital(v.spo2)}% · Temp ${fmtVital(v.temperature, 1)}°C · ` +
    `MAP ${fmtVital(v.mean_arterial_pressure)} mmHg`
  );
}

function trendText(p: Patient): string {
  const d = p.risk_trend;
  if (p.trend_direction === "rapidly_rising")
    return `rising rapidly (${d > 0 ? "+" : ""}${Math.round(d)} points in 30 min)`;
  if (Math.abs(d) < 2) return "stable over the last 30 min";
  return d > 0
    ? `rising (+${Math.round(d)} points in 30 min)`
    : `falling (${Math.round(d)} points in 30 min)`;
}

/** Contributor delta with FP-safe display: +0.10000000000000142 → "+0.1".
 *  One decimal is the clinically informative precision for 30-min deltas;
 *  the sign is preserved, and -0 is normalised to 0. */
export function fmtDelta(d: number): string {
  const rounded = Math.round(d * 10) / 10;
  const v = Object.is(rounded, -0) ? 0 : rounded;
  return `${v > 0 ? "+" : ""}${v.toFixed(1)}`;
}

export function patientBrief(p: Patient): string {
  const lines: string[] = [
    `${p.bed} · ${p.display_id} (${p.unit}, ${p.age_group} ${p.sex})`,
    `Sepsis risk ${Math.round(p.risk)}% — ${p.risk_level}, ${trendText(p)}.`,
    vitalsLine(p),
  ];
  if (p.labs.length) {
    lines.push(
      "Latest labs: " +
        p.labs
          .map((l) => `${l.name} ${l.value} ${l.unit}${l.flag !== "normal" ? ` (${l.flag})` : ""}`)
          .join(" · "),
    );
  }
  if (p.contributors.length) {
    lines.push(
      "Main drivers: " +
        [...p.contributors]
          .sort((a, b) => b.contribution - a.contribution)
          .slice(0, 3)
          .map((c) => `${c.label} (${Math.round(c.contribution * 100)}%)`)
          .join(", ") +
        ".",
    );
  }
  if (p.risk_level === "HIGH" || p.risk_level === "CRITICAL")
    lines.push(RECOMMENDED_ACTION);
  return lines.join("\n");
}

function whyBrief(p: Patient): string {
  if (!p.contributors.length)
    return `${p.bed} · ${p.display_id} is at ${Math.round(p.risk)}% (${p.risk_level}). No dominant driver stands out in the current window — the pattern is broadly stable.`;
  const drivers = [...p.contributors]
    .sort((a, b) => b.contribution - a.contribution)
    .slice(0, 4)
    .map(
      (c) =>
        `• ${c.label}: ${c.value === null ? "—" : `${c.value}${c.unit ? ` ${c.unit}` : ""}`}` +
        `${c.delta !== null && c.delta !== 0 ? ` (${fmtDelta(c.delta)} in 30 min)` : ""} — ${Math.round(c.contribution * 100)}% of the current score`,
    )
    .join("\n");
  return (
    `${p.bed} · ${p.display_id} — risk ${Math.round(p.risk)}% (${p.risk_level}), ${trendText(p)}.\n` +
    `Why the score moved, per the risk engine:\n${drivers}\n` +
    (p.risk_level === "HIGH" || p.risk_level === "CRITICAL" ? RECOMMENDED_ACTION : "")
  ).trim();
}

function findPatient(q: string, patients: Patient[]): Patient | undefined {
  const idMatch = q.match(/p[-\s]?(\d{3,5})/i);
  if (idMatch) {
    const hit = patients.find(
      (p) => p.display_id.toUpperCase() === `P-${idMatch[1]}`,
    );
    if (hit) return hit;
  }
  const bedMatch = q.match(/(icu|er|ward|w)[-\s]?(\d{1,3})/i);
  if (bedMatch) {
    const prefix = bedMatch[1].toLowerCase() === "w" ? "ward" : bedMatch[1].toLowerCase();
    const num = bedMatch[2].padStart(2, "0");
    const target = `${prefix}-${num}`;
    const hit = patients.find(
      (p) => p.bed.replace(/\s/g, "").toLowerCase() === target,
    );
    if (hit) return hit;
  }
  return undefined;
}

function unitPatients(q: string, patients: Patient[]): Patient[] | null {
  if (/\bicu\b|intensive/.test(q)) return patients.filter((p) => p.unit === "ICU");
  if (/emergency|\ber\b/.test(q)) return patients.filter((p) => p.unit === "Emergency");
  if (/ward/.test(q)) return patients.filter((p) => p.unit === "Medical Ward");
  return null;
}

export function answerClinicalQuestion(
  raw: string,
  ctx: AssistantContext,
): AssistantReply {
  const q = ` ${raw.toLowerCase()} `;
  const { patients, alerts } = ctx;

  if (!patients.length)
    return {
      text: "The live patient board is still loading — give it a moment, then ask me again.",
    };

  const patient = findPatient(raw, patients);

  // "why" about a specific patient → explainability answer
  if (patient && (/why|driver|reason|explain|cause/.test(q)))
    return { text: whyBrief(patient), patientId: patient.display_id };

  // specific patient by ID or bed
  if (patient) return { text: patientBrief(patient), patientId: patient.display_id };

  // alerts
  if (/alert/.test(q)) {
    const open = alerts.filter((a) => a.status === "NEW");
    if (!open.length)
      return { text: "No unacknowledged alerts right now. The board is quiet." };
    return {
      text:
        `${open.length} unacknowledged alert${open.length > 1 ? "s" : ""}, most recent first:\n` +
        open
          .slice(0, 6)
          .map(
            (a) =>
              `• ${a.bed} · ${a.patient_id} — ${a.trigger_reason} (risk ${Math.round(a.risk_probability)}%, ${a.severity})`,
          )
          .join("\n"),
    };
  }

  // a unit / ward round
  const unit = unitPatients(q, patients);
  if (unit) {
    const sorted = byRisk(unit);
    return {
      text:
        `${sorted[0]?.unit ?? "Unit"} round — ${sorted.length} patients, highest risk first:\n` +
        sorted
          .map(
            (p) =>
              `• ${p.bed} · ${p.display_id} — ${Math.round(p.risk)}% ${p.risk_level} · HR ${fmtVital(p.vitals?.heart_rate ?? null)} · RR ${fmtVital(p.vitals?.respiratory_rate ?? null)} · SpO₂ ${fmtVital(p.vitals?.spo2 ?? null)}%`,
          )
          .join("\n"),
    };
  }

  // who needs attention / critical list
  if (/critical|highest|worst|attention|deteriorat|sickest|priority/.test(q)) {
    const focus = byRisk(patients).filter(
      (p) => p.risk_level === "CRITICAL" || p.risk_level === "HIGH",
    );
    if (!focus.length)
      return {
        text: "Nobody is in the HIGH or CRITICAL band right now — the highest-risk patient is still the one to watch, and I can brief you on any bed.",
      };
    return {
      text:
        `${focus.length} patient${focus.length > 1 ? "s" : ""} in the HIGH/CRITICAL band:\n` +
        focus
          .map(
            (p) =>
              `• ${p.bed} · ${p.display_id} — ${Math.round(p.risk)}% ${p.risk_level}, ${trendText(p)} · HR ${fmtVital(p.vitals?.heart_rate ?? null)} · SpO₂ ${fmtVital(p.vitals?.spo2 ?? null)}%`,
          )
          .join("\n") +
        "\nAsk me about any bed (e.g. \"ICU-07\") for the full brief and drivers.",
    };
  }

  // census / how many
  if (/how many|census|summary|overview|status of|board/.test(q)) {
    const counts = { CRITICAL: 0, HIGH: 0, MODERATE: 0, LOW: 0 } as Record<string, number>;
    for (const p of patients) counts[p.risk_level] += 1;
    const top = byRisk(patients)[0];
    return {
      text:
        `${patients.length} patients monitored: ${counts.CRITICAL} critical, ${counts.HIGH} high, ` +
        `${counts.MODERATE} moderate, ${counts.LOW} low. ` +
        (top
          ? `Highest risk right now: ${top.bed} · ${top.display_id} at ${Math.round(top.risk)}% (${top.risk_level}).`
          : ""),
    };
  }

  // fallback — still useful: top-risk snapshot + how to ask.
  // The example patient/bed come from the live board, never hardcoded.
  const top3 = byRisk(patients).slice(0, 3);
  const example = top3[0];
  const askHint = example
    ? `I can answer from the live board — try a bed ("${example.bed}"), a patient ("${example.display_id}"), ` +
      `a unit round ("${example.unit} patients"), "who is critical?" or "any new alerts?".\n`
    : `I can answer from the live board — try a bed, a patient ID, ` +
      `a unit round ("ICU patients"), "who is critical?" or "any new alerts?".\n`;
  return {
    text:
      askHint +
      "Highest risk right now:\n" +
      (top3.length > 0
        ? top3
            .map((p) => `• ${p.bed} · ${p.display_id} — ${Math.round(p.risk)}% ${p.risk_level}`)
            .join("\n")
        : "No patients on the board right now."),
  };
}
