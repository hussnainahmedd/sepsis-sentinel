import type { ClinicalAlert, Patient } from "../types/contracts";
import { alertLabel, fmtAgo, fmtClock, fmtVital } from "../utils/format";
import { cn } from "../utils/cn";
import { WaveformCanvas } from "./WaveformCanvas";

/**
 * Bedside Monitor — a hospital-style multiparameter display for one
 * patient, rendered entirely from the existing clinical store state.
 *
 * CRITICAL ARCHITECTURE RULE: this monitor is SIMULATOR-DRIVEN. It only
 * ever displays backend patient state (Virtual Hospital Simulator via
 * the WebSocket store). Camera OCR readings belong to a separate input
 * channel in later V2 stages and are NEVER fed back into this display —
 * that separation prevents circular data feedback when a camera reads
 * this screen during the physical demonstration.
 *
 * The waveforms are synthetic illustrations computed from the patient's
 * current simulated rates (utils/waveforms) — not measured ECG/pleth/
 * respiration signals — and are labeled as such on screen.
 */

export const MONITOR_COLORS = {
  ecg: "#3dff73",
  spo2: "#38c8ff",
  resp: "#ffd23e",
  nibp: "#ff6b6b",
  temp: "#ffa94d",
} as const;

const SEVERITY_RANK = { MODERATE: 1, HIGH: 2, CRITICAL: 3 } as const;
const ACTIVE_STATUSES = new Set(["NEW", "ACKNOWLEDGED", "ESCALATED"]);

/** The patient's most severe active alert (for the monitor banner). */
export function topActiveAlert(
  alerts: ClinicalAlert[],
  displayId: string,
): ClinicalAlert | null {
  let best: ClinicalAlert | null = null;
  for (const a of alerts) {
    if (a.patient_id !== displayId || !ACTIVE_STATUSES.has(a.status)) continue;
    if (!best || SEVERITY_RANK[a.severity] > SEVERITY_RANK[best.severity]) {
      best = a;
    }
  }
  return best;
}

export interface BedsideMonitorProps {
  patient: Patient;
  simTime: string | null;
  connected: boolean;
  /** True when no fresh data has arrived recently (watchdog threshold). */
  stale: boolean;
  /** Highest-severity active alert for this patient, if any. */
  activeAlert: ClinicalAlert | null;
  /** OCR-friendly layout: fixed positions, huge digits, no animation. */
  ocrMode?: boolean;
  /** Scale up for the dedicated full-screen view. */
  fullScreen?: boolean;
}

function valueText(v: number | null | undefined, digits = 0): string {
  return v === null || v === undefined ? "--" : fmtVital(v, digits);
}

function Header({ patient, simTime, connected, stale }: BedsideMonitorProps) {
  const v = patient.vitals;
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-white/10 px-4 py-2.5">
      <div className="flex items-baseline gap-3">
        <span className="font-display text-lg font-bold tracking-wide text-white">
          {patient.bed}
        </span>
        <span className="text-sm font-medium text-white/60">
          {patient.display_id} · {patient.unit}
        </span>
        <span
          className={cn(
            "rounded px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wider",
            patient.status === "MONITORING"
              ? "bg-emerald-500/20 text-emerald-300"
              : "bg-white/10 text-white/50",
          )}
        >
          {patient.status}
        </span>
      </div>
      <div className="flex items-center gap-3 text-xs text-white/60">
        <span className="flex items-center gap-1.5">
          <span
            className={cn(
              "h-2 w-2 rounded-full",
              !connected ? "bg-red-500" : stale ? "bg-amber-400" : "bg-emerald-400",
            )}
          />
          {!connected ? "OFFLINE" : stale ? "STALE" : "LIVE"}
        </span>
        <span className="tnum">
          Last update {fmtAgo(patient.last_update, simTime)} ·{" "}
          {fmtClock(patient.last_update, true)}
        </span>
        {v?.data_quality === "MISSING" && (
          <span className="font-semibold text-amber-300">SENSOR FEED INTERRUPTED</span>
        )}
      </div>
    </div>
  );
}

