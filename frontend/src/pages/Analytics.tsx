import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../services/api";
import { useClinicalStore } from "../stores/clinicalStore";
import type { Analytics as AnalyticsData } from "../types/contracts";
import { AlertsBarChart, RiskDistributionChart } from "../components/charts";
import { EmptyState, Skeleton, TrendIndicator } from "../components/ui";
import { fmtClock, RISK_META } from "../utils/format";

export default function Analytics() {
  const pollTick = useClinicalStore((s) => s.pollTick);
  const connected = useClinicalStore((s) => s.connected);
  const navigate = useNavigate();
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retryKey, setRetryKey] = useState(0);

  const load = useCallback(async (signal: AbortSignal) => {
    try {
      const d = await api.analytics(signal);
      if (!signal.aborted) {
        setData(d);
        setError(null);
      }
    } catch (e) {
      if (signal.aborted) return;
      setError(e instanceof Error ? e.message : "Failed to load analytics.");
    }
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    setError(null);
    load(ctrl.signal);
    return () => ctrl.abort();
  }, [pollTick, retryKey, load]);

  // While the socket is live, refresh on a gentle cadence too.
  useEffect(() => {
    if (!connected) return;
    const t = window.setInterval(() => {
      const ctrl = new AbortController();
      load(ctrl.signal);
      // Let the in-flight request finish; do not abort on unmount churn.
      setTimeout(() => ctrl.abort(), 60000);
    }, 30000);
    return () => window.clearInterval(t);
  }, [connected, load]);

  if (error && !data) {
    return (
      <div className="space-y-4">
        <div>
          <h1 className="font-display text-[22px] font-bold tracking-tight text-fog-100">Analytics</h1>
          <p className="text-[13px] text-fog-400">
            Operational view computed from the live backend state — nothing here is sampled or staged.
          </p>
        </div>
        <div className="panel p-6 text-center">
          <p className="text-[14px] font-medium text-fog-200">Couldn&apos;t load analytics</p>
          <p className="mt-1 text-[13px] text-fog-500">{error}</p>
          <button
            onClick={() => setRetryKey((k) => k + 1)}
            className="mt-4 rounded-lg bg-emerald-600 px-4 py-2 text-[13px] font-medium text-white hover:bg-emerald-500"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="space-y-4" role="status" aria-label="Loading analytics">
        <Skeleton className="h-8 w-48" />
        <p className="text-[13px] text-fog-500">
          Computing operational analytics from live backend state…
        </p>
        <div className="grid gap-4 lg:grid-cols-2">
          <Skeleton className="h-[260px]" />
          <Skeleton className="h-[260px]" />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div>
        <h1 className="font-display text-[22px] font-bold tracking-tight text-fog-100">Analytics</h1>
        <p className="text-[13px] text-fog-400">
          Operational view computed from the live backend state — nothing here is sampled or staged.
        </p>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="panel p-5">
          <h2 className="font-display text-[15px] font-semibold text-fog-100">Risk Distribution</h2>
          <p className="text-xs text-fog-500">Patients by current risk band</p>
          <RiskDistributionChart byLevel={data.by_level} />
        </section>
        <section className="panel p-5">
          <h2 className="font-display text-[15px] font-semibold text-fog-100">Alerts Over Time</h2>
          <p className="text-xs text-fog-500">Alerts generated per clinical hour (last 12 hours)</p>
          <AlertsBarChart data={data.alerts_over_time} />
        </section>
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <section className="panel p-5">
          <h2 className="font-display text-[15px] font-semibold text-fog-100">Fastest Risers</h2>
          <p className="text-xs text-fog-500">Largest risk increase over the last 30 clinical minutes</p>
          {data.top_risers.length === 0 ? (
            <EmptyState title="No data yet" />
          ) : (
            <ul className="mt-3 divide-y divide-line/60">
              {data.top_risers.map((r) => (
                <li key={r.patient_id}>
                  <button onClick={() => navigate(`/patients/${r.patient_id}`)}
                    className="flex w-full items-center gap-3 py-2.5 text-left hover:bg-ink-800/60">
                    <span className="text-[13.5px] font-medium text-fog-100">
                      {r.bed} <span className="font-normal text-fog-500">{r.patient_id} · {r.unit}</span>
                    </span>
                    <span className="ml-auto flex items-center gap-3">
                      <TrendIndicator direction={r.direction as never} delta={r.delta} />
                      <span className="tnum font-display text-[16px] font-semibold"
                        style={{ color: RISK_META[r.level].color }}>
                        {Math.round(r.risk)}%
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="panel p-5">
          <h2 className="font-display text-[15px] font-semibold text-fog-100">Unit Comparison</h2>
          <p className="text-xs text-fog-500">Average risk and band mix per care unit</p>
          <div className="mt-4 space-y-4">
            {data.unit_comparison.map((u) => (
              <div key={u.unit}>
                <div className="flex items-baseline justify-between">
                  <p className="text-[13.5px] font-medium text-fog-100">{u.unit}</p>
                  <p className="tnum text-xs text-fog-400">
                    {u.patients} patients · avg risk {u.avg_risk.toFixed(0)}%
                  </p>
                </div>
                <div className="mt-1.5 flex h-2 overflow-hidden rounded-full bg-ink-750">
                  {(["LOW", "MODERATE", "HIGH", "CRITICAL"] as const).map((lvl) => (
                    <div key={lvl}
                      style={{
                        width: `${(u.by_level[lvl] / Math.max(u.patients, 1)) * 100}%`,
                        background: RISK_META[lvl].color,
                      }}
                      title={`${lvl}: ${u.by_level[lvl]}`} />
                  ))}
                </div>
                <p className="mt-1 text-[11px] text-fog-500">
                  {u.by_level.CRITICAL} critical · {u.by_level.HIGH} high · {u.by_level.MODERATE} moderate · {u.by_level.LOW} low
                </p>
              </div>
            ))}
          </div>

          {data.recent_events.length > 0 && (
            <div className="mt-6 border-t border-line pt-4">
              <h3 className="text-[13px] font-semibold text-fog-100">Recent System Events</h3>
              <ul className="mt-2 space-y-1.5">
                {data.recent_events.slice(0, 6).map((e, i) => (
                  <li key={i} className="flex items-baseline justify-between text-xs">
                    <span className="text-fog-300">{e.title}</span>
                    <span className="tnum text-fog-500">{fmtClock(e.timestamp)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
