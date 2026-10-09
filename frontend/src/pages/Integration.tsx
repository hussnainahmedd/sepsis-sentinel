import { Database, MonitorSmartphone, Server, Workflow } from "lucide-react";
import { cn } from "../utils/cn";
import { ArchitectureDiagram } from "../components/ArchitectureDiagram";

const SOURCES = [
  {
    name: "Virtual Bedside Monitors", kind: "Vital signs stream",
    status: "SIMULATED ACTIVE", detail: "24 beds · HR, RR, BP, SpO₂, temperature",
  },
  {
    name: "Virtual Laboratory (LIS)", kind: "Laboratory results",
    status: "SIMULATED ACTIVE", detail: "WBC, lactate, creatinine, platelets",
  },
  {
    name: "Electronic Health Record", kind: "Admissions & context",
    status: "NOT CONNECTED", detail: "Production: FHIR Patient / Encounter resources",
  },
  {
    name: "HL7 v2 Message Feed", kind: "ADT / ORU messages",
    status: "NOT CONNECTED", detail: "Production: interface engine subscription",
  },
  {
    name: "FHIR R4 API", kind: "Observation resources",
    status: "NOT CONNECTED", detail: "Production: standards-based observation ingestion",
  },
];

function StatusTag({ status }: { status: string }) {
  const live = status.includes("CONNECTED") && !status.includes("NOT");
  const sim = status.includes("SIMULATED");
  return (
    <span className={cn(
      "rounded-md px-2 py-0.5 text-[10.5px] font-semibold tracking-wide",
      live ? "bg-low/10 text-low" : sim ? "bg-clinical-500/10 text-clinical-400" : "bg-ink-750 text-fog-400",
    )}>
      {status}
    </span>
  );
}

export default function Integration() {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="font-display text-[22px] font-bold tracking-tight text-fog-100">Integration</h1>
        <p className="max-w-2xl text-[13px] leading-relaxed text-fog-400">
          How SEPSIS SENTINEL connects to a real hospital. In this research prototype the
          Virtual Hospital Simulator occupies the position of the bedside-monitor and
          laboratory feeds — every boundary a production system would cross is modelled
          explicitly, and nothing pretends to be a live hospital connection.
        </p>
      </div>

      <section className="panel p-5">
        <div className="flex items-center gap-2">
          <Workflow size={16} className="text-clinical-400" />
          <h2 className="font-display text-[15px] font-semibold text-fog-100">System Architecture</h2>
        </div>
        <div className="mt-4 overflow-x-auto">
          <ArchitectureDiagram />
        </div>
        <p className="mt-4 text-xs leading-relaxed text-fog-500">
          The simulator implements the same observation contract (patient, timestamp, source,
          measurement, value, unit, quality) that an HL7 ORU message or FHIR Observation
          resource would be normalised into — so the risk engine cannot tell the difference,
          and neither can the audit trail. Dashed boxes are planned hospital integration:
          not connected, not collecting data.
        </p>
      </section>

      <section className="panel overflow-hidden">
        <div className="border-b border-line px-5 py-3.5">
          <h2 className="font-display text-[15px] font-semibold text-fog-100">Data Sources</h2>
        </div>
        <ul className="divide-y divide-line/60">
          {SOURCES.map((s) => (
            <li key={s.name} className="flex flex-wrap items-center gap-3 px-5 py-3.5">
              {s.name.includes("Laboratory") ? (
                <Database size={16} className="text-fog-400" />
              ) : s.name.includes("Monitor") ? (
                <MonitorSmartphone size={16} className="text-fog-400" />
              ) : (
                <Server size={16} className="text-fog-400" />
              )}
              <span className="min-w-[220px]">
                <span className="block text-[13.5px] font-medium text-fog-100">{s.name}</span>
                <span className="block text-xs text-fog-500">{s.kind}</span>
              </span>
              <span className="text-[12.5px] text-fog-400">{s.detail}</span>
              <span className="ml-auto"><StatusTag status={s.status} /></span>
            </li>
          ))}
        </ul>
      </section>

      <section className="panel p-5">
        <h2 className="font-display text-[15px] font-semibold text-fog-100">
          Responsibility boundary
        </h2>
        <p className="mt-2 max-w-3xl text-[13px] leading-relaxed text-fog-400">
          Today: simulated feeds only, clearly labelled everywhere they appear, and no patient
          data of any kind. A clinical pilot would add hospital interface-engine integration,
          identity and access management, data-governance review and prospective validation
          before a single real observation is scored. The architecture above is where those
          pieces attach — the decision-support boundary does not move.
        </p>
      </section>
    </div>
  );
}
