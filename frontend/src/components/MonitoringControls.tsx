/**
 * Manual monitoring controls — the master Start/Stop switch,
 * shared by the System page panel, the prominent Command Center
 * card, and the patient-view standby banner.
 *
 * The state is owned by the BACKEND (persisted server-side);
 * these components only display it and ask. No frontend state can
 * start generation by itself, and every browser tab acts on the
 * same single server-side session + worker.
 */
import { useEffect, useState } from "react";
import { Activity, Pause, Play } from "lucide-react";
import { api, demoErrorMessage } from "../services/api";
import { useClinicalStore } from "../stores/clinicalStore";
import type { MonitoringState } from "../types/contracts";
import { Button } from "./ui";
import { fmtClock } from "../utils/format";
import { cn } from "../utils/cn";

/** Shared start/stop action state (busy, two-step stop confirm,
 *  notice line). */
export function useMonitoringActions() {
  const setMonitoring = useClinicalStore((s) => s.setMonitoring);
  const [busy, setBusy] = useState(false);
  const [confirmingStop, setConfirmingStop] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const act = async (
    fn: () => Promise<MonitoringState>, ok: string,
  ) => {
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
  const start = () => act(() => api.monitoringStart(),
                          "Monitoring started.");
  const stop = () => act(() => api.monitoringStop(),
                         "Monitoring stopped — standby.");
  return { busy, confirmingStop, setConfirmingStop, notice, start, stop };
}

/** Elapsed session time (HH:MM:SS), ticking while ACTIVE. The
 *  start timestamp and "now" are read in the same local frame, so
 *  the naive-UTC server timestamp yields a correct difference. */
export function useElapsed(monitoring: MonitoringState | null) {
  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    if (monitoring?.state !== "RUNNING" || !monitoring.last_started_at) {
      return;
    }
    const t = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [monitoring?.state, monitoring?.last_started_at]);
  if (monitoring?.state !== "RUNNING" || !monitoring.last_started_at) {
    return null;
  }
  const startMs = new Date(monitoring.last_started_at).getTime();
  if (Number.isNaN(startMs)) return null;
  const secs = Math.max(0, Math.floor((nowMs - startMs) / 1000));
  const hh = String(Math.floor(secs / 3600)).padStart(2, "0");
  const mm = String(Math.floor((secs % 3600) / 60)).padStart(2, "0");
  const ss = String(secs % 60).padStart(2, "0");
  return `${hh}:${mm}:${ss}`;
}

type DisplayStatus = "ACTIVE" | "STANDBY" | "ERROR";

function displayStatus(
  monitoring: MonitoringState | null | undefined,
): DisplayStatus {
  if (!monitoring) return "ERROR";
  return monitoring.state === "RUNNING" ? "ACTIVE" : "STANDBY";
}

const STATUS_STYLES: Record<DisplayStatus, string> = {
  ACTIVE: "bg-emerald-500/15 text-emerald-300",
  STANDBY: "bg-amber-500/15 text-amber-300",
  ERROR: "bg-red-500/15 text-red-300",
};
const DOT_STYLES: Record<DisplayStatus, string> = {
  ACTIVE: "bg-emerald-400",
  STANDBY: "bg-amber-400",
  ERROR: "bg-red-400",
};

