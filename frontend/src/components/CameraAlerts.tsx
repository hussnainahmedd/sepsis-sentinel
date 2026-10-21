/** Stage 3 camera channel UI: alert modal, patient camera panel,
 *  command-centre banner, sound-arming control, and the hook that
 *  keeps the audible alarm in sync with server alert state.
 *
 * Everything here renders CAMERA_OCR data only — a parallel channel.
 * The simulator's displayed vitals are never read or altered here.
 */
import { useEffect, useState, useSyncExternalStore } from "react";
import { Link } from "react-router-dom";

import { api, demoErrorMessage } from "../services/api";
import { useClinicalStore } from "../stores/clinicalStore";
import type {
  CameraAlert, CameraReading, MonitoringState,
} from "../types/contracts";
import { alarmAudio } from "../utils/alarmAudio";
import { fmtClock } from "../utils/format";
import { cn } from "../utils/cn";

export const CAMERA_FIELD_LABELS: Record<string, { label: string; unit: string }> = {
  heart_rate: { label: "Heart rate", unit: "BPM" },
  spo2: { label: "SpO2", unit: "%" },
  systolic_bp: { label: "Systolic BP", unit: "mmHg" },
  diastolic_bp: { label: "Diastolic BP", unit: "mmHg" },
  respiratory_rate: { label: "Respiratory rate", unit: "/min" },
  temperature: { label: "Temperature", unit: "°C" },
  mean_arterial_pressure: { label: "MAP", unit: "mmHg" },
};

export const LEVEL_STYLES: Record<number, { chip: string; bar: string }> = {
  1: { chip: "bg-amber-400/15 text-amber-300 border-amber-400/40",
       bar: "from-amber-600 via-amber-400 to-amber-600" },
  2: { chip: "bg-orange-500/15 text-orange-300 border-orange-400/40",
       bar: "from-orange-700 via-orange-400 to-orange-700" },
  3: { chip: "bg-critical/15 text-critical border-critical/40",
       bar: "from-critical-deep via-critical to-critical-deep" },
};

/** Keep the audible alarm reconciled with server alert state. */
export function useCameraAlarmSync(): void {
  const cameraAlerts = useClinicalStore((s) => s.cameraAlerts);
  useEffect(() => {
    alarmAudio.sync(cameraAlerts);
  }, [cameraAlerts]);
}

/** Same reconciliation for the simulator's clinical alerts
 *  (Task 6): WebSocket events and API polling both land in the
 *  store's alerts list, so this single subscription covers both
 *  channels with no duplicate sounding. */
export function useClinicalAlarmSync(): void {
  const alerts = useClinicalStore((s) => s.alerts);
  useEffect(() => {
    alarmAudio.syncClinical(alerts);
  }, [alerts]);
}

/** Enable/disable sound. Browsers require a user gesture, so arming
 *  is always an explicit click; the state is visible at all times.
 *  Status-aware (Task 6): muted / browser-blocked / enabled /
 *  playback error all read differently, never a silent dead toggle. */
export function AlarmSoundToggle() {
  const status = useSyncExternalStore(
    (fn) => alarmAudio.subscribe(fn),
    () => alarmAudio.status(),
    () => "blocked" as const, // SSR snapshot: not yet unlocked
  );
  const armed = status === "enabled";
  return (
    <button
      type="button"
      onClick={() => (status === "enabled"
        ? alarmAudio.disarm()
        : alarmAudio.arm())}
      className={cn(
        "rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition-colors",
        armed
          ? "border-emerald-400/40 bg-emerald-400/10 text-emerald-300"
          : status === "error"
            ? "border-red-400/40 bg-red-400/10 text-red-300"
            : status === "blocked"
              ? "border-amber-400/40 bg-amber-400/10 text-amber-300"
              : "border-ink-600 bg-ink-800 text-fog-300 hover:text-fog-100",
      )}
      title={
        status === "enabled"
          ? "Alarm sound is ON for qualifying new alerts. Click to mute."
          : status === "muted"
            ? "Alarm sound is muted. Click to enable."
            : status === "error"
              ? "Audio playback hit an error. Click to retry."
              : "Sound is on but the browser has not unlocked audio " +
                "yet. Click to enable alarm audio."}
    >
      {status === "enabled" ? "🔊 Sound ON"
        : status === "muted" ? "🔇 Sound Muted"
        : status === "error" ? "🔇 Audio Error"
        : "🔇 Enable Sound"}
    </button>
  );
}

