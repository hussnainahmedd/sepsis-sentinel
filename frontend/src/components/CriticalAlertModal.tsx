import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, CheckCircle2, X } from "lucide-react";
import { api, demoErrorMessage } from "../services/api";
import { useClinicalStore } from "../stores/clinicalStore";
import { fmtAgo, fmtVital, alertLabel, RECOMMENDED_ACTION } from "../utils/format";
import { useAnimatedNumber } from "./ui";

/** Full-screen critical deterioration alert — appears once per alert,
 *  only for backend-generated CRITICAL alerts. */
export function CriticalAlertModal() {
  const navigate = useNavigate();
  const presentingId = useClinicalStore((s) => s.presentingAlertId);
  const alerts = useClinicalStore((s) => s.alerts);
  const patients = useClinicalStore((s) => s.patients);
  const simTime = useClinicalStore((s) => s.sim?.sim_time ?? null);
  const presentAlert = useClinicalStore((s) => s.presentAlert);
  const markSeen = useClinicalStore((s) => s.markAlertSeen);
  const [actionError, setActionError] = useState<string | null>(null);

  const alert = alerts.find((a) => a.id === presentingId) ?? null;
  const patient = alert ? patients[alert.patient_id] : null;
  const animatedRisk = useAnimatedNumber(alert?.risk_probability ?? 0);

  useEffect(() => {
    if (alert && (alert.status !== "NEW" || alert.severity !== "CRITICAL")) {
      presentAlert(null);
    }
  }, [alert, presentAlert]);

  if (!alert) return null;

  const dismiss = () => {
    markSeen(alert.id);
    presentAlert(null);
  };

  const act = async (fn: () => Promise<unknown>, after?: () => void) => {
    setActionError(null);
    try {
      await fn();
    } catch (e) {
      // Keep the modal open so the failure is visible instead of vanishing.
      setActionError(demoErrorMessage(e));
      return;
    }
    markSeen(alert.id);
    presentAlert(null);
    after?.();
  };

  const v = patient?.vitals;
  const vitalCells: [string, string][] = [
    ["Heart Rate", `${fmtVital(v?.heart_rate)} /min`],
    ["Resp. Rate", `${fmtVital(v?.respiratory_rate)} /min`],
    ["Blood Pressure", `${fmtVital(v?.systolic_bp)}/${fmtVital(v?.diastolic_bp)} mmHg`],
    ["SpO₂", `${fmtVital(v?.spo2)} %`],
    ["Temperature", `${fmtVital(v?.temperature, 1)} °C`],
    ["MAP", `${fmtVital(v?.mean_arterial_pressure)} mmHg`],
  ];

  return (
    <AnimatePresence>
      <motion.div
        key="overlay"
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        className="fixed inset-0 z-50 flex items-center justify-center bg-ink-950/80 p-4 backdrop-blur-[2px]"
        role="alertdialog"
        aria-modal="true"
        aria-label="Critical deterioration alert"
      >
        <motion.div
          initial={{ opacity: 0, y: 16, scale: 0.985 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: 8, scale: 0.99 }}
          transition={{ type: "spring", stiffness: 380, damping: 30 }}
          className="w-full max-w-[640px] overflow-hidden rounded-2xl border border-critical/40 bg-ink-900 shadow-2xl"
        >
          <div className="h-[3px] bg-gradient-to-r from-critical-deep via-critical to-critical-deep" />
          <div className="p-6">
            <div className="flex items-start justify-between">
              <div className="flex items-center gap-2.5">
                <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-critical/15 text-critical">
                  <AlertTriangle size={18} />
                </span>
                <div>
                  <h2 className="font-display text-[17px] font-bold tracking-wide text-fog-100">
                    CRITICAL DETERIORATION ALERT
                  </h2>
                  <p className="text-xs text-fog-400">
                    Generated {fmtAgo(alert.created_at, simTime)} · {alertLabel(alert.trigger_reason)}
                  </p>
                </div>
              </div>
              <button
                onClick={dismiss}
                className="rounded-lg p-1.5 text-fog-400 transition-colors hover:bg-ink-800 hover:text-fog-100"
                aria-label="Dismiss alert"
              >
                <X size={17} />
              </button>
            </div>

            <div className="mt-5 flex flex-wrap items-end justify-between gap-4">
              <div>
                <p className="text-[15px] font-semibold text-fog-100">
                  Patient {alert.patient_id} · {alert.bed} · {alert.unit}
                </p>
                <p className="mt-0.5 text-[13px] text-fog-400">
                  {patient ? `${patient.age_group} · ${patient.sex}` : ""}
                </p>
              </div>
              <div className="text-right">
                <p className="tnum font-display text-[44px] font-bold leading-none text-critical">
                  {Math.round(animatedRisk)}
                  <span className="text-[20px] text-fog-400">%</span>
                </p>
                <p className="mt-1 text-[11px] font-medium uppercase tracking-wider text-fog-500">
                  Sepsis risk · was {Math.round(alert.previous_risk)}%
                </p>
              </div>
            </div>

            {alert.contributors.length > 0 && (
              <div className="mt-4 flex flex-wrap gap-1.5">
                {alert.contributors.slice(0, 3).map((c) => (
                  <span
                    key={c.key}
                    className="rounded-md bg-ink-800 px-2 py-1 text-[11.5px] font-medium text-fog-300"
                  >
                    {c.label} {Math.round(c.contribution * 100)}%
                  </span>
                ))}
              </div>
            )}

            <div className="mt-5 grid grid-cols-3 gap-2">
              {vitalCells.map(([label, val]) => (
                <div key={label} className="rounded-lg bg-ink-850 px-3 py-2">
                  <p className="text-[10.5px] font-medium uppercase tracking-wider text-fog-500">{label}</p>
                  <p className="tnum mt-0.5 text-[15px] font-semibold text-fog-100">{val}</p>
                </div>
              ))}
            </div>

            <p className="mt-5 text-[13.5px] font-medium leading-relaxed text-fog-100">
              {RECOMMENDED_ACTION}
            </p>

            <div className="mt-4 space-y-1 rounded-lg border border-line bg-ink-850 px-3 py-2.5">
              {alert.notification_routes.map((r) => (
                <p key={r} className="flex items-center gap-2 text-xs text-fog-400">
                  <CheckCircle2 size={13} className="text-low" />
                  {r.replace(" (simulated)", "")} notified
                  <span className="ml-auto text-[10px] font-semibold uppercase tracking-wider text-fog-500">
                    simulated
                  </span>
                </p>
              ))}
            </div>

            <div className="mt-6 flex flex-wrap gap-2">
              <button
                onClick={() => act(() => api.acknowledge(alert.id))}
                className="flex-1 rounded-lg bg-clinical-600 px-4 py-2.5 text-[13.5px] font-semibold text-white transition-colors hover:bg-clinical-500"
              >
                Acknowledge Alert
              </button>
              <button
                onClick={() =>
                  act(async () => {}, () => navigate(`/patients/${alert.patient_id}`))
                }
                className="flex-1 rounded-lg border border-line bg-ink-800 px-4 py-2.5 text-[13.5px] font-medium text-fog-100 transition-colors hover:bg-ink-750"
              >
                Open Patient Intelligence
              </button>
              <button
                onClick={() => act(() => api.escalate(alert.id))}
                className="rounded-lg border border-critical/50 bg-critical-deep/20 px-4 py-2.5 text-[13.5px] font-medium text-critical transition-colors hover:bg-critical-deep/30"
              >
                Escalate to Rapid Response
              </button>
            </div>
            {actionError && (
              <p
                aria-live="polite"
                className="mt-3 rounded-lg border border-critical/40 bg-critical/10 px-3 py-2 text-center text-[12.5px] leading-relaxed text-fog-200"
              >
                {actionError}
              </p>
            )}
            <p className="mt-4 text-center text-[11px] text-fog-500">
              Research Prototype — Not for Clinical Use · All alerts and notifications are simulated
            </p>
          </div>
        </motion.div>
      </motion.div>
    </AnimatePresence>
  );
}
