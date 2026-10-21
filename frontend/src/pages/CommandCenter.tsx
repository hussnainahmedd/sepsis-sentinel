import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { BellRing, Pause, Play, Zap } from "lucide-react";
import { useClinicalStore, sortPatients } from "../stores/clinicalStore";
import { api, demoErrorMessage } from "../services/api";
import { PipelineStrip } from "../components/PipelineStrip";
import { CameraAlertBanner } from "../components/CameraAlerts";
import { MonitoringControlCard } from "../components/MonitoringControls";
import { AlarmAudioControls } from "../components/AlarmAudioControls";
import { selectShowcasePatient } from "../utils/demoPatient";
import { GroupedPatientCards } from "../components/PatientCards";
import { V1Badge } from "../components/V1Status";
import { Button, RiskBadge, StatCell, TrendIndicator } from "../components/ui";
import { fmtAgo, fmtCalibrated, alertLabel, RISK_META, v1StateOf } from "../utils/format";
import { cn } from "../utils/cn";
import { useResetFlow } from "../hooks/useResetFlow";

const UNITS = ["All Units", "ICU", "Emergency", "Medical Ward"];

export default function CommandCenter() {
  const patients = useClinicalStore((s) => s.patients);
  const alerts = useClinicalStore((s) => s.alerts);
  const cameraAlerts = useClinicalStore((s) => s.cameraAlerts);
  const sim = useClinicalStore((s) => s.sim);
  const navigate = useNavigate();
  const [unit, setUnit] = useState("All Units");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const { resetting, resetProgress } = useResetFlow(setNotice);

  const list = useMemo(() => Object.values(patients), [patients]);
  /** Demo deterioration target: highest-risk active patient, never a
   *  hardcoded ID — turnover can discharge the backend's showcase patient. */
  const showcase = useMemo(() => selectShowcasePatient(list), [list]);
  const counts = useMemo(() => {
    const c = { LOW: 0, MODERATE: 0, HIGH: 0, CRITICAL: 0 };
    list.forEach((p) => c[p.risk_level]++);
    return c;
  }, [list]);
  const activeAlerts = alerts.filter((a) => ["NEW", "ACKNOWLEDGED", "ESCALATED"].includes(a.status));
  const filtered = unit === "All Units" ? list : list.filter((p) => p.unit === unit);
  const topRisk = useMemo(() => sortPatients(list).slice(0, 5), [list]);
  const recent = alerts.slice(0, 5);

  // Stage 3: V1 attention ordering — persistent first, then elevated.
  // DEMO sorting above is untouched; this is a separate, labeled signal.
  const v1Attention = useMemo(() => {
    const rank = { persistent: 0, elevated: 1 } as const;
    return list
      .filter((p) => {
        const s = v1StateOf(p.v1);
        return s === "persistent" || s === "elevated";
      })
      .sort((a, b) => rank[v1StateOf(a.v1) as "persistent" | "elevated"]
        - rank[v1StateOf(b.v1) as "persistent" | "elevated"]);
  }, [list]);
  const v1Counts = useMemo(() => {
    const c = { persistent: 0, elevated: 0, normal: 0, awaiting: 0 };
    list.forEach((p) => c[v1StateOf(p.v1)]++);
    return c;
  }, [list]);

  const control = async (fn: () => Promise<unknown>, okMsg: string) => {
    setBusy(true);
    setNotice(null);
    try {
      await fn();
      setNotice({ kind: "ok", text: okMsg });
    } catch (e) {
      setNotice({ kind: "err", text: demoErrorMessage(e) });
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

      {/* Master monitoring control — Start/Stop for ALL data
          generation (persisted server-side; standby by default) */}
      <MonitoringControlCard />

      {/* Task 6: alarm audio status + enable/test/mute */}
      <AlarmAudioControls />

      {/* Stage 3: active camera-channel alerts (CAMERA_OCR) */}
      <CameraAlertBanner alerts={cameraAlerts} />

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
        {/* patients by unit — one card per patient */}
        <section>
          <div className="mb-3 flex flex-wrap items-center gap-2 px-0.5">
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
          <GroupedPatientCards patients={filtered} simTime={sim?.sim_time ?? null} />
        </section>

        {/* right rail */}
        <div className="space-y-4">
          {/* Stage 3: V1 attention — policy-derived, separate from DEMO risk */}
          <section className="panel p-4" aria-label="Sepsis Sentinel V1 attention">
            <div className="flex items-baseline justify-between">
              <h2 className="font-display text-[14px] font-semibold text-fog-100">
                Sepsis Sentinel V1
              </h2>
              <span className="font-mono text-[10px] uppercase tracking-wider text-fog-500">
                hourly model
              </span>
            </div>
            <p className="mt-1 text-[11.5px] text-fog-500">
              {v1Counts.persistent} persistent · {v1Counts.elevated} elevated ·{" "}
              {v1Counts.awaiting} awaiting assessment
            </p>
            {v1Attention.length === 0 ? (
              <p className="mt-3 text-[13px] text-fog-500">
                No V1 threshold crossings right now.
              </p>
            ) : (
              <ul className="mt-3 space-y-1">
                {v1Attention.slice(0, 5).map((p) => (
                  <li key={p.display_id}>
                    <button
                      onClick={() => navigate(`/patients/${p.display_id}`)}
                      className="flex w-full items-center gap-3 rounded-lg px-2 py-1.5 text-left transition-colors hover:bg-ink-800"
                    >
                      <span className="min-w-0">
                        <span className="block truncate text-[13px] font-medium text-fog-100">
                          {p.bed} <span className="font-normal text-fog-500">{p.display_id}</span>
                        </span>
                        <span className="block text-[11px] text-fog-500">
                          Calibrated estimate {fmtCalibrated(p.v1?.calibrated_probability)}
                        </span>
                      </span>
                      <span className="ml-auto shrink-0">
                        <V1Badge v1={p.v1} />
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-3 border-t border-line/60 pt-2 text-[11px] leading-relaxed text-fog-500">
              V1 scores once per clinical hour alongside DEMO-RISK-v1. Raw model
              scores are never shown as percentages.
            </p>
          </section>

          <section className="panel p-4">
            <div className="flex items-baseline justify-between">
              <h2 className="font-display text-[14px] font-semibold text-fog-100">Highest Risk</h2>
              <span className="font-mono text-[10px] uppercase tracking-wider text-fog-500">
                Demo score
              </span>
            </div>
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
                        {a.patient_id} · {a.bed} — {alertLabel(a.trigger_reason)}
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
              Safe demonstration mode — uses existing patients, never deletes data.
              {showcase
                ? ` Select ${showcase.display_id} (${showcase.bed}) below to trigger simulated deterioration and watch the engine react.`
                : " Select a patient below to demonstrate simulated deterioration."}
            </p>
            <div className="mt-3 grid grid-cols-2 gap-2">

              {sim?.status === "RUNNING" ? (
                <Button disabled={busy || resetting} onClick={() => control(() => api.simPause(), "Simulation paused.")}>
                  <Pause size={14} /> Pause
                </Button>
              ) : (
                <Button disabled={busy || resetting} onClick={() => control(() => api.simResume(), "Simulation resumed.")}>
                  <Play size={14} /> Resume
                </Button>
              )}
              <Button
                disabled={busy || resetting || !showcase}
                title={showcase ? `SIMULATED TEST ACTION: Trigger rapid deterioration for ${showcase.display_id}` : "No active patient to deteriorate"}
                onClick={() => showcase && control(() => api.deteriorateAccelerated(showcase.display_id), `Simulated deterioration triggered for ${showcase.display_id}.`)}
              >
                <Zap size={14} /> Deteriorate {showcase?.display_id ?? "—"}
              </Button>

            </div>
            <p className="mt-2 text-[10px] leading-relaxed text-fog-500">
              ⚠️ SIMULATED TEST ACTION: Deterioration triggers are synthetic scenarios for demonstration.
              In real hospital deployment, vital changes come from actual bedside monitors and lab/EHR feeds.
            </p>
            {resetting && (
              <p className="mt-2.5 flex items-center gap-2 text-[11px] font-medium text-fog-300" aria-live="polite">
                <span className="h-2 w-2 animate-pulse rounded-full bg-moderate" />
                Resetting simulation — rebuilding the virtual hospital
                {resetProgress ? ` (${resetProgress})` : ""}…
              </p>
            )}
            {notice && (
              <p
                aria-live="polite"
                className={`mt-2.5 rounded-lg border px-3 py-2 text-[12px] leading-relaxed ${
                  notice.kind === "ok"
                    ? "border-low/40 bg-low/10 text-fog-200"
                    : "border-critical/40 bg-critical/10 text-fog-200"
                }`}
              >
                {notice.text}
              </p>
            )}
            {sim?.mode === "EVENT_DEMO" && (
              <p className="mt-2.5 text-[11px] font-medium text-moderate">
                Event Demo Mode active · Safe mode — no data deletion
              </p>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