function AlarmBanner({ alert, ocrMode }: { alert: ClinicalAlert; ocrMode?: boolean }) {
  const critical = alert.severity === "CRITICAL";
  return (
    <div
      role="alert"
      className={cn(
        "flex items-center justify-between px-4 py-2 text-sm font-bold tracking-wide",
        critical ? "bg-red-600 text-white" : "bg-amber-500 text-black",
        critical && !ocrMode && "animate-pulse",
      )}
    >
      <span>
        {alert.severity} ALERT — {alertLabel(alert.trigger_reason)}
      </span>
      <span className="tnum">Risk {Math.round(alert.risk_probability)}%</span>
    </div>
  );
}

function StaleStrip({ connected, stale }: { connected: boolean; stale: boolean }) {
  if (connected && !stale) return null;
  return (
    <div className="bg-amber-500/15 px-4 py-1.5 text-center text-xs font-semibold tracking-wide text-amber-300">
      {!connected
        ? "MONITOR OFFLINE — live connection lost, showing last known values"
        : "STALE DATA — no fresh update received, showing last known values"}
    </div>
  );
}

interface RowProps {
  label: string;
  sub: string;
  color: string;
  kind: "ecg" | "pleth" | "resp";
  rate: number | null;
  value: string;
  unit: string;
  missing: boolean;
  fullScreen?: boolean;
}

function WaveRow({ label, sub, color, kind, rate, value, unit, missing, fullScreen }: RowProps) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_180px] items-stretch border-b border-white/5 sm:grid-cols-[minmax(0,1fr)_210px]">
      <div className="relative min-w-0 px-2 py-1">
        <span
          className="absolute left-3 top-1.5 z-10 text-[11px] font-bold tracking-widest"
          style={{ color }}
        >
          {label}
        </span>
        <WaveformCanvas
          kind={kind}
          rate={rate}
          color={color}
          height={fullScreen ? 118 : 68}
          label={`${label} waveform (simulated illustration)`}
        />
      </div>
      <div className="flex flex-col justify-center px-3 py-1" style={{ color }}>
        <span className="text-[11px] font-bold tracking-widest opacity-80">
          {label} <span className="font-medium normal-case opacity-60">{sub}</span>
        </span>
        <span
          className={cn(
            "tnum font-mono font-bold leading-none",
            fullScreen ? "text-[76px]" : "text-[54px]",
          )}
        >
          {value}
        </span>
        <span className="text-[11px] font-semibold tracking-wider opacity-70">
          {missing ? "NO SIGNAL" : unit}
        </span>
      </div>
    </div>
  );
}

function VitalTile({
  label,
  value,
  unit,
  color,
  missing,
  fullScreen,
}: {
  label: string;
  value: string;
  unit: string;
  color: string;
  missing: boolean;
  fullScreen?: boolean;
}) {
  return (
    <div className="flex flex-col justify-center px-4 py-2" style={{ color }}>
      <span className="text-[11px] font-bold tracking-widest opacity-80">{label}</span>
      <span
        className={cn(
          "tnum font-mono font-bold leading-none",
          fullScreen ? "text-[64px]" : "text-[44px]",
        )}
      >
        {value}
      </span>
      <span className="text-[11px] font-semibold tracking-wider opacity-70">
        {missing ? "NO SIGNAL" : unit}
      </span>
    </div>
  );
}

/** OCR-friendly mode: fixed grid, huge plain digits, stable positions,
 *  no waveforms, no animation — built for camera ROI calibration. */
