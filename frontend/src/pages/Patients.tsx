import { useMemo, useState } from "react";
import { Search } from "lucide-react";
import { useClinicalStore, sortPatients } from "../stores/clinicalStore";
import type { RiskLevel } from "../types/contracts";
import { RISK_META } from "../utils/format";
import { EmptyState } from "../components/ui";
import { GroupedPatientCards } from "../components/PatientCards";
import { cn } from "../utils/cn";

const UNIT_FILTERS = ["All Units", "ICU", "Emergency", "Medical Ward"];
const LEVEL_FILTERS: Array<"ALL" | RiskLevel> = ["ALL", "CRITICAL", "HIGH", "MODERATE", "LOW"];

export default function Patients() {
  const patients = useClinicalStore((s) => s.patients);
  const simTime = useClinicalStore((s) => s.sim?.sim_time ?? null);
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
          Every monitored bed in the virtual hospital — one card per patient, separated by unit.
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
        <GroupedPatientCards patients={list} simTime={simTime} />
      )}
    </div>
  );
}
