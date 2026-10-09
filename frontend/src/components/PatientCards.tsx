import { useNavigate } from "react-router-dom";
import type { Patient } from "../types/contracts";
import { sortPatients } from "../stores/clinicalStore";
import { fmtAgo, fmtVital, RISK_META } from "../utils/format";
import { RiskBadge, TrendIndicator } from "./ui";
import { V1Badge } from "./V1Status";
import { cn } from "../utils/cn";

const UNIT_ORDER = ["ICU", "Emergency", "Medical Ward"] as const;

const UNIT_TITLES: Record<string, string> = {
  ICU: "ICU — Intensive Care",
  Emergency: "Emergency (ER)",
  "Medical Ward": "Medical Ward",
};

/** Display-only plausibility bands for gentle vital highlighting. */
function abnormal(type: string, v: number | null): boolean {
  if (v === null) return false;
  switch (type) {
    case "hr": return v > 100 || v < 55;
    case "rr": return v > 20 || v < 10;
    case "spo2": return v < 95;
    case "temp": return v > 37.6 || v < 36;
    default: return false;
  }
}

function VitalTile({
  label, value, unit, bad,
}: {
  label: string;
  value: string;
  unit: string;
  bad?: boolean;
}) {
  return (
    <div className="min-w-0 rounded-xl border border-line/80 bg-ink-800 px-2 py-2.5 text-center">
      <p
        className={cn(
          "tnum whitespace-nowrap text-[15px] font-bold leading-none",
          bad ? "text-high" : "text-fog-100",
        )}
      >
        {value}
        <span className="ml-0.5 text-[9.5px] font-semibold text-fog-500">{unit}</span>
      </p>
      <p className="mt-1.5 truncate text-[9.5px] font-bold uppercase tracking-[0.08em] text-fog-500">
        {label}
      </p>
    </div>
  );
}

/** One patient, one unmistakable card — identity first, then risk, then vitals. */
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
  const missing = v?.data_quality === "MISSING";

  return (
    <button
      onClick={() => navigate(`/patients/${p.display_id}`)}
      className={cn(
        "group relative overflow-hidden rounded-2xl border bg-white text-left",
        "shadow-[0_1px_3px_rgba(29,43,33,0.06),0_10px_28px_rgba(29,43,33,0.05)]",
        "transition-all duration-200 hover:-translate-y-0.5 hover:shadow-[0_2px_4px_rgba(29,43,33,0.07),0_16px_36px_rgba(29,43,33,0.09)]",
        p.risk_level === "CRITICAL" ? "border-critical/45" : "border-line",
      )}
    >
      {/* risk colour band across the top — the card's identity at a glance */}
      <span className="block h-1.5 w-full" style={{ background: meta.color }} aria-hidden />

      <div className="p-5">
        {/* identity header */}
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="truncate text-[19px] font-bold leading-none tracking-tight text-fog-100">
              {p.bed}
            </p>
            <p className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11.5px] text-fog-500">
              <span className="whitespace-nowrap rounded-md bg-ink-750 px-1.5 py-0.5 font-semibold text-fog-300">
                {p.display_id}
              </span>
              <span className="whitespace-nowrap">{p.age_group} · {p.sex}</span>
            </p>
          </div>
          <RiskBadge level={p.risk_level} />
        </div>

        {/* risk block */}
        <div
          className="mt-4 flex items-end justify-between rounded-xl px-3.5 py-3"
          style={{ background: meta.bg }}
        >
          <div>
            <p className="tnum font-display text-[34px] font-bold leading-none" style={{ color: meta.color }}>
              {Math.round(p.risk)}
              <span className="text-[16px] font-semibold">%</span>
            </p>
            <p className="mt-1 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-fog-500">
              Sepsis risk
            </p>
          </div>
          <TrendIndicator direction={p.trend_direction} delta={p.risk_trend} />
        </div>

        {/* vitals — each reading in its own tile */}
        {missing ? (
          <p className="mt-4 rounded-xl border border-line/80 bg-ink-800 px-3.5 py-3 text-[12.5px] font-medium text-moderate">
            Data unavailable — sensor feed interrupted
          </p>
        ) : (
          <div className="mt-4 grid grid-cols-4 gap-2">
            <VitalTile label="Heart rate" value={fmtVital(v?.heart_rate ?? null)} unit="/min" bad={abnormal("hr", v?.heart_rate ?? null)} />
            <VitalTile label="Resp rate" value={fmtVital(v?.respiratory_rate ?? null)} unit="/min" bad={abnormal("rr", v?.respiratory_rate ?? null)} />
            <VitalTile label="SpO₂" value={fmtVital(v?.spo2 ?? null)} unit="%" bad={abnormal("spo2", v?.spo2 ?? null)} />
            <VitalTile label="Temp" value={fmtVital(v?.temperature ?? null, 1)} unit="°C" bad={abnormal("temp", v?.temperature ?? null)} />
          </div>
        )}

        {/* footer strip */}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t border-line/80 pt-3 text-[11.5px] text-fog-500">
          <span className="tnum whitespace-nowrap font-medium text-fog-300">
            BP {fmtVital(v?.systolic_bp ?? null)}/{fmtVital(v?.diastolic_bp ?? null)} mmHg
            {v?.mean_arterial_pressure != null && ` · MAP ${fmtVital(v.mean_arterial_pressure)}`}
          </span>
          <span className="whitespace-nowrap">Updated {fmtAgo(p.last_update, simTime)}</span>
        </div>
        {/* V1 hourly model state — compact, policy-derived */}
        <div className="mt-2.5 flex items-center justify-between">
          <span className="font-mono text-[10px] uppercase tracking-wider text-fog-500">
            Sentinel V1
          </span>
          <V1Badge v1={p.v1} />
        </div>
      </div>
    </button>
  );
}

/** Patients separated by unit — each unit is its own calm panel of clearly divided cards. */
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
    <div className="space-y-6">
      {groups.map(({ unit, items }) => {
        const crit = items.filter((p) => p.risk_level === "CRITICAL").length;
        const high = items.filter((p) => p.risk_level === "HIGH").length;
        return (
          <section
            key={unit}
            className="rounded-2xl border border-line bg-white/55 p-4 sm:p-5"
          >
            <div className="mb-4 flex flex-wrap items-center gap-2">
              <h3 className="font-display text-[16px] font-bold text-fog-100">
                {UNIT_TITLES[unit] ?? unit}
              </h3>
              <span className="rounded-full bg-ink-750 px-2.5 py-0.5 text-[11px] font-semibold text-fog-300">
                {items.length} patients
              </span>
              {crit > 0 && (
                <span className="rounded-full bg-critical/10 px-2.5 py-0.5 text-[11px] font-semibold text-critical">
                  {crit} critical
                </span>
              )}
              {high > 0 && (
                <span className="rounded-full bg-high/10 px-2.5 py-0.5 text-[11px] font-semibold text-high">
                  {high} high
                </span>
              )}
            </div>
            <div className="grid gap-5 sm:grid-cols-2 2xl:grid-cols-3">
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
