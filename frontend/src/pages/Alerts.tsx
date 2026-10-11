import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { BellOff, CheckCircle2, X } from "lucide-react";
import { api, demoErrorMessage } from "../services/api";
import { useClinicalStore } from "../stores/clinicalStore";
import type { AlertStatus, ClinicalAlert } from "../types/contracts";
import { Button, EmptyState, RiskBadge } from "../components/ui";
import { V1AlertHeader } from "../components/V1Status";
import { fmtAgo, fmtCalibrated, fmtClock, isV1Alert, alertLabel, alertSeveritySource, RECOMMENDED_ACTION, RISK_META } from "../utils/format";
import { cn } from "../utils/cn";

const TABS: Array<"ALL" | AlertStatus> = ["ALL", "NEW", "ACKNOWLEDGED", "ESCALATED", "RESOLVED"];

export default function Alerts() {
  const alerts = useClinicalStore((s) => s.alerts);
  const simTime = useClinicalStore((s) => s.sim?.sim_time ?? null);
  const navigate = useNavigate();
  const [tab, setTab] = useState<(typeof TABS)[number]>("ALL");
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const counts = useMemo(() => {
    const c: Record<string, number> = { ALL: alerts.length };
    for (const t of TABS.slice(1)) c[t] = alerts.filter((a) => a.status === t).length;
    return c;
  }, [alerts]);

  const list = tab === "ALL" ? alerts : alerts.filter((a) => a.status === tab);
  const selected = alerts.find((a) => a.id === selectedId) ?? null;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="font-display text-[22px] font-bold tracking-tight text-fog-100">Alert Center</h1>
        <p className="text-[13px] text-fog-400">
          Every alert the engine generated — deduplicated, with its full audit trail.
        </p>
      </div>

      <div className="flex flex-wrap gap-1" role="tablist" aria-label="Filter alerts by status">
        {TABS.map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={cn("rounded-md px-3 py-1.5 text-xs font-medium",
              tab === t ? "bg-ink-750 text-fog-100" : "text-fog-400 hover:text-fog-100")}>
            {t} <span className="tnum text-fog-500">{counts[t] ?? 0}</span>
          </button>
        ))}
      </div>

      {list.length === 0 ? (
        <div className="panel">
          <EmptyState icon={<BellOff size={22} />}
            title="No alerts in this view"
            detail="Alerts appear here the moment the risk engine crosses a threshold — nothing is placed by hand." />
        </div>
      ) : (
        <div className="panel overflow-hidden">
          <ul className="divide-y divide-line/60">
            {list.map((a) => (
              <li key={a.id}>
                <button onClick={() => setSelectedId(a.id)}
                  className="flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-ink-800">
                  <span className="h-9 w-1 shrink-0 rounded-full"
                    style={{ background: RISK_META[a.severity].color }} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13.5px] font-medium text-fog-100">
                      {isV1Alert(a) && (
                        <span className="mr-1.5 rounded bg-ink-800 px-1.5 py-0.5 font-mono text-[10.5px] font-semibold text-fog-300">
                          V1
                        </span>
                      )}
                      {a.patient_id} · {a.bed} · {a.unit} — {alertLabel(a.trigger_reason)}
                    </span>
                    <span className="block text-xs text-fog-500">
                      {fmtClock(a.created_at)} · {fmtAgo(a.created_at, simTime)} ·{" "}
                      {isV1Alert(a)
                        ? <>calibrated estimate {fmtCalibrated(a.risk_probability / 100)}</>
                        : <>risk {Math.round(a.previous_risk)}% → {Math.round(a.risk_probability)}%</>}
                    </span>
                  </span>
                  <RiskBadge level={a.severity} />
                  <span className={cn("hidden w-[118px] text-right text-xs font-medium sm:block",
                    a.status === "NEW" ? "text-critical" : "text-fog-400")}>
                    {a.status}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      <AnimatePresence>
        {selected && (
          <AlertDrawer
            alert={selected}
            simTime={simTime}
            onClose={() => setSelectedId(null)}
            onOpenPatient={() => navigate(`/patients/${selected.patient_id}`)}
          />
        )}
      </AnimatePresence>
    </div>
  );
}

function AlertDrawer({
  alert, simTime, onClose, onOpenPatient,
}: {
  alert: ClinicalAlert;
  simTime: string | null;
  onClose: () => void;
  onOpenPatient: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const act = async (fn: () => Promise<unknown>, okMsg: string) => {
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
  const actionable = alert.status === "NEW" || alert.status === "ESCALATED" || alert.status === "ACKNOWLEDGED";

  return (
    <>
      <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
        className="fixed inset-0 z-40 bg-ink-950/60" onClick={onClose} />
      <motion.aside
        initial={{ x: 380 }} animate={{ x: 0 }} exit={{ x: 380 }}
        transition={{ type: "spring", stiffness: 340, damping: 34 }}
        className="fixed right-0 top-0 z-50 flex h-full w-full max-w-[400px] flex-col border-l border-line bg-ink-900 shadow-2xl"
        role="dialog" aria-label="Alert detail"
      >
        <div className="flex items-start justify-between border-b border-line p-5">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="font-display text-[16px] font-semibold text-fog-100">
                {alert.patient_id} · {alert.bed}
              </h2>
              <RiskBadge level={alert.severity} />
            </div>
            <p className="mt-1 text-xs text-fog-400">
              {alert.unit} · generated {fmtClock(alert.created_at, true)} ({fmtAgo(alert.created_at, simTime)})
            </p>
          </div>
          <button onClick={onClose} className="rounded-lg p-1.5 text-fog-400 hover:bg-ink-800 hover:text-fog-100"
            aria-label="Close alert detail">
            <X size={17} />
          </button>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto p-5">
          {isV1Alert(alert) ? (
            <V1AlertHeader alert={alert} />
          ) : (
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-wider text-fog-500">Trigger</p>
              <p className="mt-1 text-[13.5px] text-fog-100">{alertLabel(alert.trigger_reason)}</p>
              <p className="mt-1 text-[12px] leading-relaxed text-fog-500">{alertSeveritySource(alert)}</p>
              <p className="tnum mt-1 text-[13px] text-fog-400">
                Risk {Math.round(alert.previous_risk)}% → {Math.round(alert.risk_probability)}%
              </p>
            </div>
          )}

          {alert.contributors.length > 0 && (
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-wider text-fog-500">
                Contributing factors
              </p>
              <ul className="mt-2 space-y-1.5">
                {alert.contributors.map((c) => (
                  <li key={c.key} className="flex items-center justify-between text-[13px]">
                    <span className="text-fog-300">{c.label}</span>
                    <span className="tnum font-medium text-fog-100">{Math.round(c.contribution * 100)}%</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wider text-fog-500">
              Recommended action
            </p>
            <p className="mt-1 text-[13px] leading-relaxed text-fog-100">{RECOMMENDED_ACTION}</p>
          </div>

          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wider text-fog-500">
              Notification routing (simulated)
            </p>
            <ul className="mt-2 space-y-1">
              {alert.notification_routes.map((r) => (
                <li key={r} className="flex items-center gap-2 text-[13px] text-fog-300">
                  <CheckCircle2 size={13} className="text-low" /> {r}
                </li>
              ))}
            </ul>
          </div>

          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wider text-fog-500">Audit trail</p>
            <ul className="mt-2 space-y-1.5 text-[13px] text-fog-300">
              <li>Alert generated · {fmtClock(alert.created_at, true)}</li>
              {alert.acknowledged_at && (
                <li>Acknowledged by {alert.acknowledged_by} · {fmtClock(alert.acknowledged_at, true)}</li>
              )}
              {alert.escalated_at && <li>Escalated · {fmtClock(alert.escalated_at, true)}</li>}
              {alert.resolved_at && <li>Resolved · {fmtClock(alert.resolved_at, true)}</li>}
              <li className="text-fog-500">Current status: {alert.status}</li>
            </ul>
          </div>
        </div>

        <div className="space-y-2 border-t border-line p-5">
          {notice && (
            <p
              aria-live="polite"
              className={`rounded-lg border px-3 py-2 text-[12.5px] leading-relaxed ${
                notice.kind === "ok"
                  ? "border-low/40 bg-low/10 text-fog-200"
                  : "border-critical/40 bg-critical/10 text-fog-200"
              }`}
            >
              {notice.text}
            </p>
          )}
          {alert.status === "NEW" && (
            <Button variant="primary" className="w-full justify-center" disabled={busy}
              onClick={() => act(() => api.acknowledge(alert.id), "Alert acknowledged.")}>
              Acknowledge Alert
            </Button>
          )}
          {actionable && alert.status !== "ESCALATED" && alert.status !== "RESOLVED" && (
            <Button variant="danger" className="w-full justify-center" disabled={busy}
              onClick={() => act(() => api.escalate(alert.id), "Alert escalated to Rapid Response.")}>
              Escalate to Rapid Response
            </Button>
          )}
          <Button className="w-full justify-center" onClick={onOpenPatient}>
            Open Patient Intelligence
          </Button>
        </div>
      </motion.aside>
    </>
  );
}
