import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import type { Patient } from "../types/contracts";
import { fmtAgo, fmtVital, RISK_META } from "../utils/format";
import { RiskBadge, RiskMeter, TrendIndicator } from "./ui";
import { V1Badge } from "./V1Status";
import { cn } from "../utils/cn";

type SortKey = "risk" | "heart_rate" | "bed";

/** Display-only plausibility bands for subtle cell highlighting. */
function abnormal(type: string, v: number | null): boolean {
  if (v === null) return false;
  switch (type) {
    case "hr": return v > 100 || v < 55;
    case "rr": return v > 20 || v < 10;
    case "sbp": return v < 95 || v > 140;
    case "spo2": return v < 95;
    case "temp": return v > 37.6 || v < 36;
    default: return false;
  }
}

function Vital({ value, bad, digits = 0 }: { value: number | null; bad: boolean; digits?: number }) {
  return (
    <span className={cn("tnum text-[13.5px]", bad ? "font-semibold text-high" : "text-fog-100")}>
      {fmtVital(value, digits)}
    </span>
  );
}

export function PatientTable({
  patients, simTime,
}: {
  patients: Patient[];
  simTime: string | null;
}) {
  const navigate = useNavigate();
  const [sortKey, setSortKey] = useState<SortKey>("risk");
  const [dir, setDir] = useState<1 | -1>(-1);

  const rows = useMemo(() => {
    const sorted = [...patients];
    sorted.sort((a, b) => {
      const av = sortKey === "bed" ? a.bed : sortKey === "heart_rate" ? a.vitals?.heart_rate ?? -1 : a.risk;
      const bv = sortKey === "bed" ? b.bed : sortKey === "heart_rate" ? b.vitals?.heart_rate ?? -1 : b.risk;
      return (av < bv ? -1 : av > bv ? 1 : 0) * dir;
    });
    return sorted;
  }, [patients, sortKey, dir]);

  const header = (label: string, key?: SortKey, className?: string) => (
    <th className={cn("px-3 py-2.5 text-left text-[11px] font-semibold uppercase tracking-[0.07em] text-fog-500", className)}>
      {key ? (
        <button
          className="inline-flex items-center gap-1 hover:text-fog-300"
          onClick={() => {
            if (sortKey === key) setDir(dir === 1 ? -1 : 1);
            else { setSortKey(key); setDir(-1); }
          }}
          aria-label={`Sort by ${label}`}
        >
          {label}
          {sortKey === key ? (
            dir === -1 ? <ArrowDown size={12} /> : <ArrowUp size={12} />
          ) : (
            <ArrowUpDown size={12} className="opacity-50" />
          )}
        </button>
      ) : (
        label
      )}
    </th>
  );

  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[800px] border-collapse">
        <thead>
          <tr className="border-b border-line">
            {header("Patient", "bed")}
            {header("HR")}
            {header("RR")}
            {header("BP")}
            {header("SpO₂")}
            {header("Temp")}
            {header("Sepsis Risk", "risk")}
            {header("Sentinel V1")}
            {header("Trend")}
            {header("Updated")}
            {header("Status")}
          </tr>
        </thead>
        <tbody>
          {rows.map((p) => {
            const v = p.vitals;
            const missing = v?.data_quality === "MISSING";
            return (
              <tr
                key={p.display_id}
                onClick={() => navigate(`/patients/${p.display_id}`)}
                className={cn(
                  "cursor-pointer border-b border-line/60 transition-colors hover:bg-ink-800",
                  p.risk_level === "CRITICAL" && "bg-critical/[0.045]",
                )}
              >
                <td className="px-3 py-2.5">
                  <span className="block text-[13.5px] font-semibold text-fog-100">{p.bed}</span>
                  <span className="block text-[11.5px] text-fog-500">
                    {p.display_id} · {p.unit}
                  </span>
                </td>
                {missing ? (
                  <td colSpan={5} className="px-3 py-2.5">
                    <span className="text-xs font-medium text-moderate">
                      Data unavailable — sensor feed interrupted
                    </span>
                  </td>
                ) : (
                  <>
                    <td className="px-3 py-2.5"><Vital value={v?.heart_rate ?? null} bad={abnormal("hr", v?.heart_rate ?? null)} /></td>
                    <td className="px-3 py-2.5"><Vital value={v?.respiratory_rate ?? null} bad={abnormal("rr", v?.respiratory_rate ?? null)} /></td>
                    <td className="px-3 py-2.5">
                      <span className={cn("tnum text-[13.5px]", abnormal("sbp", v?.systolic_bp ?? null) ? "font-semibold text-high" : "text-fog-100")}>
                        {fmtVital(v?.systolic_bp ?? null)}/{fmtVital(v?.diastolic_bp ?? null)}
                      </span>
                    </td>
                    <td className="px-3 py-2.5"><Vital value={v?.spo2 ?? null} bad={abnormal("spo2", v?.spo2 ?? null)} /></td>
                    <td className="px-3 py-2.5"><Vital value={v?.temperature ?? null} bad={abnormal("temp", v?.temperature ?? null)} digits={1} /></td>
                  </>
                )}
                <td className="px-3 py-2.5">
                  <RiskMeter risk={p.risk} level={p.risk_level} />
                </td>
                <td className="px-3 py-2.5">
                  <V1Badge v1={p.v1} />
                </td>
                <td className="px-3 py-2.5">
                  <TrendIndicator direction={p.trend_direction} delta={p.risk_trend} />
                </td>
                <td className="px-3 py-2.5 text-xs text-fog-500">{fmtAgo(p.last_update, simTime)}</td>
                <td className="px-3 py-2.5">
                  <RiskBadge level={p.risk_level} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="px-3 py-2 text-[11px] text-fog-500">
        Risk scored by the backend engine (DEMO-RISK-v1) from temporal patterns — never edited in the browser.
        <span className="ml-2" style={{ color: RISK_META.CRITICAL.color }}>■</span> critical rows need immediate review.
      </p>
    </div>
  );
}