/** Prominent monitoring control for the main dashboard. */
export function MonitoringControlCard({
  state,
}: {
  /** Optional injected state (tests); defaults to the live store. */
  state?: MonitoringState | null;
} = {}) {
  const storeMonitoring = useClinicalStore((s) => s.monitoring);
  const monitoring = state !== undefined ? state : storeMonitoring;
  const { busy, confirmingStop, setConfirmingStop, notice, start, stop } =
    useMonitoringActions();
  const elapsed = useElapsed(monitoring ?? null);
  const status = displayStatus(monitoring);
  const running = status === "ACTIVE";

  return (
    <section
      aria-label="Monitoring control"
      className="panel flex flex-wrap items-center gap-x-5 gap-y-3 p-4"
    >
      <div className="flex items-center gap-3">
        <span
          className={cn(
            "inline-flex items-center gap-2 rounded-full px-3 py-1.5 text-[13px] font-bold tracking-wide",
            STATUS_STYLES[status],
          )}
          role="status"
        >
          <span className={cn("h-2 w-2 rounded-full", DOT_STYLES[status])} />
          {status === "ACTIVE"
            ? "MONITORING ACTIVE"
            : status === "STANDBY"
              ? "STANDBY"
              : "STATUS ERROR"}
        </span>
        <div className="leading-tight">
          <p className="flex items-center gap-1.5 font-display text-[14px] font-semibold text-fog-100">
            <Activity size={14} /> Monitoring Control
          </p>
          <p className="text-[11px] text-fog-500">
            Simulated hospital demonstration — not a clinical safety
            mechanism
          </p>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-[12px] text-fog-400">
        {monitoring?.last_started_at && (
          <span>
            Started:{" "}
            <strong className="text-fog-200">
              {fmtClock(monitoring.last_started_at)}
            </strong>
          </span>
        )}
        {elapsed && (
          <span>
            Session elapsed:{" "}
            <strong className="tnum text-fog-200">{elapsed}</strong>
          </span>
        )}
        {monitoring?.last_stopped_at && !running && (
          <span>
            Last stopped:{" "}
            <strong className="text-fog-200">
              {fmtClock(monitoring.last_stopped_at)}
            </strong>
          </span>
        )}
        {typeof monitoring?.observations_saved === "number" && (
          <span>
            Observations saved:{" "}
            <strong className="tnum text-fog-200">
              {monitoring.observations_saved.toLocaleString()}
            </strong>
            {monitoring.retention_max_observations ? (
              <span className="text-fog-500">
                {" "}
                / cap {monitoring.retention_max_observations
                  .toLocaleString()}
              </span>
            ) : null}
          </span>
        )}
        {status === "ERROR" && (
          <span className="text-red-300">
            Monitoring status unavailable — check the backend
            connection. Generation state is unknown, not assumed.
          </span>
        )}
        {status === "STANDBY" && (
          <span>
            No data is being generated or stored while in standby.
          </span>
        )}
      </div>

      <div className="ml-auto flex flex-wrap items-center gap-2">
        {!running && status !== "ERROR" && (
          <Button variant="primary" disabled={busy} onClick={start}>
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
            <span className="text-[12px] text-amber-300">
              Stop all monitoring and data generation?
            </span>
            <Button variant="primary" disabled={busy} onClick={stop}>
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
        <p className="w-full text-xs text-fog-500" aria-live="polite">
          {notice}
        </p>
      )}
    </section>
  );
}

/** Slim standby banner for patient views: the operator sees — and
 *  can end — the standby state without leaving the patient. */
export function MonitoringStandbyBanner({
  state,
}: {
  state?: MonitoringState | null;
} = {}) {
  const storeMonitoring = useClinicalStore((s) => s.monitoring);
  const monitoring = state !== undefined ? state : storeMonitoring;
  const { busy, notice, start } = useMonitoringActions();
  if (!monitoring || monitoring.state !== "STANDBY") return null;
  return (
    <div
      role="status"
      className="flex flex-wrap items-center gap-3 rounded-xl border border-amber-400/40 bg-amber-400/10 px-4 py-2.5"
    >
      <p className="text-[13px] text-amber-200">
        <strong>STANDBY — monitoring is stopped.</strong> No new
        observations, predictions or camera readings are being
        generated or saved. Historical data below is preserved.
      </p>
      <Button variant="primary" disabled={busy} onClick={start}>
        <Play size={13} /> Start Monitoring
      </Button>
      {notice && (
        <span className="text-xs text-fog-400" aria-live="polite">
          {notice}
        </span>
      )}
    </div>
  );
}
