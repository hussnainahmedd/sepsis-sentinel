import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, FlaskConical, Monitor, Zap } from "lucide-react";
import { api, demoErrorMessage } from "../services/api";
import { useClinicalStore } from "../stores/clinicalStore";
import type { Observation, RiskPoint, TimelineEvent } from "../types/contracts";
import { RiskTrajectoryChart, VitalChart } from "../components/charts";
import { BedsideMonitor, topActiveAlert } from "../components/BedsideMonitor";
import { CameraPanel } from "../components/CameraAlerts";
import { MonitoringStandbyBanner } from "../components/MonitoringControls";
import { ExplainPanel } from "../components/ExplainPanel";
import { DualRiskNote } from "../components/DualRiskNote";
import { V1Panel } from "../components/V1Status";
import { Button, EmptyState, RiskBadge, Skeleton, TrendIndicator } from "../components/ui";
import { fmtAgo, fmtClock, fmtVital, RISK_META } from "../utils/format";
import { patientViewState } from "../utils/patientViewState";
import { cn } from "../utils/cn";

const WINDOWS = [
  { label: "1H", hours: 1 },
  { label: "3H", hours: 3 },
  { label: "6H", hours: 6 },
  { label: "12H", hours: 12 },
  { label: "24H", hours: 24 },
];

const VITAL_DEFS = [
  { type: "heart_rate", label: "Heart Rate", unit: "/min", digits: 0 },
  { type: "respiratory_rate", label: "Respiratory Rate", unit: "/min", digits: 0 },
  { type: "systolic_bp", label: "Systolic BP", unit: "mmHg", digits: 0 },
  { type: "spo2", label: "Oxygen Saturation", unit: "%", digits: 0 },
  { type: "temperature", label: "Temperature", unit: "°C", digits: 1 },
] as const;

/** Charted vital types get live WebSocket points merged in (see below). */
const LIVE_VITAL_TYPES = VITAL_DEFS.map((d) => d.type);
const LIVE_VITAL_UNITS: Record<string, string> = Object.fromEntries(
  VITAL_DEFS.map((d) => [d.type, d.unit]),
);
/** Bound for merged live points per vital type — mirrors the server's
 *  stride cap so an all-day open tab cannot grow the chart arrays. */
const MAX_LIVE_POINTS_PER_VITAL = 900;

/** Merge HTTP-fetched observations with live-merged WS points instead of
 *  overwriting: a fetch that resolves after a live merge must not discard
 *  the newer points, otherwise the chart briefly disagrees with the vitals
 *  strip until the next WS update. Deduplicates on (timestamp, type). */
