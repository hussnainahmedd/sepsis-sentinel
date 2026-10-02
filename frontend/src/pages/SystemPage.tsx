import { useEffect, useState } from "react";
import { Pause, Play, RotateCcw, Zap } from "lucide-react";
import { api } from "../services/api";
import { useClinicalStore } from "../stores/clinicalStore";
import type { SystemStatus } from "../types/contracts";
import { Button, EmptyState, Skeleton } from "../components/ui";
import { fmtClock } from "../utils/format";

export default function SystemPage() {
  const sim = useClinicalStore((s) => s.sim);
  const pollTick = useClinicalStore((s) => s.pollTick);
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api.systemStatus().then((d) => !cancelled && setStatus(d)).catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [sim?.status, sim?.mode, pollTick]);

  const control = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await fn();
      setStatus(await api.systemStatus());
    } catch {
      /* surfaced by statuses */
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
          <section className="panel p-5">
            <h2 className="font-display text-[15px] font-semibold text-fog-100">Simulation Control</h2>
            <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-[13px]">
              <dt className="text-fog-500">Status</dt>
              <dd className="text-right font-medium text-fog-100">{sim?.status ?? "—"}</dd>
              <dt className="text-fog-500">Mode</dt>
              <dd className="text-right font-medium text-fog-100">{sim?.mode ?? "—"}</dd>
              <dt className="text-fog-500">Clinical speed</dt>
              <dd className="tnum text-right font-medium text-fog-100">
                {sim ? `${sim.speed_multiplier * 60}× real time` : "—"}
              </dd>
              <dt className="text-fog-500">Simulated clock</dt>
              <dd className="tnum text-right font-medium text-fog-100">{fmtClock(sim?.sim_time, true)}</dd>
              <dt className="text-fog-500">Patients streaming</dt>
              <dd className="tnum text-right font-medium text-fog-100">{sim?.patient_count ?? "—"}</dd>
            </dl>
            <div className="mt-4 grid grid-cols-2 gap-2">
              <Button variant="primary" disabled={busy} onClick={() => control(() => api.demoStart())}>
                <Zap size={14} /> Start Event Demo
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
