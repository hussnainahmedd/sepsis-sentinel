import { Scale } from "lucide-react";

/**
 * Concise explainer distinguishing the two risk scores shown on the patient
 * detail page. Compact by design — lives in the sidebar above the V1 panel.
 * All wording is descriptive; no values, thresholds or classifications here.
 */
export function DualRiskNote() {
  return (
    <section className="panel p-5" aria-label="Understanding the two risk scores">
      <div className="flex items-center gap-2">
        <Scale size={14} className="shrink-0 text-fog-400" />
        <h2 className="font-display text-[13.5px] font-semibold text-fog-100">
          Two scores, two jobs
        </h2>
      </div>
      <dl className="mt-3 space-y-2.5 text-[12.5px] leading-relaxed">
        <div>
          <dt className="font-mono text-[11px] font-semibold tracking-wide text-fog-200">
            DEMO-RISK-v1
          </dt>
          <dd className="mt-0.5 text-fog-400">
            Simulated operational risk score (0–100). Drives the triage
            presentation on this board — badges, trajectory and alerts.
          </dd>
        </div>
        <div>
          <dt className="font-mono text-[11px] font-semibold tracking-wide text-fog-200">
            SEPSIS-SENTINEL-V1
          </dt>
          <dd className="mt-0.5 text-fog-400">
            Frozen XGBoost research model. Independent hourly assessment with
            calibrated estimates and policy states — its percentages do not
            set operational alert severity.
          </dd>
        </div>
      </dl>
      <p className="mt-3 border-t border-line/60 pt-2.5 text-[11.5px] leading-relaxed text-fog-500">
        Both are prototype instruments for a simulated hospital — neither is
        clinically validated.
      </p>
    </section>
  );
}
