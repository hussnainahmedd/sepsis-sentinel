import { useNavigate } from "react-router-dom";
import type { Patient } from "../types/contracts";
import { sortPatients } from "../stores/clinicalStore";
import { fmtAgo, fmtVital, RISK_META } from "../utils/format";
import { RiskBadge, TrendIndicator } from "./ui";
import { cn } from "../utils/cn";

const UNIT_ORDER = ["ICU", "Emergency", "Medical Ward"] as const;

const UNIT_TITLES: Record<string, string> = {
  ICU: "ICU — Intensive Care",
  Emergency: "Emergency (ER)",
  "Medical Ward": "Medical Ward",
};

/** One patient, one clear card — bed, risk, vitals, trend. Click to open. */
export function PatientCard({
  patient, simTime,
}: {
  patient: Patient;
  simTime: string | null;
}) {
  const navigate = useNavigate();
  const p = patient;
  const v = p.vitals;
  const meta = RISK_META[p.risk_level];
  return (
    <button
      onClick={() => navigate(`/patients/${p.display_id}`)}
      className={cn(
        "panel panel-hover relative overflow-hidden p-4 text-left",
        p.risk_level === "CRITICAL" && "border-critical/40",
      )}
    >
      {/* risk accent bar */}
      <span
        className="absolute inset-y-0 left-0 w-1"
        style={{ background: meta.color }}
        aria-hidden
      />
      <div className="flex items-start justify-between gap-2 pl-1.5">
        <div>
          <p className="text-[16px] font-bold leading-tight text-fog-100">{p.bed}</p>
          <p className="mt-0.5 text-[11.5px] text-fog-500">
            {p.display_id} · {p.age_group} {p.sex}
          </p>
        </div>
        <RiskBadge level={p.risk_level} />
      </div>

      <div className="mt-3 flex items-end justify-between pl-1.5">
        <p className="tnum font-display text-[32px] font-bold leading-none" style={{ color: meta.color }}>
          {Math.round(p.risk)}
          <span className="text-[15px] font-semibold text-fog-500">%</span>
        </p>
        <TrendIndicator direction={p.trend_direction} delta={p.risk_trend} />
      </div>
      <p className="mt-1 pl-1.5 text-[11px] text-fog-500">sepsis risk</p>

      {v?.data_quality === "MISSING" ? (
        <p className="mt-3 rounded-lg bg-ink-800 px-3 py-2.5 text-[12px] font-medium text-moderate">
          Data unavailable — sensor feed interrupted
        </p>
      ) : (
        <div className="tnum mt-3 grid grid-cols-4 gap-1.5">
          {[
            ["HR", `${fmtVital(v?.heart_rate)}`, "/min"],
            ["RR", `${fmtVital(v?.respiratory_rate)}`, "/min"],
            ["SpO₂", `${fmtVital(v?.spo2)}`, "%"],
            ["Temp", `${fmtVital(v?.temperature, 1)}`, "°C"],
          ].map(([label, val, unit]) => (
            <span key={label} className="rounded-lg bg-ink-800 px-1 py-2 text-center">
              <span className="block text-[13.5px] font-semibold text-fog-100">
                {val}
                <span className="text-[9.5px] font-medium text-fog-500"> {unit}</span>
              </span>
              <span className="block text-[9.5px] font-semibold uppercase tracking-wide text-fog-500">
                {label}
              </span>
            </span>
          ))}
        </div>
      )}

      <p className="mt-3 pl-1.5 text-[11px] text-fog-500">
        BP {fmtVital(v?.systolic_bp)}/{fmtVital(v?.diastolic_bp)} mmHg · Updated {fmtAgo(p.last_update, simTime)}
      </p>
    </button>
  );
}

/** Patients separated by unit — ICU, Emergency, Medical Ward — each its own block of cards. */
export function GroupedPatientCards({
  patients, simTime,
}: {
  patients: Patient[];
  simTime: string | null;
}) {
  const groups = UNIT_ORDER.map((unit) => ({
    unit,
    items: sortPatients(patients.filter((p) => p.unit === unit)),
  })).filter((g) => g.items.length > 0);

  return (
    <div className="space-y-5">
      {groups.map(({ unit, items }) => {
        const crit = items.filter((p) => p.risk_level === "CRITICAL").length;
        const high = items.filter((p) => p.risk_level === "HIGH").length;
        return (
          <section key={unit}>
            <div className="mb-2.5 flex flex-wrap items-center gap-2 px-0.5">
              <h3 className="font-display text-[15px] font-bold text-fog-100">
                {UNIT_TITLES[unit] ?? unit}
              </h3>
              <span className="rounded-full bg-ink-750 px-2 py-0.5 text-[11px] font-semibold text-fog-300">
                {items.length} patients
              </span>
              {crit > 0 && (
                <span className="rounded-full bg-critical/10 px-2 py-0.5 text-[11px] font-semibold text-critical">
                  {crit} critical
                </span>
              )}
              {high > 0 && (
                <span className="rounded-full bg-high/10 px-2 py-0.5 text-[11px] font-semibold text-high">
                  {high} high
                </span>
              )}
            </div>
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {items.map((p) => (
                <PatientCard key={p.display_id} patient={p} simTime={simTime} />
              ))}
            </div>
          </section>
        );
      })}
    </div>
  );
}