function OcrLayout({ patient }: { patient: Patient }) {
  const v = patient.vitals;
  const tiles: {
    vital: string;
    label: string;
    value: string;
    unit: string;
    color: string;
  }[] = [
    {
      vital: "heart_rate",
      label: "HEART RATE",
      value: valueText(v?.heart_rate),
      unit: "BPM",
      color: MONITOR_COLORS.ecg,
    },
    {
      vital: "spo2",
      label: "SPO2",
      value: valueText(v?.spo2),
      unit: "%",
      color: MONITOR_COLORS.spo2,
    },
    {
      vital: "blood_pressure",
      label: "BLOOD PRESSURE",
      value:
        v?.systolic_bp == null || v?.diastolic_bp == null
          ? "--/--"
          : `${fmtVital(v.systolic_bp)}/${fmtVital(v.diastolic_bp)}`,
      unit: "MMHG",
      color: MONITOR_COLORS.nibp,
    },
    {
      vital: "respiratory_rate",
      label: "RESP RATE",
      value: valueText(v?.respiratory_rate),
      unit: "/MIN",
      color: MONITOR_COLORS.resp,
    },
    {
      vital: "temperature",
      label: "TEMPERATURE",
      value: valueText(v?.temperature, 1),
      unit: "°C",
      color: MONITOR_COLORS.temp,
    },
    {
      vital: "mean_arterial_pressure",
      label: "MAP",
      value: valueText(v?.mean_arterial_pressure),
      unit: "MMHG",
      color: MONITOR_COLORS.nibp,
    },
  ];
  return (
    <div className="grid grid-cols-2 lg:grid-cols-3" data-ocr-grid>
      {tiles.map((t) => (
        <div
          key={t.vital}
          data-vital={t.vital}
          className="flex h-44 flex-col justify-between border border-white/10 px-5 py-4 lg:h-52"
          style={{ color: t.color }}
        >
          <span className="text-base font-bold tracking-widest">{t.label}</span>
          <span className="tnum font-mono text-[84px] font-bold leading-none lg:text-[104px]">
            {t.value}
          </span>
          <span className="text-sm font-semibold tracking-wider opacity-80">{t.unit}</span>
        </div>
      ))}
    </div>
  );
}

export function BedsideMonitor(props: BedsideMonitorProps) {
  const { patient, activeAlert, ocrMode, fullScreen } = props;
  const v = patient.vitals;

  return (
    <div
      data-testid="bedside-monitor"
      className="overflow-hidden rounded-xl bg-black font-sans text-white ring-1 ring-white/15"
    >
      <Header {...props} />
      {activeAlert && <AlarmBanner alert={activeAlert} ocrMode={ocrMode} />}
      <StaleStrip connected={props.connected} stale={props.stale} />

      {ocrMode ? (
        <OcrLayout patient={patient} />
      ) : (
        <>
          <WaveRow
            label="ECG"
            sub="Heart Rate"
            color={MONITOR_COLORS.ecg}
            kind="ecg"
            rate={v?.heart_rate ?? null}
            value={valueText(v?.heart_rate)}
            unit="BPM"
            missing={v?.heart_rate == null}
            fullScreen={fullScreen}
          />
          <WaveRow
            label="SpO₂"
            sub="Pulse Ox."
            color={MONITOR_COLORS.spo2}
            kind="pleth"
            rate={v?.heart_rate ?? null}
            value={valueText(v?.spo2)}
            unit="%"
            missing={v?.spo2 == null}
            fullScreen={fullScreen}
          />
          <WaveRow
            label="RESP"
            sub="Respiration"
            color={MONITOR_COLORS.resp}
            kind="resp"
            rate={v?.respiratory_rate ?? null}
            value={valueText(v?.respiratory_rate)}
            unit="BREATHS/MIN"
            missing={v?.respiratory_rate == null}
            fullScreen={fullScreen}
          />
          <div className="grid grid-cols-2 divide-x divide-white/5">
            <VitalTile
              label="NIBP"
              value={
                v?.systolic_bp == null || v?.diastolic_bp == null
                  ? "--/--"
                  : `${fmtVital(v.systolic_bp)}/${fmtVital(v.diastolic_bp)}`
              }
              unit={`MMHG · MAP ${valueText(v?.mean_arterial_pressure)}`}
              color={MONITOR_COLORS.nibp}
              missing={v?.systolic_bp == null || v?.diastolic_bp == null}
              fullScreen={fullScreen}
            />
            <VitalTile
              label="TEMP"
              value={valueText(v?.temperature, 1)}
              unit="°C"
              color={MONITOR_COLORS.temp}
              missing={v?.temperature == null}
              fullScreen={fullScreen}
            />
          </div>
        </>
      )}

      <p className="border-t border-white/10 px-4 py-2 text-center text-[11px] leading-relaxed text-white/45">
        SIMULATED MONITOR — values from the Virtual Hospital Simulator
        {ocrMode
          ? " · OCR MODE: fixed reading positions"
          : " · Waveforms are simulated illustrations, not measured ECG signals"}
        {" "}· Research Prototype — Not for Clinical Use
      </p>
    </div>
  );
}