function mergeObservationArrays(base: Observation[], live: Observation[]): Observation[] {
  const seen = new Set(base.map((o) => `${o.measurement_type}|${o.timestamp}`));
  const extra = live.filter((o) => !seen.has(`${o.measurement_type}|${o.timestamp}`));
  return [...base, ...extra].sort(
    (a, b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime(),
  );
}

/** Same preservation for the risk trajectory series. */
function mergeRiskArrays(base: RiskPoint[], live: RiskPoint[]): RiskPoint[] {
  const seen = new Set(base.map((p) => p.timestamp));
  const extra = live.filter((p) => !seen.has(p.timestamp));
  return [...base, ...extra].sort(
    (a, b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime(),
  );
}

export default function PatientDetail() {
  const { id } = useParams<{ id: string }>();
  const patient = useClinicalStore((s) => (id ? s.patients[id] : undefined));
  const simTime = useClinicalStore((s) => s.sim?.sim_time ?? null);
  const pollTick = useClinicalStore((s) => s.pollTick);
  const connected = useClinicalStore((s) => s.connected);
  const lastDataAt = useClinicalStore((s) => s.lastDataAt);
  const alerts = useClinicalStore((s) => s.alerts);
  const cameraReading = useClinicalStore(
    (s) => (id ? s.cameraByPatient[id] : undefined));
  const cameraAlerts = useClinicalStore((s) => s.cameraAlerts);
  const loaded = useClinicalStore((s) => s.loaded);
  const loadError = useClinicalStore((s) => s.loadError);

  const [tab, setTab] = useState<"overview" | "monitor">("overview");
  const [hours, setHours] = useState(6);
  const [riskHistory, setRiskHistory] = useState<RiskPoint[]>([]);
  const [observations, setObservations] = useState<Observation[]>([]);
  const [timeline, setTimeline] = useState<TimelineEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [detBusy, setDetBusy] = useState(false);
  const [detNotice, setDetNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    setLoading(true);
    Promise.all([
      api.riskHistory(id, hours),
      api.observations(id, hours),
      api.timeline(id),
    ])
      .then(([rh, obs, tl]) => {
        if (cancelled) return;
        // Preserve live-merged points newer than this fetch (see
        // mergeObservationArrays) instead of overwriting them.
        setRiskHistory((prev) => mergeRiskArrays(rh, prev));
        setObservations((prev) => mergeObservationArrays(obs, prev));
        setTimeline(tl);
      })
      .catch(() => {})
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [id, hours, patient?.risk_level, pollTick]);

  // Stage 3: seed the camera panel from the status endpoint; live
  // camera.reading WS events keep it fresh after that. Fail-soft: a
  // backend without camera endpoints leaves the panel UNAVAILABLE.
  const setCameraReading = useClinicalStore((s) => s.setCameraReading);
  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    api.cameraStatus(id)
      .then((reading) => {
        if (!cancelled) setCameraReading(id, reading);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [id, pollTick, setCameraReading]);

  const latestByType = useMemo(() => {
    const map = new Map<string, Observation>();
    for (const o of observations) {
      if (o.quality === "VALID" && o.value !== null) map.set(o.measurement_type, o);
    }
    return map;
  }, [observations]);

  // Live chart merge: fold each WebSocket patient.updated into the local
  // chart arrays so trends track the header vitals tick-for-tick. The
  // values are byte-identical to the persisted observations (the server
  // broadcasts the same payload it just wrote); per-vital quality
  // reconciles on the next HTTP refetch. Merge is idempotent on
  // (timestamp, measurement_type), so refetches never duplicate points.
  useEffect(() => {
    const v = patient?.vitals;
    const at = v?.measured_at ?? patient?.last_update;
    if (!id || !v || !at || !patient) return;
    setObservations((prev) => {
      let next = prev;
      let changed = false;
      for (const t of LIVE_VITAL_TYPES) {
        const val = v[t];
        if (typeof val !== "number") continue;
        if (next.some((o) => o.measurement_type === t && o.timestamp === at)) continue;
        next = [
          ...next,
          {
            timestamp: at, measurement_type: t, value: val,
            unit: LIVE_VITAL_UNITS[t], source: "VIRTUAL_MONITOR",
            quality: "VALID",
          },
        ];
        changed = true;
      }
      if (!changed) return prev;
      // Bound growth: keep the newest N per vital type; labs and other
      // types are sparse and pass through untouched.
      const seen = new Map<string, number>();
      const kept: Observation[] = [];
      for (let i = next.length - 1; i >= 0; i--) {
        const o = next[i];
        if ((LIVE_VITAL_TYPES as readonly string[]).includes(o.measurement_type)) {
          const c = seen.get(o.measurement_type) ?? 0;
          if (c >= MAX_LIVE_POINTS_PER_VITAL) continue;
          seen.set(o.measurement_type, c + 1);
        }
        kept.push(o);
      }
      return kept.reverse();
    });
    const risk = patient.risk;
    const level = patient.risk_level;
    setRiskHistory((prev) => {
      if (prev.some((p) => p.timestamp === at)) return prev;
      const merged = [...prev, { timestamp: at, risk_probability: risk, risk_level: level }];
      return merged.length > MAX_LIVE_POINTS_PER_VITAL
        ? merged.slice(-MAX_LIVE_POINTS_PER_VITAL)
        : merged;
    });
  }, [id, patient?.last_update]);

  if (!id) return null;

  if (!patient) {
    const view = patientViewState(false, loaded, loadError);
    return (
      <div className="panel">
        {view === "connection-failed" ? (
          <EmptyState
            title="Connection failed"
            detail={`Live patient data could not be loaded, so this patient's status is unknown. ${loadError}`}
          />
        ) : view === "loading" ? (
          <EmptyState title="Loading patient…" detail="Connecting to the live census." />
        ) : (
          <EmptyState title="Patient not found" detail="This bed is not part of the simulated hospital census." />
        )}
      </div>
    );
  }

  const v = patient.vitals;
  const scenarioLabel: Record<string, string> = {
    stable: "Stable monitoring",
    moderate: "Moderate concern",
    gradual_deterioration: "Gradual deterioration pattern",
    rapid_deterioration: "Rapid deterioration pattern",
    recovery: "Recovering trajectory",
    transient: "Transient abnormality",
    noisy: "Intermittent sensor feed",
  };

  return (
    <div className="space-y-4">
      <Link to="/patients" className="inline-flex items-center gap-1.5 text-[13px] text-fog-400 hover:text-fog-100">
        <ArrowLeft size={14} /> All patients
      </Link>

      {/* Monitoring standby: visible + actionable from the patient
          view — no new data is generated while standby is on. */}
      <MonitoringStandbyBanner />

      {/* header */}
      <section className="panel p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-3">
              <h1 className="font-display text-[22px] font-bold text-fog-100">
                {patient.bed} <span className="text-[16px] font-medium text-fog-400">· {patient.display_id}</span>
              </h1>
              <RiskBadge level={patient.risk_level} />
            </div>
            <p className="mt-1 text-[13px] text-fog-400">
              {patient.unit} · {patient.age_group} · {patient.sex} ·{" "}
              {scenarioLabel[patient.scenario] ?? patient.scenario}
            </p>
            <p className="mt-1 text-xs text-fog-500">
              Last update {fmtAgo(patient.last_update, simTime)}
              {v?.data_quality === "MISSING" && (
                <span className="ml-2 font-medium text-moderate">Sensor feed interrupted</span>
              )}
              {v?.data_quality === "DEGRADED" && (
                <span className="ml-2 font-medium text-moderate">Partial data quality</span>
              )}
            </p>
          </div>
          <div className="flex items-center gap-5">
            <div className="text-right">
              <p className="tnum font-display text-[40px] font-bold leading-none"
                style={{ color: RISK_META[patient.risk_level].color }}>
                {Math.round(patient.risk)}
                <span className="text-[18px] text-fog-500">%</span>
              </p>
              <p className="mt-1 flex items-center justify-end gap-2 text-[11px] uppercase tracking-wider text-fog-500">
                Sepsis risk · demo score <TrendIndicator direction={patient.trend_direction} delta={patient.risk_trend} />
              </p>
            </div>
            <Button
              variant="secondary"
              disabled={detBusy}
              onClick={async () => {
                setDetBusy(true);
                setDetNotice(null);
                try {
                  await api.deteriorateAccelerated(patient.display_id);
                  setDetNotice({ kind: "ok", text: `Accelerated simulated deterioration triggered for ${patient.display_id}. (SIMULATED TEST ACTION)` });
                } catch (e) {
                  setDetNotice({ kind: "err", text: demoErrorMessage(e) });
                } finally {
                  setDetBusy(false);
                }
              }}
              title="Simulated test action: trigger accelerated deterioration for this patient (60 simulated minutes)"
            >
              <Zap size={14} /> Simulate Deterioration
            </Button>
            <p className="text-xs text-muted-foreground mt-1">
              SIMULATED TEST ACTION — Accelerated 60-min scenario for demonstration.
            </p>
          </div>
        </div>
        {detNotice && (
          <p
            aria-live="polite"
            className={`mt-3 rounded-lg border px-3 py-2 text-[12.5px] leading-relaxed ${
              detNotice.kind === "ok"
                ? "border-low/40 bg-low/10 text-fog-200"
                : "border-critical/40 bg-critical/10 text-fog-200"
            }`}
          >
            {detNotice.text}
          </p>
        )}

        {/* current vitals strip */}
        <div className="tnum mt-5 grid grid-cols-3 gap-2 sm:grid-cols-6">
          {[
            ["Heart Rate", fmtVital(v?.heart_rate), "/min"],
            ["Resp. Rate", fmtVital(v?.respiratory_rate), "/min"],
            ["Blood Pressure", `${fmtVital(v?.systolic_bp)}/${fmtVital(v?.diastolic_bp)}`, "mmHg"],
            ["SpO₂", fmtVital(v?.spo2), "%"],
            ["Temperature", fmtVital(v?.temperature, 1), "°C"],
            ["MAP", fmtVital(v?.mean_arterial_pressure), "mmHg"],
          ].map(([label, val, unit]) => (
            <div key={label} className="rounded-lg bg-ink-800/70 px-3 py-2.5">
              <p className="text-[10.5px] font-medium uppercase tracking-wider text-fog-500">{label}</p>
              <p className="mt-0.5 text-[16px] font-semibold text-fog-100">
                {val} <span className="text-[11px] font-normal text-fog-500">{unit}</span>
              </p>
            </div>
          ))}
        </div>
      </section>

      {/* view tabs: overview / bedside monitor */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1" role="tablist" aria-label="Patient view">
          <button
            role="tab"
            aria-selected={tab === "overview"}
            onClick={() => setTab("overview")}
            className={cn(
              "rounded-lg px-3 py-1.5 text-[13px] font-medium",
              tab === "overview"
                ? "bg-ink-750 text-fog-100"
                : "text-fog-400 hover:text-fog-100",
            )}
          >
            Overview
          </button>
          <button
            role="tab"
            aria-selected={tab === "monitor"}
            onClick={() => setTab("monitor")}
            className={cn(
              "rounded-lg px-3 py-1.5 text-[13px] font-medium",
              tab === "monitor"
                ? "bg-ink-750 text-fog-100"
                : "text-fog-400 hover:text-fog-100",
            )}
          >
            Bedside Monitor
          </button>
        </div>
        {tab === "monitor" && (
          <Link
            to={`/patients/${patient.display_id}/monitor`}
            className="inline-flex items-center gap-1.5 text-[13px] font-medium text-clinical-400 hover:text-clinical-300"
          >
            <Monitor size={14} /> Open full-screen monitor
          </Link>
        )}
      </div>

      {tab === "monitor" ? (
        <BedsideMonitor
          patient={patient}
          simTime={simTime}
          connected={connected}
          stale={!connected || Date.now() - lastDataAt > 90_000}
          activeAlert={topActiveAlert(alerts, patient.display_id)}
        />
      ) : (
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="space-y-4">
          {/* Stage 3: camera OCR channel (parallel, never overwrites
              the simulator vitals shown elsewhere on this page) */}
          <CameraPanel
            reading={cameraReading ?? null}
            alerts={cameraAlerts.filter(
              (a) => a.patient_id === patient.display_id)}
          />
          {/* risk trajectory */}
          <section className="panel p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-display text-[15px] font-semibold text-fog-100">Risk Trajectory</h2>
              <div className="flex items-center gap-1" role="tablist" aria-label="Time window">
                {WINDOWS.map((w) => (
                  <button key={w.label} role="tab" aria-selected={hours === w.hours}
                    onClick={() => setHours(w.hours)}
                    className={cn("rounded-md px-2.5 py-1 text-xs font-medium",
                      hours === w.hours ? "bg-ink-750 text-fog-100" : "text-fog-400 hover:text-fog-100")}>
                    {w.label}
                  </button>
                ))}
              </div>
            </div>
            {loading && riskHistory.length === 0 ? (
              <Skeleton className="mt-4 h-[240px]" />
            ) : (
              <RiskTrajectoryChart data={riskHistory} />
            )}
            <p className="text-[11px] text-fog-500">
              Shaded bands: MODERATE ≥ 25 · HIGH ≥ 50 · CRITICAL ≥ 80 (backend-configured thresholds).
            </p>
          </section>

          {/* vital charts */}
          <section className="panel p-5">
            <h2 className="font-display text-[15px] font-semibold text-fog-100">Physiological Trends</h2>
            <div className="mt-4 grid gap-4 md:grid-cols-2">
              {VITAL_DEFS.map((def) => {
                const latest = latestByType.get(def.type);
                return (
                  <div key={def.type} className="rounded-lg border border-line/70 p-3">
                    <div className="flex items-baseline justify-between px-1">
                      <p className="text-[12px] font-medium text-fog-400">{def.label}</p>
                      <p className="tnum text-[15px] font-semibold text-fog-100">
                        {latest?.value !== null && latest?.value !== undefined
                          ? `${def.digits ? latest.value.toFixed(def.digits) : Math.round(latest.value)} ${def.unit}`
                          : "Data unavailable"}
                      </p>
                    </div>
                    <VitalChart data={observations} type={def.type} height={118} />
                  </div>
                );
              })}
              {/* labs card */}
              <div className="rounded-lg border border-line/70 p-3">
                <div className="flex items-center gap-2 px-1">
                  <FlaskConical size={14} className="text-fog-400" />
                  <p className="text-[12px] font-medium text-fog-400">Latest Laboratory Results</p>
                </div>
                {patient.labs.length === 0 ? (
                  <p className="px-1 py-6 text-[13px] text-fog-500">
                    No laboratory results yet — labs arrive far less frequently than vitals.
                  </p>
                ) : (
                  <ul className="mt-2 space-y-1.5 px-1">
                    {patient.labs.map((lab) => (
                      <li key={lab.name} className="flex items-baseline justify-between text-[13px]">
                        <span className="uppercase text-fog-400">{lab.name}</span>
                        <span className="tnum font-medium text-fog-100">
                          {lab.value} {lab.unit}
                          {lab.flag !== "normal" && (
                            <span className={lab.flag === "high" ? "ml-1.5 text-high" : "ml-1.5 text-stream-400"}>
                              {lab.flag === "high" ? "↑ high" : "↓ low"}
                            </span>
                          )}
                          <span className="ml-2 text-[11px] font-normal text-fog-500">
                            {fmtClock(lab.measured_at)}
                          </span>
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          </section>
        </div>

        <div className="space-y-4">
          <DualRiskNote />
          <V1Panel v1={patient.v1} />
          <ExplainPanel patient={patient} />

          {/* clinical timeline */}
          <section className="panel p-5">
            <h2 className="font-display text-[15px] font-semibold text-fog-100">Clinical Timeline</h2>
            {timeline.length === 0 ? (
              <p className="mt-3 text-[13px] text-fog-500">No clinical events recorded yet.</p>
            ) : (
              <ol className="mt-4 space-y-0">
                {timeline.map((e, i) => (
                  <li key={i} className="relative flex gap-3 pb-4 last:pb-0">
                    <span className={cn("mt-1.5 h-2 w-2 shrink-0 rounded-full",
                      e.severity === "critical" ? "bg-critical"
                        : e.severity === "high" ? "bg-high"
                          : e.severity === "moderate" ? "bg-moderate" : "bg-clinical-500")} />
                    {i < timeline.length - 1 && (
                      <span className="absolute left-[3.5px] top-4 h-[calc(100%-14px)] w-px bg-line" />
                    )}
                    <span className="min-w-0">
                      <span className="block text-[13px] font-medium leading-snug text-fog-100">{e.title}</span>
                      {e.detail && <span className="block text-xs leading-snug text-fog-400">{e.detail}</span>}
                      <span className="tnum block text-[11px] text-fog-500">{fmtClock(e.timestamp, true)}</span>
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </div>
      </div>
      )}
    </div>
  );
}
