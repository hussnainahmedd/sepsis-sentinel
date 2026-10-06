import type { ClinicalAlert, V1Attention, V1RiskState } from "../types/contracts";
import {
  fmtCalibrated,
  fmtClock,
  fmtRawScore,
  isV1Alert,
  V1_ELEVATED_WHY,
  V1_POLICY_WHY,
  V1_PROTOTYPE_NOTE,
  V1_STATE_META,
  v1StateOf,
} from "../utils/format";
import { cn } from "../utils/cn";

/** Compact V1 status indicator for cards, tables and lists.
 *  Attention comes from the locked policy state — never from percentages.
 *  The raw decision score is never shown here. */
export function V1Badge({
  v1,
  className,
}: {
  v1: V1RiskState | null | undefined;
  className?: string;
}) {
  const attention: V1Attention = v1StateOf(v1);
  const meta = V1_STATE_META[attention];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-[11px] font-semibold tracking-wide",
        attention === "awaiting" && "border border-dashed border-line",
        className,
      )}
      style={{ color: meta.color, background: meta.bg }}
      title={
        v1
          ? `SEPSIS SENTINEL V1 · calibrated estimate ${fmtCalibrated(v1.calibrated_probability)} · clinical hour ${v1.clinical_hour}`
          : "No V1 hourly assessment yet"
      }
    >
      <span className="h-1.5 w-1.5 rounded-full" style={{ background: meta.color }} />
      {meta.short}
    </span>
  );
}

/** "Why?" for V1 — policy state only. No SHAP, no DEMO heuristic
 *  contributors are ever presented as V1 model explanations. */
function V1Why({ v1, attention }: { v1: V1RiskState; attention: V1Attention }) {
  if (attention === "persistent") {
    return (
      <p className="text-[13px] leading-relaxed text-fog-300">
        {V1_POLICY_WHY}{" "}
        <span className="text-fog-500">
          (hourly raw scores at/above the {v1.threshold.toFixed(2)} decision threshold,
          {v1.consecutive_positive_hours} in a row).
        </span>
      </p>
    );
  }
  if (attention === "elevated") {
    return <p className="text-[13px] leading-relaxed text-fog-300">{V1_ELEVATED_WHY}</p>;
  }
  return (
    <p className="text-[13px] leading-relaxed text-fog-400">
      Latest hourly model score is below the frozen V1 decision threshold.
    </p>
  );
}

/** Detailed V1 section for the patient detail page (§16 hierarchy):
 *  status → calibrated estimate → persistence → clinical hour →
 *  technical model details → prototype note. */
