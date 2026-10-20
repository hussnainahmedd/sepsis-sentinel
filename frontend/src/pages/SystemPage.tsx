import { useEffect, useMemo, useState } from "react";
import { Activity, Gauge, KeyRound, Pause, Play, Zap } from "lucide-react";
import { api, demoErrorMessage } from "../services/api";
import {
  clearDemoToken, hasDemoToken, setDemoToken,
} from "../services/demoToken";
import { useClinicalStore } from "../stores/clinicalStore";
import { selectShowcasePatient } from "../utils/demoPatient";
import { useResetFlow } from "../hooks/useResetFlow";
import type { MonitoringState, SystemStatus } from "../types/contracts";
import { Button, EmptyState, Skeleton } from "../components/ui";
import { fmtClock } from "../utils/format";

/** Demo Access: password-style token entry for protected demo controls.
 *  The token lives in sessionStorage only and is never displayed back. */
function DemoAccessPanel() {
  const [draft, setDraft] = useState("");
  const [saved, setSaved] = useState(hasDemoToken());
  const [msg, setMsg] = useState<string | null>(null);

  const save = () => {
    if (setDemoToken(draft)) {
      setSaved(true);
      setDraft("");
      setMsg("Demo access token saved for this browser session.");
    } else {
      setMsg("Enter a token value first.");
    }
  };
  const clear = () => {
    clearDemoToken();
    setSaved(false);
    setDraft("");
    setMsg("Demo access token removed.");
  };

  return (
    <section className="panel p-5">
      <h2 className="flex items-center gap-2 font-display text-[15px] font-semibold text-fog-100">
        <KeyRound size={15} /> Demo Access
      </h2>
      <p className="mt-1.5 text-[13px] leading-relaxed text-fog-400">
        Demo controls (reset, event demo, deterioration, alert actions) require
        the demo access token. It is kept only in this browser session and is
        never shown again after saving.
      </p>
      <div className="mt-3 flex gap-2">
        <input
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && save()}
          placeholder={saved ? "Token saved • enter a new one to replace" : "Enter demo access token"}
          className="min-w-0 flex-1 rounded-lg border border-line bg-ink-950 px-3 py-2 text-[13px] text-fog-100 placeholder:text-fog-600 focus:border-fog-400 focus:outline-none"
        />
        <Button variant="primary" onClick={save}>Save</Button>
        {saved && <Button onClick={clear}>Clear</Button>}
      </div>
      <p className="mt-2 text-xs text-fog-500" aria-live="polite">
        {msg ?? (saved ? "Status: token saved for this session." : "Status: no token saved.")}
      </p>
    </section>
  );
}

/** Simulation speed selector for authorized operators.
 * Requires demo access token. Speeds: 1x (real-time), 120x, 240x.
 * - 120x: 1 real second = 2 simulated minutes (10 sim-min per 5s tick)
 * - 240x: 1 real second = 4 simulated minutes (20 sim-min per 5s tick)
 */
