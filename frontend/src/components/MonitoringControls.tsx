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
import { useEffect, useRef, useState } from "react";
import { Activity, KeyRound, Pause, Play } from "lucide-react";
import {
  api, demoErrorMessage, DemoAccessDeniedError, DemoTokenRequiredError,
} from "../services/api";
import { setDemoToken } from "../services/demoToken";
import { useClinicalStore } from "../stores/clinicalStore";
import type { MonitoringState } from "../types/contracts";
import { Button } from "./ui";
import { fmtClock } from "../utils/format";
import { cn } from "../utils/cn";

/** Shared start/stop action state (busy, two-step stop confirm,
 *  notice line, Demo Access token recovery).
 *
 *  Token recovery (2026-10-21 production failure): Stop Monitoring
 *  failed with "Demo access token required" whenever the operator's
 *  current tab had no token in sessionStorage — the token is
 *  per-tab by design, and the only entry UI lived on the System
 *  page, so the Command Center action was a dead end. Now a missing
 *  or rejected token surfaces an inline prompt (DemoTokenPrompt)
 *  that saves through the SAME sessionStorage mechanism and retries
 *  the pending action. The token is never hardcoded, persisted
 *  beyond the session, or rendered back. */
export function useMonitoringActions() {
  const setMonitoring = useClinicalStore((s) => s.setMonitoring);
  const [busy, setBusy] = useState(false);
  const [confirmingStop, setConfirmingStop] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [tokenIssue, setTokenIssue] =
    useState<"required" | "denied" | null>(null);
  const pendingRef = useRef<"start" | "stop" | null>(null);

  const act = async (
    fn: () => Promise<MonitoringState>, ok: string,
    action: "start" | "stop",
  ) => {
    if (busy) return; // hard guard: no duplicate in-flight requests
    setBusy(true);
    setNotice(null);
    try {
      const m = await fn();
      setMonitoring(m);
      setConfirmingStop(false);
      setTokenIssue(null);
      pendingRef.current = null;
      setNotice(ok);
    } catch (e) {
      if (e instanceof DemoTokenRequiredError) {
        pendingRef.current = action;
        setTokenIssue("required");
        setNotice(
          "Demo access token required — enter it below to continue.");
      } else if (e instanceof DemoAccessDeniedError) {
        pendingRef.current = action;
        setTokenIssue("denied");
        setNotice(
          "The saved demo token was rejected — re-enter it below " +
          "to retry.");
      } else {
        setNotice(`Failed: ${demoErrorMessage(e)}`);
      }
    } finally {
      setBusy(false);
    }
  };
  const start = () => act(() => api.monitoringStart(),
                          "Monitoring started.", "start");
  const stop = () => act(() => api.monitoringStop(),
                         "Monitoring stopped — standby.", "stop");
  /** Save the token via the existing sessionStorage mechanism and
   *  retry whichever action asked for it. */
  const submitToken = (token: string) => {
    if (!setDemoToken(token)) {
      setNotice("Enter the demo token to continue.");
      return;
    }
    const action = pendingRef.current;
    if (action === "stop") void stop();
    else if (action === "start") void start();
  };
  const dismissToken = () => {
    setTokenIssue(null);
    pendingRef.current = null;
  };
  return {
    busy, confirmingStop, setConfirmingStop, notice, start, stop,
    tokenIssue, submitToken, dismissToken,
  };
}

/** Inline Demo Access token entry shown where a Start/Stop action
 *  needs it. Password field; the value is handed to the existing
 *  sessionStorage saver and never rendered back or stored elsewhere. */
export function DemoTokenPrompt({
  issue, busy, onSubmit, onDismiss,
}: {
  issue: "required" | "denied";
  busy: boolean;
  onSubmit: (token: string) => void;
  onDismiss: () => void;
}) {
  const [value, setValue] = useState("");
  return (
    <form
      className="flex w-full flex-wrap items-center gap-2 rounded-lg border border-sky-400/40 bg-sky-400/10 px-3 py-2"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(value);
      }}
    >
      <p className="flex w-full items-center gap-1.5 text-[12px] text-sky-200">
        <KeyRound size={13} />
        {issue === "denied"
          ? "The demo token was rejected by the backend. Re-enter the " +
            "current DEMO_TOKEN to retry."
          : "This control needs the Demo Access token — the DEMO_TOKEN " +
            "configured on the backend service."}
        <span className="text-sky-300/80">
          Stored only for this browser tab session, never displayed
          again.
        </span>
      </p>
      <input
        type="password"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder="Demo access token"
        autoComplete="off"
        aria-label="Demo access token"
        className="min-w-52 flex-1 rounded-md border border-fog-700 bg-ink-900 px-2.5 py-1.5 text-[13px] text-fog-100"
      />
      <Button type="submit" variant="primary"
              disabled={busy || !value.trim()}>
        Save token &amp; retry
      </Button>
      <Button type="button" variant="secondary" disabled={busy}
              onClick={onDismiss}>
        Cancel
      </Button>
    </form>
  );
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
  const {
    busy, notice, start, stop, tokenIssue, submitToken, dismissToken,
  } = useMonitoringActions();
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
        {monitoring?.retention_passes ? (
          <span>
            Retention:{" "}
            <strong className="text-fog-200">
              newest {monitoring.retention_passes} passes kept
            </strong>{" "}
            <span className="text-fog-500">
              (complete passes only — storage stays bounded)
            </span>
          </span>
        ) : null}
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
        {running && (
          <Button
            variant="secondary"
            disabled={busy}
            onClick={stop}
          >
            <Pause size={14} /> Stop Monitoring
          </Button>
        )}
      </div>
      {notice && (
        <p className="w-full text-xs text-fog-500" aria-live="polite">
          {notice}
        </p>
      )}
      {tokenIssue && (
        <DemoTokenPrompt issue={tokenIssue} busy={busy}
                         onSubmit={submitToken}
                         onDismiss={dismissToken} />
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
  const { busy, notice, start, tokenIssue, submitToken, dismissToken } =
    useMonitoringActions();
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
      {tokenIssue && (
        <DemoTokenPrompt issue={tokenIssue} busy={busy}
                         onSubmit={submitToken}
                         onDismiss={dismissToken} />
      )}
    </div>
  );
}
