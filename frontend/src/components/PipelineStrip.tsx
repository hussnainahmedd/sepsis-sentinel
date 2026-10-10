import { BellRing, BrainCircuit, ChevronRight, Cpu, Gauge, Radio } from "lucide-react";
import { useClinicalStore } from "../stores/clinicalStore";

/** The live processing pipeline, always visible. Every number here is
 *  read from the same store the tables use — it cannot drift. */
export function PipelineStrip() {
  const patients = useClinicalStore((s) => s.patients);
  const alerts = useClinicalStore((s) => s.alerts);
  const connected = useClinicalStore((s) => s.connected);
  const sim = useClinicalStore((s) => s.sim);

  const list = Object.values(patients);
  const elevated = list.filter((p) => p.risk_level === "HIGH" || p.risk_level === "CRITICAL").length;
  const active = alerts.filter((a) => a.status === "NEW" || a.status === "ESCALATED").length;

  const stages = [
    {
      icon: Radio, name: "DATA STREAM",
      metric: connected ? `${list.length} patients streaming` : "stream interrupted",
      live: connected,
    },
    { icon: Cpu, name: "PROCESSING", metric: "Temporal feature engineering", live: connected },
    { icon: BrainCircuit, name: "AI ANALYSIS", metric: "DEMO-RISK-v1", live: connected },
    {
      icon: Gauge, name: "RISK ENGINE",
      metric: elevated ? `${elevated} patient${elevated > 1 ? "s" : ""} HIGH or above` : "All patients below HIGH",
      live: connected,
    },
    {
      icon: BellRing, name: "ALERT SYSTEM",
      metric: active ? `${active} active alert${active > 1 ? "s" : ""}` : "No active alerts",
      live: connected,
      alert: active > 0,
    },
  ];

  return (
    <div className="panel flex items-stretch gap-1 overflow-x-auto px-2 py-2" role="status"
      aria-label={`Pipeline: ${elevated} elevated patients, ${active} active alerts`}>
      {stages.map((s, i) => (
        <div key={s.name} className="flex items-center">
          <div className="flex min-w-[168px] items-center gap-3 px-3 py-1.5">
            <span className="relative text-clinical-400">
              <s.icon size={19} strokeWidth={1.9} />
              {s.live && (
                <span className="absolute -right-1 -top-1 h-1.5 w-1.5 rounded-full bg-low" />
              )}
            </span>
            <span>
              <span className="block text-[10.5px] font-semibold tracking-[0.1em] text-fog-300">
                {s.name}
              </span>
              <span className={`block text-[11.5px] ${s.alert ? "font-medium text-high" : "text-fog-500"}`}>
                {s.metric}
              </span>
            </span>
          </div>
          {i < stages.length - 1 && <ChevronRight size={14} className="shrink-0 text-fog-500" />}
        </div>
      ))}
      <div className="ml-auto hidden items-center pr-3 xl:flex">
        <span className="text-[11px] text-fog-500">
          {sim?.status === "PAUSED" ? "Simulation paused" : "Autonomous monitoring active"}
        </span>
      </div>
    </div>
  );
}
