import {
  BrainCircuit, GitBranch, ListChecks, Scale, ShieldAlert, Sparkles,
} from "lucide-react";

const FEATURES = [
  ["Current value", "The latest reading for each vital sign"],
  ["Delta (30 min)", "Change versus half an hour ago"],
  ["Rate of change", "Least-squares slope over the trailing hour, per vital"],
  ["Rolling window", "Mean, minimum, maximum and spread over the trailing hour"],
  ["Sustained abnormality", "How long multiple systems have been abnormal together"],
  ["Cross-system involvement", "How many physiological systems are deviating at once"],
];

const ROADMAP = [
  "Train a supervised model (logistic regression → gradient boosting) on a retrospective, labelled cohort through the ml/ pipeline",
  "Calibrate probabilities and select operating thresholds with clinicians",
  "Add SHAP-based explanations for the trained model — never presented as the demo engine's arithmetic",
  "Silent-mode prospective evaluation before any alert is shown to a care team",
  "External validation across sites, then regulatory review as software-as-a-medical-device",
];

export default function Research() {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="font-display text-[22px] font-bold tracking-tight text-fog-100">Research</h1>
        <p className="max-w-2xl text-[13px] leading-relaxed text-fog-400">
          What the engine is, what it is not, and what honest evaluation still requires.
        </p>
      </div>

      <section className="panel border-clinical-500/25 p-4" aria-label="Research disclosure">
        <p className="text-[12.5px] leading-relaxed text-fog-300">
          <span className="font-semibold text-fog-100">Research prototype.</span>{" "}
          Sepsis Sentinel runs against a simulated hospital — every patient, vital
          sign and alert on this board is synthetic. It is not a medical device
          and not for clinical use. Model behaviour described here reflects
          research evaluation of a prototype, not prospective validation in a
          real hospital.
        </p>
      </section>

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <section className="panel p-5">
          <div className="flex items-center gap-2">
            <BrainCircuit size={16} className="text-clinical-400" />
            <h2 className="font-display text-[15px] font-semibold text-fog-100">Model Architecture</h2>
          </div>
          <ol className="mt-4 space-y-3">
            {[
              ["Temporal feature engineering", "Each observation set becomes a feature vector describing level, direction and persistence — trajectory, not snapshots."],
              ["DEMO RISK ENGINE (DEMO-RISK-v1)", "A deterministic, fully transparent scoring function over normalised physiological deviations and adverse trends. Chosen for the prototype because every point of risk can be explained and defended."],
              ["Risk classification", "Backend thresholds (25 / 50 / 80) map probability to LOW / MODERATE / HIGH / CRITICAL. The frontend never classifies."],
              ["Trained-model adapter", "A clean RiskModel interface lets a future trained model replace the demo engine without touching the pipeline, API or UI."],
            ].map(([title, body], i) => (
              <li key={title} className="flex gap-3">
                <span className="tnum flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-ink-750 text-xs font-semibold text-clinical-400">
                  {i + 1}
                </span>
                <span>
                  <span className="block text-[13.5px] font-medium text-fog-100">{title}</span>
                  <span className="block text-[12.5px] leading-relaxed text-fog-400">{body}</span>
                </span>
              </li>
            ))}
          </ol>
        </section>

        <section className="panel p-5">
          <div className="flex items-center gap-2">
            <ListChecks size={16} className="text-clinical-400" />
            <h2 className="font-display text-[15px] font-semibold text-fog-100">Input Features</h2>
          </div>
          <ul className="mt-4 divide-y divide-line/60">
            {FEATURES.map(([name, desc]) => (
              <li key={name} className="flex items-baseline justify-between gap-4 py-2">
                <span className="text-[13px] font-medium text-fog-100">{name}</span>
                <span className="text-right text-xs text-fog-400">{desc}</span>
              </li>
            ))}
          </ul>
          <p className="mt-4 text-xs leading-relaxed text-fog-500">
            Inputs: heart rate, respiratory rate, systolic/diastolic blood pressure and MAP,
            oxygen saturation, temperature — with WBC, lactate, creatinine and platelets
            tracked as laboratory context. Data quality flags (missing / invalid / delayed)
            are first-class: bad readings are excluded from scoring, never silently filled in.
          </p>
        </section>
      </div>

      <section className="panel border-moderate/30 p-5">
        <div className="flex items-center gap-2">
          <Scale size={16} className="text-moderate" />
          <h2 className="font-display text-[15px] font-semibold text-fog-100">Evaluation Status</h2>
          <span className="rounded-md bg-moderate/10 px-2 py-0.5 text-[11px] font-semibold text-moderate">
            EVALUATION PENDING
          </span>
        </div>
        <p className="mt-3 max-w-3xl text-[13px] leading-relaxed text-fog-300">
          No sensitivity, specificity or AUROC is claimed for this system, because none has
          been measured. The demo engine's behaviour is verified by calibration tests (stable
          physiology stays LOW, the deterioration trajectory crosses HIGH into CRITICAL,
          transient spikes do not alarm) — that is behavioural verification of a simulation,
          not clinical validation. Measuring real performance requires a labelled
          retrospective dataset and a pre-registered evaluation protocol; both are future work.
        </p>
      </section>

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <section className="panel p-5">
          <div className="flex items-center gap-2">
            <ShieldAlert size={16} className="text-clinical-400" />
            <h2 className="font-display text-[15px] font-semibold text-fog-100">Limitations</h2>
          </div>
          <ul className="mt-3 list-disc space-y-1.5 pl-5 text-[13px] leading-relaxed text-fog-400">
            <li>Deterministic demo engine — not trained or calibrated on patient outcomes.</li>
            <li>Simulated physiology is smoother and cleaner than real bedside data.</li>
            <li>Thresholds are prototype values, not clinical standards.</li>
            <li>No access to notes, medications, comorbidities or clinician judgement.</li>
            <li>Not a medical device. Not for clinical use. Supports — never replaces — physician diagnosis.</li>
          </ul>
        </section>

        <section className="panel p-5">
          <div className="flex items-center gap-2">
            <Sparkles size={16} className="text-clinical-400" />
            <h2 className="font-display text-[15px] font-semibold text-fog-100">Evaluation Roadmap</h2>
          </div>
          <ul className="mt-3 space-y-2">
            {ROADMAP.map((step, i) => (
              <li key={step} className="flex gap-2.5 text-[13px] leading-relaxed text-fog-400">
                <GitBranch size={13} className="mt-1 shrink-0 text-fog-500" />
                <span><span className="font-medium text-fog-300">Phase {i + 1}.</span> {step}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