export function V1Panel({ v1 }: { v1: V1RiskState | null | undefined }) {
  const attention = v1StateOf(v1);
  const meta = V1_STATE_META[attention];

  return (
    <section className="panel p-5" aria-label="Sepsis Sentinel V1">
      <div className="flex items-baseline justify-between">
        <h2 className="font-display text-[15px] font-semibold text-fog-100">
          Sepsis Sentinel V1
        </h2>
        <span className="rounded-md bg-ink-800 px-2 py-0.5 font-mono text-[11px] text-fog-400">
          {v1?.model_version ?? "SEPSIS-SENTINEL-V1"}
        </span>
      </div>

      {attention === "awaiting" || !v1 ? (
        <p className="mt-3 text-[13px] text-fog-400">
          Awaiting hourly V1 assessment — the model scores once per clinical
          hour. Missing data is never shown as 0% risk.
        </p>
      ) : (
        <div className="mt-3 space-y-3">
          <div className="flex items-center gap-2">
            <span
              className="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[12.5px] font-semibold"
              style={{ color: meta.color, background: meta.bg }}
            >
              <span className="h-2 w-2 rounded-full" style={{ background: meta.color }} />
              {meta.label}
            </span>
          </div>

          <div className="grid grid-cols-3 gap-2">
            <div className="rounded-lg bg-ink-800/70 px-3 py-2.5">
              <p className="text-[10.5px] font-medium uppercase tracking-wider text-fog-500">
                Calibrated risk estimate
              </p>
              <p className="tnum mt-0.5 text-[22px] font-bold text-fog-100">
                {fmtCalibrated(v1.calibrated_probability)}
              </p>
            </div>
            <div className="rounded-lg bg-ink-800/70 px-3 py-2.5">
              <p className="text-[10.5px] font-medium uppercase tracking-wider text-fog-500">
                Persistence
              </p>
              <p className="tnum mt-0.5 text-[22px] font-bold text-fog-100">
                {Math.min(v1.consecutive_positive_hours, 2)}
                <span className="text-[13px] font-medium text-fog-500"> of 2</span>
              </p>
              <p className="text-[10.5px] text-fog-500">hourly assessments</p>
            </div>
            <div className="rounded-lg bg-ink-800/70 px-3 py-2.5">
              <p className="text-[10.5px] font-medium uppercase tracking-wider text-fog-500">
                Clinical hour
              </p>
              <p className="tnum mt-0.5 text-[22px] font-bold text-fog-100">
                {v1.clinical_hour}
              </p>
              <p className="text-[10.5px] text-fog-500">{fmtClock(v1.clinical_timestamp, true)}</p>
            </div>
          </div>

          <V1Why v1={v1} attention={attention} />

          {attention === "persistent" && (
            <p className="text-[13px] font-medium text-fog-100">
              Clinical reassessment recommended.
            </p>
          )}

          <details className="rounded-lg border border-line/70 px-3 py-2">
            <summary className="cursor-pointer text-[12px] font-medium text-fog-400">
              Technical model details
            </summary>
            <dl className="tnum mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-[12.5px]">
              <dt className="text-fog-500">Raw model score</dt>
              <dd className="text-right font-medium text-fog-100">{fmtRawScore(v1.raw_score)}</dd>
              <dt className="text-fog-500">Decision threshold</dt>
              <dd className="text-right font-medium text-fog-100">{v1.threshold.toFixed(2)}</dd>
            </dl>
            <p className="mt-2 text-[11.5px] leading-relaxed text-fog-500">
              The raw score is a model decision signal, not a probability —
              it is never shown as a percentage.
            </p>
          </details>

          <p className="text-[11px] text-fog-500">{V1_PROTOTYPE_NOTE}.</p>
        </div>
      )}
    </section>
  );
}

/** V1 persistent alert presentation for the Alert Center (§18).
 *  Identified by trigger prefix; policy wording leads, generic HIGH
 *  severity is shown only as a workflow routing badge with a note. */
export function V1AlertHeader({ alert }: { alert: ClinicalAlert }) {
  if (!isV1Alert(alert)) return null;
  // risk_probability on a V1 alert is calibrated_probability × 100.
  const calibrated = alert.risk_probability / 100;
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <span className="rounded-md bg-ink-800 px-2 py-0.5 font-mono text-[11px] font-semibold text-fog-300">
          SEPSIS SENTINEL V1
        </span>
        <span
          className="inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-[11px] font-semibold"
          style={{ color: V1_STATE_META.persistent.color, background: V1_STATE_META.persistent.bg }}
        >
          <span className="h-1.5 w-1.5 rounded-full" style={{ background: V1_STATE_META.persistent.color }} />
          Persistent elevated risk
        </span>
      </div>
      <p className="text-[13px] leading-relaxed text-fog-300">
        Elevated sepsis-related deterioration risk detected across 2 consecutive
        hourly assessments. Clinical reassessment recommended.
      </p>
      <p className="tnum text-[13px] text-fog-400">
        Calibrated estimate {fmtCalibrated(calibrated)}
      </p>
      <p className="text-[11px] text-fog-500">
        {V1_PROTOTYPE_NOTE}. Severity badge reflects alert workflow routing,
        not a model-derived clinical severity classification.
      </p>
    </div>
  );
}
