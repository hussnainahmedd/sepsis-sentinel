import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Search } from "lucide-react";
import { useClinicalStore, sortPatients } from "../stores/clinicalStore";
import type { RiskLevel } from "../types/contracts";
import { fmtAgo, fmtVital, RISK_META } from "../utils/format";
import { RiskBadge, TrendIndicator, EmptyState } from "../components/ui";
import { cn } from "../utils/cn";

const UNIT_FILTERS = ["All Units", "ICU", "Emergency", "Medical Ward"];
const LEVEL_FILTERS: Array<"ALL" | RiskLevel> = ["ALL", "CRITICAL", "HIGH", "MODERATE", "LOW"];

export default function Patients() {
  const patients = useClinicalStore((s) => s.patients);
  const simTime = useClinicalStore((s) => s.sim?.sim_time ?? null);
  const navigate = useNavigate();
  const [unit, setUnit] = useState("All Units");
  const [level, setLevel] = useState<(typeof LEVEL_FILTERS)[number]>("ALL");
  const [q, setQ] = useState("");

  const list = useMemo(() => {
    let out = Object.values(patients);
    if (unit !== "All Units") out = out.filter((p) => p.unit === unit);
    if (level !== "ALL") out = out.filter((p) => p.risk_level === level);
    const needle = q.trim().toLowerCase();
    if (needle) {
      out = out.filter(
        (p) =>
          p.display_id.toLowerCase().includes(needle) ||
          p.bed.toLowerCase().includes(needle),
      );
    }
    return sortPatients(out);
  }, [patients, unit, level, q]);

  return (
    <div className="space-y-4">
      <div>
        <h1 className="font-display text-[22px] font-bold tracking-tight text-fog-100">Patients</h1>
        <p className="text-[13px] text-fog-400">
          Every monitored bed in the virtual hospital, ranked by current risk.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="flex gap-1" role="tablist" aria-label="Filter by unit">
          {UNIT_FILTERS.map((u) => (
            <button key={u} onClick={() => setUnit(u)} aria-selected={unit === u} role="tab"
              className={cn("rounded-md px-2.5 py-1.5 text-xs font-medium",
                unit === u ? "bg-ink-750 text-fog-100" : "text-fog-400 hover:text-fog-100")}>
              {u}
            </button>
          ))}
        </div>
        <div className="flex gap-1" role="tablist" aria-label="Filter by risk level">
          {LEVEL_FILTERS.map((l) => (
            <button key={l} onClick={() => setLevel(l)} aria-selected={level === l} role="tab"
              className={cn("rounded-md px-2.5 py-1.5 text-xs font-medium",
                level === l ? "bg-ink-750 text-fog-100" : "text-fog-400 hover:text-fog-100")}>
              {l === "ALL" ? "All Levels" : RISK_META[l].label}
            </button>
          ))}
        </div>
        <div className="relative ml-auto w-full max-w-[220px]">
          <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-fog-500" />
          <input value={q} onChange={(e) => setQ(e.target.value)}
            placeholder="Filter by ID or bed…"
            className="w-full rounded-lg border border-line bg-ink-900 py-1.5 pl-8 pr-3 text-[13px] text-fog-100 placeholder:text-fog-500 focus:outline-none" />
        </div>
      </div>

      {list.length === 0 ? (
        <div className="panel">
          <EmptyState title="No patients match" detail="Try a different unit, level or search term." />
        </div>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
          {list.map((p) => {
            const v = p.vitals;
            return (
              <button key={p.display_id} onClick={() => navigate(`/patients/${p.display_id}`)}
                className="panel panel-hover p-4 text-left">
                <div className="flex items-start justify-between">
                  <div>
                    <p className="text-[15px] font-semibold text-fog-100">{p.bed}</p>
                    <p className="text-xs text-fog-500">
                      {p.display_id} · {p.unit} · {p.age_group} {p.sex}
                    </p>
                  </div>
                  <RiskBadge level={p.risk_level} />
                </div>
                <div className="mt-3 flex items-end justify-between">
                  <div>
                    <p className="tnum font-display text-[30px] font-bold leading-none"
                      style={{ color: RISK_META[p.risk_level].color }}>
                      {Math.round(p.risk)}
                      <span className="text-[15px] text-fog-500">%</span>
                    </p>
                    <p className="mt-1 text-[11px] text-fog-500">sepsis risk</p>
                  </div>
                  <TrendIndicator direction={p.trend_direction} delta={p.risk_trend} />
                </div>
                <div className="tnum mt-3 grid grid-cols-4 gap-1 border-t border-line pt-3 text-center">
                  {[
                    ["HR", fmtVital(v?.heart_rate)],
                    ["RR", fmtVital(v?.respiratory_rate)],
                    ["SpO₂", fmtVital(v?.spo2)],
                    ["Temp", fmtVital(v?.temperature, 1)],
                  ].map(([label, val]) => (
                    <span key={label}>
                      <span className="block text-[13px] font-medium text-fog-100">{val}</span>
                      <span className="block text-[10px] uppercase tracking-wide text-fog-500">{label}</span>
                    </span>
                  ))}
                </div>
                <p className="mt-2.5 text-[11px] text-fog-500">
                  Updated {fmtAgo(p.last_update, simTime)}
                  {v?.data_quality === "MISSING" && (
                    <span className="ml-2 font-medium text-moderate">· feed interrupted</span>
                  )}
                </p>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
