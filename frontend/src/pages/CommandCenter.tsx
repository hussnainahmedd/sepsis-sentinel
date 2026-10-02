import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { BellRing, Pause, Play, RotateCcw, Zap } from "lucide-react";
import { useClinicalStore, sortPatients } from "../stores/clinicalStore";
import { api } from "../services/api";
import { PipelineStrip } from "../components/PipelineStrip";
import { PatientTable } from "../components/PatientTable";
import { Button, RiskBadge, StatCell, TrendIndicator } from "../components/ui";
import { fmtAgo, RISK_META } from "../utils/format";
import { cn } from "../utils/cn";

const UNITS = ["All Units", "ICU", "Emergency", "Medical Ward"];

export default function CommandCenter() {
  const patients = useClinicalStore((s) => s.patients);
  const alerts = useClinicalStore((s) => s.alerts);
  const sim = useClinicalStore((s) => s.sim);
  const navigate = useNavigate();
  const [unit, setUnit] = useState("All Units");
  const [busy, setBusy] = useState(false);

  const list = useMemo(() => Object.values(patients), [patients]);
  const counts = useMemo(() => {
    const c = { LOW: 0, MODERATE: 0, HIGH: 0, CRITICAL: 0 };
    list.forEach((p) => c[p.risk_level]++);
    return c;
  }, [list]);
  const activeAlerts = alerts.filter((a) => ["NEW", "ACKNOWLEDGED", "ESCALATED"].includes(a.status));
  const filtered = unit === "All Units" ? list : list.filter((p) => p.unit === unit);
  const topRisk = useMemo(() => sortPatients(list).slice(0, 5), [list]);
  const recent = alerts.slice(0, 5);

  const control = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await fn();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="font-display text-[22px] font-bold tracking-tight text-fog-100">
            Command Center
          </h1>
          <p className="text-[13px] text-fog-400">
            Autonomous early warning across the ICU, Emergency and Medical Ward.{" "}
            <span className="text-fog-500">Simulated clinical data.</span>
          </p>
        </div>
        <p className="text-xs text-fog-500">
          {sim?.status === "RUNNING" ? "Monitoring active" : "Simulation paused"} · DEMO-RISK-v1
        </p>
      </div>

      {/* summary — computed from live backend state */}
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        <StatCell label="Patients Monitored" value={list.length}
          sub={`${counts.LOW} stable · ${counts.MODERATE} under observation`} />
        <StatCell label="Critical" value={counts.CRITICAL} accent={RISK_META.CRITICAL.color}
          sub="Immediate clinical review" />
        <StatCell label="High Risk" value={counts.HIGH} accent={RISK_META.HIGH.color}
          sub={`${counts.MODERATE} moderate risk`} />
        <StatCell label="Active Alerts" value={activeAlerts.length}
          accent={activeAlerts.length ? RISK_META.HIGH.color : undefined}
          sub={`${alerts.filter((a) => a.status === "NEW").length} awaiting acknowledgement`} />
      </div>

      <PipelineStrip />

      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_330px]">
        {/* patient monitoring table */}
        <section className="panel overflow-hidden">
          <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-3">
            <h2 className="font-display text-[15px] font-semibold text-fog-100">
              Patient Monitoring
            </h2>
            <div className="ml-auto flex gap-1" role="tablist" aria-label="Filter by unit">
              {UNITS.map((u) => (
                <button
                  key={u}
                  role="tab"
                  aria-selected={unit === u}
                  onClick={() => setUnit(u)}
                  className={cn(
                    "rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
                    unit === u ? "bg-ink-750 text-fog-100" : "text-fog-400 hover:text-fog-100",
                  )}
                >
                  {u}
                </button>
              ))}
            </div>
          </div>
          <PatientTable patients={filtered} simTime={sim?.sim_time ?? null} />
        </section>

        {/* right rail */}
        <div className="space-y-4">
          <section className="panel p-4">
            <h2 className="font-display text-[14px] font-semibold text-fog-100">Highest Risk</h2>
            <ul className="mt-3 space-y-1">
              {topRisk.map((p) => (
                <li key={p.display_id}>
                  <button
                    onClick={() => navigate(`/patients/${p.display_id}`)}
                    className="flex w-full items-center gap-3 rounded-lg px-2 py-1.5 text-left transition-colors hover:bg-ink-800"
                  >
                    <span className="min-w-0">
                      <span className="block truncate text-[13px] font-medium text-fog-100">
                        {p.bed} <span className="font-normal text-fog-500">{p.display_id}</span>
                      </span>
                      <span className="block text-[11px] text-fog-500">{p.unit}</span>
                    </span>
                    <span className="ml-auto flex items-center gap-2">
                      <TrendIndicator direction={p.trend_direction} delta={p.risk_trend} />
                      <span className="tnum font-display text-[16px] font-semibold"
                        style={{ color: RISK_META[p.risk_level].color }}>
                        {Math.round(p.risk)}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </section>

          <section className="panel p-4">
            <div className="flex items-center justify-between">
              <h2 className="font-display text-[14px] font-semibold text-fog-100">Recent Alerts</h2>
              <Link to="/alerts" className="text-xs font-medium text-clinical-400 hover:text-clinical-500">
                Alert Center →
              </Link>
            </div>
            {recent.length === 0 ? (
              <p className="mt-3 text-[13px] text-fog-500">No alerts generated yet.</p>
            ) : (
              <ul className="mt-3 space-y-2.5">
                {recent.map((a) => (
                  <li key={a.id} className="flex items-start gap-2.5">
                    <BellRing size={15} className="mt-0.5 shrink-0"
                      style={{ color: RISK_META[a.severity].color }} />
                    <span className="min-w-0">
                      <span className="block truncate text-[13px] text-fog-100">
                        {a.patient_id} · {a.bed} — {a.trigger_reason}
                      </span>
                      <span className="block text-[11px] text-fog-500">
                        {fmtAgo(a.created_at, sim?.sim_time ?? null)} · {a.status}
                      </span>
                    </span>
                    <span className="ml-auto shrink-0">
                      <RiskBadge level={a.severity} />
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="panel border-clinical-500/25 p-4">
            <h2 className="font-display text-[14px] font-semibold text-fog-100">Event Demo</h2>
            <p className="mt-1 text-xs leading-relaxed text-fog-400">
              Repeatable judging demo: watch P-1047 (ICU-07) deteriorate over the next
              60–90 seconds as the engine reacts.
            </p>
            <div className="mt-3 grid grid-cols-2 gap-2">
              <Button variant="primary" disabled={busy}
                onClick={() => control(() => api.demoStart())}>
                <Zap size={14} /> Start Demo
              </Button>
              {sim?.status === "RUNNING" ? (
                <Button disabled={busy} onClick={() => control(() => api.simPause())}>
                  <Pause size={14} /> Pause
                </Button>
              ) : (
                <Button disabled={busy} onClick={() => control(() => api.simResume())}>
                  <Play size={14} /> Resume
                </Button>
              )}
              <Button disabled={busy} onClick={() => control(() => api.deteriorate("P-1047"))}>
                <Zap size={14} /> Deteriorate P-1047
              </Button>
              <Button disabled={busy} onClick={() => control(() => api.simReset())}>
                <RotateCcw size={14} /> Reset Demo
              </Button>
            </div>
            {sim?.mode === "EVENT_DEMO" && (
              <p className="mt-2.5 text-[11px] font-medium text-moderate">
                Event Demo Mode active · 240× clinical time
              </p>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