function SpeedControl() {
  const sim = useClinicalStore((s) => s.sim);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const currentSpeed = sim?.speed_multiplier ?? 120;

  const setSpeed = async (speed: number) => {
    setBusy(true);
    setNotice(null);
    try {
      await api.setSpeed(speed);
      setNotice(`Speed set to ${speed}×.`);
      // Refresh sim status to show new speed
      const status = await api.simStatus();
      useClinicalStore.getState().setSim(status);
    } catch (e) {
      setNotice(`Failed: ${e instanceof Error ? e.message : "Unknown error"}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel p-5">
      <h2 className="flex items-center gap-2 font-display text-[15px] font-semibold text-fog-100">
        <Gauge size={15} /> Simulation Speed
      </h2>
      <p className="mt-1.5 text-[13px] leading-relaxed text-fog-400">
        Authorized operator control. Current: <strong className="text-fog-100">{currentSpeed}×</strong>.
        120× = 1 real sec → 2 sim-min. 240× = 1 real sec → 4 sim-min.
        Changing speed does not reset patients or delete data.
      </p>
      <div className="mt-3 flex gap-2">
        {[1, 120, 240].map((speed) => (
          <Button
            key={speed}
            variant={currentSpeed === speed ? "primary" : "secondary"}
            disabled={busy || currentSpeed === speed}
            onClick={() => setSpeed(speed)}
          >
            {speed}×
          </Button>
        ))}
      </div>
      {notice && (
        <p className="mt-2 text-xs text-fog-500" aria-live="polite">{notice}</p>
      )}
      <p className="mt-2 text-[10px] text-fog-600">
        SIMULATED TIME — All patient data is synthetically generated.
      </p>
    </section>
  );
}

/** Manual monitoring control — the master Start/Stop switch for
 *  ALL data generation. The state is persisted server-side and
 *  survives backend restarts; STANDBY is the first-install default
 *  so an idle deployment produces no observations, predictions or
 *  camera alerts (and no database growth) until an operator starts
 *  it. Demonstration control for a simulated hospital — NOT a
 *  clinical safety mechanism. */
export function MonitoringPanel({
  state,
}: {
  /** Optional injected state (tests); defaults to the live store. */
  state?: MonitoringState | null;
} = {}) {
  const storeMonitoring = useClinicalStore((s) => s.monitoring);
  const monitoring = state !== undefined ? state : storeMonitoring;
  const setMonitoring = useClinicalStore((s) => s.setMonitoring);
  const [busy, setBusy] = useState(false);
  const [confirmingStop, setConfirmingStop] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.monitoringStatus()
      .then((m) => !cancelled && setMonitoring(m))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const act = async (fn: () => Promise<MonitoringState>, ok: string) => {
    setBusy(true);
    setNotice(null);
    try {
      const m = await fn();
      setMonitoring(m);
      setConfirmingStop(false);
      setNotice(ok);
    } catch (e) {
      setNotice(`Failed: ${demoErrorMessage(e)}`);
    } finally {
      setBusy(false);
    }
  };

  const running = monitoring?.state === "RUNNING";
  return (
    <section className="panel p-5" aria-label="Monitoring control">
      <h2 className="flex items-center gap-2 font-display text-[15px] font-semibold text-fog-100">
        <Activity size={15} /> Monitoring Control
        <span className="ml-1 rounded-full border border-line px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider text-fog-500">
          Demonstration only
        </span>
      </h2>

      <div className="mt-3 flex flex-wrap items-center gap-3">
        <span
          className={`inline-flex items-center gap-2 rounded-full px-3 py-1 text-[13px] font-semibold ${
            monitoring === null
              ? "bg-fog-800 text-fog-400"
              : running
                ? "bg-emerald-500/15 text-emerald-300"
                : "bg-amber-500/15 text-amber-300"
          }`}
          role="status"
        >
          <span
            className={`h-2 w-2 rounded-full ${
              monitoring === null
                ? "bg-fog-500"
                : running
                  ? "bg-emerald-400"
                  : "bg-amber-400"
            }`}
          />
          {monitoring === null
            ? "STATUS UNKNOWN"
            : running
              ? "MONITORING RUNNING"
              : "STANDBY — NOT MONITORING"}
        </span>
        {monitoring?.last_started_at && (
          <span className="text-xs text-fog-500">
            Last started: {fmtClock(monitoring.last_started_at)}
          </span>
        )}
        {monitoring?.last_stopped_at && (
          <span className="text-xs text-fog-500">
            Last stopped: {fmtClock(monitoring.last_stopped_at)}
          </span>
        )}
      </div>

      <div className="mt-3 space-y-1.5 text-[13px] leading-relaxed text-fog-400">
        <p>
          <strong className="text-fog-200">Running:</strong> the simulator
          generates observations, risk predictions and V1 scores; patient
          turnover is active; the camera channel accepts OCR readings and
          raises alerts with audible alarms.
        </p>
        <p>
          <strong className="text-fog-200">Standby:</strong> ALL generation
          stops — no new observations, predictions, turnover or camera
          alerts, and no database growth. Existing patients and history
          are preserved and remain viewable. Camera readings are paused,
          never shown as normal. Use standby whenever the demonstration
          is idle to stop database and egress usage.
        </p>
        <p className="text-fog-500">
          This control operates a SIMULATED hospital demonstration. It is
          not a clinical safety mechanism and must never be relied on for
          real patient care.
        </p>
      </div>

      <div className="mt-3 flex flex-wrap gap-2">
        {!running && (
          <Button
            variant="primary"
            disabled={busy || monitoring === null}
            onClick={() => act(() => api.monitoringStart(),
                               "Monitoring started.")}
          >
            <Play size={14} /> Start Monitoring
          </Button>
        )}
        {running && !confirmingStop && (
          <Button
            variant="secondary"
            disabled={busy}
            onClick={() => setConfirmingStop(true)}
          >
            <Pause size={14} /> Stop Monitoring
          </Button>
        )}
        {running && confirmingStop && (
          <>
            <span className="self-center text-[13px] text-amber-300">
              Stop all monitoring and data generation?
            </span>
            <Button
              variant="primary"
              disabled={busy}
              onClick={() => act(() => api.monitoringStop(),
                                 "Monitoring stopped — standby.")}
            >
              Confirm Stop
            </Button>
            <Button
              variant="secondary"
              disabled={busy}
              onClick={() => setConfirmingStop(false)}
            >
              Cancel
            </Button>
          </>
        )}
      </div>
      {notice && (
        <p className="mt-2 text-xs text-fog-500" aria-live="polite">
          {notice}
        </p>
      )}
    </section>
  );
}

export default function SystemPage() {
  const sim = useClinicalStore((s) => s.sim);
  const pollTick = useClinicalStore((s) => s.pollTick);
  const patients = useClinicalStore((s) => s.patients);
  /** Demo deterioration target: highest-risk active patient, never a
   *  hardcoded ID — turnover can discharge the backend's showcase patient. */
  const showcase = useMemo(() => selectShowcasePatient(Object.values(patients)), [patients]);
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const { resetting, resetProgress } = useResetFlow(setNotice);

  useEffect(() => {
    let cancelled = false;
    api.systemStatus().then((d) => !cancelled && setStatus(d)).catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [sim?.status, sim?.mode, pollTick]);

  const control = async (fn: () => Promise<unknown>, okMsg: string) => {
    setBusy(true);
    setNotice(null);
    try {
      await fn();
      setNotice({ kind: "ok", text: okMsg });
      setStatus(await api.systemStatus());
    } catch (e) {
      setNotice({ kind: "err", text: demoErrorMessage(e) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="font-display text-[22px] font-bold tracking-tight text-fog-100">System</h1>
        <p className="text-[13px] text-fog-400">
          Operational health of the prototype — services, simulation control and the audit log.
        </p>
      </div>

      <MonitoringPanel />

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <section className="panel overflow-hidden">
          <div className="border-b border-line px-5 py-3.5">
            <h2 className="font-display text-[15px] font-semibold text-fog-100">Services</h2>
          </div>
          {!status ? (
            <div className="space-y-2 p-5">
              {[...Array(5)].map((_, i) => (
                <Skeleton key={i} className="h-[52px]" />
              ))}
            </div>
          ) : (
            <ul className="divide-y divide-line/60">
              {status.services.map((svc) => (
                <li key={svc.name} className="flex items-center gap-3 px-5 py-3">
                  <span className={`h-2 w-2 shrink-0 rounded-full ${
                    svc.status === "ERROR" ? "bg-critical" : svc.status === "PAUSED" ? "bg-moderate" : "bg-low"
                  }`} />
                  <span className="min-w-0">
                    <span className="block text-[13.5px] font-medium text-fog-100">{svc.name}</span>
                    <span className="block truncate text-xs text-fog-500">{svc.detail}</span>
                  </span>
                  <span className="ml-auto text-[11px] font-semibold tracking-wide text-fog-300">
                    {svc.status}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <div className="border-t border-line px-5 py-3 text-xs text-fog-500">
            {status?.data_label ?? "SIMULATED CLINICAL DATA"} · {status?.prototype_label ?? ""}
          </div>
        </section>

        <div className="space-y-4">
          <DemoAccessPanel />
          <SpeedControl />
          <section className="panel p-5">
            <h2 className="font-display text-[15px] font-semibold text-fog-100">Simulation Control</h2>
            <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-[13px]">
              <dt className="text-fog-500">Status</dt>
              <dd className="text-right font-medium text-fog-100">{sim?.status ?? "—"}</dd>
              <dt className="text-fog-500">Mode</dt>
              <dd className="text-right font-medium text-fog-100">{sim?.mode ?? "—"}</dd>
              <dt className="text-fog-500">Simulation speed</dt>
              <dd className="tnum text-right font-medium text-fog-100">
                {sim ? `${sim.speed_multiplier}×` : "—"}
              </dd>
              <dt className="text-fog-500">Throughput note</dt>
              <dd className="text-right text-[12px] leading-relaxed text-fog-400">
                Configured rate — actual pace varies with pass processing time and hosting conditions
              </dd>
              <dt className="text-fog-500">Simulated clock</dt>
              <dd className="tnum text-right font-medium text-fog-100">{fmtClock(sim?.sim_time, true)}</dd>
              <dt className="text-fog-500">Patients streaming</dt>
              <dd className="tnum text-right font-medium text-fog-100">{sim?.patient_count ?? "—"}</dd>
            </dl>
            {notice && (
              <p
                aria-live="polite"
                className={`mt-3 rounded-lg border px-3 py-2 text-[13px] leading-relaxed ${
                  notice.kind === "ok"
                    ? "border-low/40 bg-low/10 text-fog-200"
                    : "border-critical/40 bg-critical/10 text-fog-200"
                }`}
              >
                {notice.text}
              </p>
            )}
            <div className="mt-4 grid grid-cols-2 gap-2">
              <Button variant="primary" disabled={busy || resetting} onClick={() => control(() => api.demoStart(), "Event demo active — safe mode, no data deleted.")}>
                <Zap size={14} /> Start Event Demo
              </Button>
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
                onClick={() => showcase && control(() => api.deteriorate(showcase.display_id), `Simulated deterioration triggered for ${showcase.display_id}.`)}
              >
                <Zap size={14} /> Deteriorate {showcase?.display_id ?? "—"}
              </Button>
              <Button variant="secondary" disabled={busy || resetting} onClick={() => control(() => api.demoStop(), "Event demo ended — returned to standard mode.")}>
                End Demo
              </Button>
            </div>
            <p className="mt-2 text-[10px] leading-relaxed text-fog-500">
              ⚠️ SIMULATED TEST ACTION: Deterioration triggers are synthetic scenarios for demonstration.
              In real hospital deployment, vital changes come from actual bedside monitors and lab/EHR feeds.
            </p>
            {resetting && (
              <p className="mt-3 flex items-center gap-2 text-xs font-medium text-fog-300" aria-live="polite">
                <span className="h-2 w-2 animate-pulse rounded-full bg-moderate" />
                Resetting simulation — the virtual hospital is being rebuilt
                {resetProgress ? ` (${resetProgress})` : ""}. Controls are
                disabled until it completes.
              </p>
            )}
            <p className="mt-3 text-xs leading-relaxed text-fog-500">
              Reset restores the exact seeded starting state, so every judging run is
              identical and repeatable. Deterioration is generated by the simulator and
              scored by the real risk engine — never scripted in the interface.
            </p>
          </section>

          <section className="panel overflow-hidden">
            <div className="border-b border-line px-5 py-3.5">
              <h2 className="font-display text-[15px] font-semibold text-fog-100">Audit Log</h2>
            </div>
            {!status || status.recent_audit.length === 0 ? (
              <EmptyState title="No audit events yet" />
            ) : (
              <ul className="max-h-[380px] divide-y divide-line/60 overflow-y-auto">
                {status.recent_audit.map((entry, i) => (
                  <li key={i} className="flex items-baseline gap-3 px-5 py-2.5">
                    <span className="tnum shrink-0 text-xs text-fog-500">
                      {fmtClock(entry.timestamp, true)}
                    </span>
                    <span className="text-[13px] font-medium text-fog-100">
                      {entry.event_type.replace(/_/g, " ")}
                    </span>
                    <span className="ml-auto shrink-0 text-xs text-fog-500">{entry.actor}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