/** Presentational card for one camera alert (used by the modal). */
export function CameraAlertCard({
  alert, patientLabel, busy, error, onAcknowledge, onSilence,
  onResolve, onClose,
}: {
  alert: CameraAlert;
  patientLabel: string;
  busy?: boolean;
  error?: string | null;
  onAcknowledge?: () => void;
  onSilence?: () => void;
  onResolve?: () => void;
  onClose?: () => void;
}) {
  const style = LEVEL_STYLES[alert.level] ?? LEVEL_STYLES[1];
  return (
    <div className="w-full max-w-[680px] overflow-hidden rounded-2xl border border-ink-600 bg-ink-900 shadow-2xl">
      <div className={cn("h-[3px] bg-gradient-to-r", style.bar)} />
      <div className="p-6">
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className={cn(
                "rounded-md border px-2 py-0.5 text-[11px] font-bold tracking-wider",
                style.chip)}>
                LEVEL {alert.level} — {alert.level_label}
              </span>
              <span className="rounded-md border border-ink-600 bg-ink-800 px-2 py-0.5 text-[11px] font-semibold text-fog-300">
                CAMERA · {alert.camera_source}
              </span>
              {alert.status !== "ACTIVE" && (
                <span className="rounded-md border border-ink-600 bg-ink-800 px-2 py-0.5 text-[11px] font-semibold text-fog-300">
                  {alert.status}
                  {alert.acknowledged_by ? ` by ${alert.acknowledged_by}` : ""}
                  {alert.silenced_by ? ` by ${alert.silenced_by}` : ""}
                </span>
              )}
            </div>
            <h2 className="mt-3 font-display text-[19px] font-bold leading-snug text-fog-100">
              {alert.title}
            </h2>
            <p className="mt-1 text-[13px] text-fog-400">
              {patientLabel} · raised {fmtClock(alert.raised_at, true)} ·
              source: camera OCR (parallel channel)
            </p>
          </div>
          {onClose && (
            <button type="button" onClick={onClose} aria-label="Close"
              className="rounded-lg p-1.5 text-fog-400 transition-colors hover:bg-ink-800 hover:text-fog-100">
              ✕
            </button>
          )}
        </div>

        {alert.triggers.length > 0 && (
          <div className="mt-4 overflow-hidden rounded-xl border border-ink-700">
            <table className="w-full text-left text-[13px]">
              <thead>
                <tr className="bg-ink-800 text-fog-400">
                  <th className="px-3 py-2 font-semibold">Reading</th>
                  <th className="px-3 py-2 font-semibold">Previous → Current</th>
                  <th className="px-3 py-2 font-semibold">Triggered threshold</th>
                </tr>
              </thead>
              <tbody>
                {alert.triggers.map((t, i) => (
                  <tr key={i} className="border-t border-ink-700 text-fog-200">
                    <td className="px-3 py-2 font-semibold">
                      {CAMERA_FIELD_LABELS[t.field]?.label ?? t.field}
                    </td>
                    <td className="px-3 py-2 font-mono">
                      {t.previous != null ? `${t.previous} → ` : ""}{t.current}
                      {" "}{CAMERA_FIELD_LABELS[t.field]?.unit ?? ""}
                    </td>
                    <td className="px-3 py-2">{t.threshold}
                      <span className="block text-[11px] text-fog-400">{t.detail}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {alert.news2 && (
          <p className="mt-3 text-[13px] text-fog-300">
            <span className="font-bold text-fog-100">
              NEWS2 {alert.news2.total}
            </span>{" "}
            ({alert.news2.basis}
            {alert.news2.missing.length > 0
              ? `; not measured: ${alert.news2.missing.join(", ")}`
              : ""})
            {" — "}
            {Object.entries(alert.news2.per_parameter)
              .map(([k, v]) => `${CAMERA_FIELD_LABELS[k]?.label ?? k}: ${v}`)
              .join(" · ")}
          </p>
        )}

        <p className="mt-3 rounded-xl bg-ink-800 px-3 py-2.5 text-[13px] leading-relaxed text-fog-200">
          <span className="font-semibold text-fog-100">
            Recommended reassessment:{" "}
          </span>
          {alert.recommendation}
        </p>

        {error && (
          <p className="mt-3 text-[13px] font-medium text-critical">{error}</p>
        )}

        <div className="mt-5 flex flex-wrap items-center gap-2">
          <Link to={`/patients/${alert.patient_id}`}
            className="rounded-lg bg-ink-700 px-3.5 py-2 text-[13px] font-semibold text-fog-100 transition-colors hover:bg-ink-600">
            Open patient
          </Link>
          {alert.status === "ACTIVE" && onAcknowledge && (
            <button type="button" disabled={busy} onClick={onAcknowledge}
              className="rounded-lg bg-emerald-500/90 px-3.5 py-2 text-[13px] font-bold text-emerald-950 transition-opacity disabled:opacity-50">
              Acknowledge
            </button>
          )}
          {alert.status === "ACTIVE" && onSilence && (
            <button type="button" disabled={busy} onClick={onSilence}
              className="rounded-lg bg-amber-400/90 px-3.5 py-2 text-[13px] font-bold text-amber-950 transition-opacity disabled:opacity-50">
              Silence alarm
            </button>
          )}
          {onResolve && (
            <button type="button" disabled={busy} onClick={onResolve}
              className="rounded-lg border border-ink-500 px-3.5 py-2 text-[13px] font-semibold text-fog-200 transition-colors hover:bg-ink-700 disabled:opacity-50">
              Mark resolved
            </button>
          )}
          <span className="ml-auto text-[11px] text-fog-500">
            Research prototype — not for clinical use
          </span>
        </div>
      </div>
    </div>
  );
}

/** Connected modal: presents the store's current camera alert. */
export function CameraAlertModal() {
  const alertId = useClinicalStore((s) => s.presentingCameraAlertId);
  const alert = useClinicalStore((s) =>
    s.cameraAlerts.find((a) => a.id === s.presentingCameraAlertId) ?? null);
  const patient = useClinicalStore((s) =>
    alert ? s.patients[alert.patient_id] : undefined);
  const presentCameraAlert = useClinicalStore((s) => s.presentCameraAlert);
  const markCameraAlertSeen = useClinicalStore((s) => s.markCameraAlertSeen);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!alertId || !alert) return null;

  const close = () => {
    markCameraAlertSeen(`${alert.id}@${alert.level}`);
    presentCameraAlert(null);
  };
  const act = (fn: (id: string) => Promise<CameraAlert>) => async () => {
    setBusy(true);
    setError(null);
    try {
      await fn(alert.id);
    } catch (err) {
      setError(demoErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink-950/80 p-4 backdrop-blur-[2px]"
      role="dialog" aria-modal="true" aria-label={alert.title}>
      <CameraAlertCard
        alert={alert}
        patientLabel={
          patient
            ? `${patient.display_id} · Bed ${patient.bed} · ${patient.unit}`
            : alert.patient_id}
        busy={busy}
        error={error}
        onClose={close}
        onAcknowledge={act(api.cameraAcknowledge)}
        onSilence={act(api.cameraSilence)}
        onResolve={async () => {
          await act(api.cameraResolve)();
          close();
        }}
      />
    </div>
  );
}

/** Patient-detail panel: camera channel state for one patient. */
export function CameraPanel({
  reading, alerts, monitoringState,
}: {
  reading: CameraReading | null;
  alerts: CameraAlert[];
  /** Optional injected monitoring state (tests); defaults to the
   *  live store. */
  monitoringState?: MonitoringState | null;
}) {
  const storeMonitoring = useClinicalStore((s) => s.monitoring);
  const monitoring =
    monitoringState !== undefined ? monitoringState : storeMonitoring;
  if (monitoring?.state === "STANDBY" || reading?.channel === "STANDBY") {
    return (
      <section aria-label="Camera monitoring"
        className="rounded-2xl border border-amber-400/40 bg-amber-400/5 p-4">
        <h3 className="font-display text-[15px] font-bold text-fog-100">
          📷 Camera Monitoring (OCR)
        </h3>
        <p className="mt-2 text-[13px] font-semibold text-amber-300">
          STANDBY — monitoring is stopped
        </p>
        <p className="mt-1 text-[13px] leading-relaxed text-fog-400">
          Camera readings are paused: the agent's readings are not
          accepted, stored or evaluated while monitoring is in
          standby, and no camera alerts can fire. This is NOT a
          normal reading — start monitoring from the System page to
          resume the camera channel.
        </p>
      </section>
    );
  }
  const offline = !reading || reading.channel === "OFFLINE"
    || Object.keys(reading.values ?? {}).length === 0;
  return (
    <section aria-label="Camera monitoring"
      className="rounded-2xl border border-ink-700 bg-ink-900 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-display text-[15px] font-bold text-fog-100">
          📷 Camera Monitoring (OCR)
        </h3>
        <span className={cn(
          "rounded-md border px-2 py-0.5 text-[11px] font-bold tracking-wider",
          offline
            ? "border-ink-600 bg-ink-800 text-fog-400"
            : reading?.channel === "STALE"
              ? "border-amber-400/40 bg-amber-400/10 text-amber-300"
              : "border-emerald-400/40 bg-emerald-400/10 text-emerald-300")}>
          {offline ? "UNAVAILABLE" : reading?.channel}
        </span>
        {reading?.camera_source && (
          <span className="text-[12px] text-fog-400">
            {reading.camera_source}
            {reading.layout ? ` · ${reading.layout}` : ""}
            {reading.freshness ? ` · feed ${reading.freshness}` : ""}
          </span>
        )}
      </div>

      {offline ? (
        <p className="mt-3 text-[13px] leading-relaxed text-fog-400">
          Camera monitoring unavailable — no confirmed camera readings
          for this patient. The patient continues to be monitored by
          the simulator channel above; absent camera data is never
          treated as a normal reading.
        </p>
      ) : (
        <>
          <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
            {Object.entries(CAMERA_FIELD_LABELS).map(([field, meta]) => {
              const value = reading?.values[field];
              const status = reading?.field_status?.[field];
              return (
                <div key={field}
                  className="rounded-xl bg-ink-800 px-3 py-2">
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-fog-400">
                    {meta.label}
                  </p>
                  <p className="font-mono text-lg font-bold text-fog-100">
                    {value != null ? value : "--"}
                    <span className="ml-1 text-[11px] font-medium text-fog-400">
                      {meta.unit}
                    </span>
                  </p>
                  {status && status !== "OK" && (
                    <p className="text-[11px] font-medium text-amber-300">
                      {status}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
          {reading?.news2 && (
            <p className="mt-3 text-[13px] text-fog-300">
              Camera NEWS2:{" "}
              <span className="font-bold text-fog-100">
                {reading.news2.total}
              </span>{" "}
              ({reading.news2.basis})
            </p>
          )}
        </>
      )}

      {alerts.length > 0 && (
        <ul className="mt-3 space-y-1.5">
          {alerts.map((a) => (
            <li key={a.id}
              className="flex flex-wrap items-center gap-2 rounded-lg bg-ink-800 px-3 py-2 text-[13px] text-fog-200">
              <span className={cn(
                "rounded border px-1.5 py-0.5 text-[10px] font-bold",
                (LEVEL_STYLES[a.level] ?? LEVEL_STYLES[1]).chip)}>
                L{a.level} {a.level_label}
              </span>
              <span className="font-semibold">{a.title}</span>
              <span className="text-fog-400">
                {a.status} · {fmtClock(a.raised_at, true)}
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-[11px] text-fog-500">
        Parallel channel: camera readings are stored separately
        (source CAMERA_OCR) and never overwrite the simulator vitals
        shown above.
      </p>
    </section>
  );
}

/** Command-centre strip: every active camera alert, highest first. */
export function CameraAlertBanner({ alerts }: { alerts: CameraAlert[] }) {
  if (alerts.length === 0) return null;
  const sorted = [...alerts].sort((a, b) => b.level - a.level);
  return (
    <div aria-label="Active camera alerts" className="space-y-2">
      {sorted.map((a) => (
        <Link key={a.id} to={`/patients/${a.patient_id}`}
          className="flex flex-wrap items-center gap-2 rounded-xl border border-ink-600 bg-ink-900 px-4 py-2.5 text-[13px] text-fog-200 transition-colors hover:bg-ink-800">
          <span className={cn(
            "rounded border px-1.5 py-0.5 text-[10px] font-bold",
            (LEVEL_STYLES[a.level] ?? LEVEL_STYLES[1]).chip)}>
            L{a.level} {a.level_label}
          </span>
          <span className="font-bold text-fog-100">{a.title}</span>
          <span className="text-fog-400">
            {a.patient_id} · camera {a.camera_source} · {a.status} ·{" "}
            {fmtClock(a.raised_at, true)}
          </span>
        </Link>
      ))}
    </div>
  );
}
