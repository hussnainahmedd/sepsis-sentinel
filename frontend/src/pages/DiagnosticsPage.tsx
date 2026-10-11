import { useEffect, useMemo, useState } from "react";
import { Activity, AlertTriangle, Gauge } from "lucide-react";
import { api } from "../services/api";
import { clinicalSocket } from "../services/socket";
import type { HealthStatus, PerfPassMetrics, WsEvent } from "../types/contracts";
import { EmptyState, Skeleton } from "../components/ui";

/** Human-readable labels for the backend phase keys. */
const PHASE_LABELS: Record<string, string> = {
  produce: "Observation generation",
  batch_prefetch: "Batched prefetches",
  patients: "Patient loop (24)",
  v1: "V1 scoring",
  commit: "DB commit",
};

const PHASE_ORDER = ["produce", "batch_prefetch", "patients", "v1", "commit"];

function fmt(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)}s` : `${ms.toFixed(1)}ms`;
}

function quantile(sorted: number[], q: number): number {
  if (!sorted.length) return 0;
  return sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * q))];
}

function PhaseBars({ phases, total }: { phases: Record<string, number>; total: number }) {
  const max = Math.max(total, 1);
  return (
    <div className="mt-3 space-y-2">
      {PHASE_ORDER.filter((k) => phases[k] !== undefined).map((key) => {
        const v = phases[key];
        const pct = Math.min(100, (v / max) * 100);
        return (
          <div key={key}>
            <div className="flex items-baseline justify-between text-[12px]">
              <span className="text-fog-300">{PHASE_LABELS[key] ?? key}</span>
              <span className="font-mono text-fog-100">{fmt(v)}</span>
            </div>
            <div className="mt-1 h-2 overflow-hidden rounded bg-fog-800">
              <div
                className="h-full rounded bg-emerald-500/80"
                style={{ width: `${pct}%` }}
              />
            </div>
          </div>
        );
      })}
      <p className="pt-1 text-[11px] leading-relaxed text-fog-500">
        Phase durations overlap SQL interaction time and the pass total — they
        are not additive.
      </p>
    </div>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-lg bg-fog-800/60 p-3">
      <div className="text-[11px] uppercase tracking-wide text-fog-500">{label}</div>
      <div className="mt-1 font-mono text-[17px] text-fog-100">{value}</div>
      {hint && <div className="mt-0.5 text-[11px] text-fog-500">{hint}</div>}
    </div>
  );
}

export default function DiagnosticsPage() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [healthError, setHealthError] = useState(false);
  const [passes, setPasses] = useState<PerfPassMetrics[]>([]);
  const [wsConnected, setWsConnected] = useState<boolean | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.health()
      .then((h) => !cancelled && setHealth(h))
      .catch(() => !cancelled && setHealthError(true));
    const off = clinicalSocket.onEvent((event: WsEvent) => {
      if (event.type !== "perf.update") return;
      const m = event.payload as unknown as PerfPassMetrics;
      if (typeof m?.pass_ms !== "number") return;
      setPasses((prev) => [...prev.slice(-19), m]);
    });
    const offStatus = clinicalSocket.onStatus((c) => {
      if (!cancelled) setWsConnected(c);
    });
    return () => {
      cancelled = true;
      off();
      offStatus();
    };
  }, []);

  const latest = passes[passes.length - 1] ?? null;
  const agg = useMemo(() => {
    const ok = passes.filter((p) => p.ok);
    const ms = ok.map((p) => p.pass_ms).sort((a, b) => a - b);
    const sql = ok.map((p) => p.sql_count).sort((a, b) => a - b);
    const mean = ms.length ? ms.reduce((a, b) => a + b, 0) / ms.length : 0;
    return {
      n: passes.length,
      failed: passes.length - ok.length,
      mean, median: quantile(ms, 0.5), p95: quantile(ms, 0.95),
      max: ms.length ? ms[ms.length - 1] : 0,
      sqlMean: sql.length ? sql.reduce((a, b) => a + b, 0) / sql.length : 0,
    };
  }, [passes]);

  const enabled = health?.perf_diagnostics === true;

  return (
    <div className="mx-auto max-w-5xl space-y-4 p-4">
      <header className="flex items-center gap-3">
        <Gauge size={20} className="text-emerald-400" />
        <div>
          <h1 className="font-display text-xl font-semibold text-fog-100">
            Performance Diagnostics
          </h1>
          <p className="text-[13px] text-fog-400">
            Live clinical-loop timing — opt-in, aggregates only.
          </p>
        </div>
        <span
          className={`ml-auto rounded-full px-3 py-1 text-[12px] font-medium ${
            enabled
              ? "bg-emerald-500/15 text-emerald-300"
              : "bg-fog-700/60 text-fog-400"
          }`}
        >
          {healthError ? "backend unreachable" : enabled ? "enabled" : "disabled"}
        </span>
      </header>

      {!health && !healthError && <Skeleton className="h-40" />}

      {health && !enabled && (
        <section className="panel p-5">
          <h2 className="flex items-center gap-2 font-display text-[15px] font-semibold text-fog-100">
            <AlertTriangle size={15} className="text-amber-400" />
            Diagnostics not enabled on this backend
          </h2>
          <p className="mt-2 text-[13px] leading-relaxed text-fog-400">
            The backend is not emitting <span className="font-mono">perf.update</span>{" "}
            events. To enable, set{" "}
            <span className="font-mono text-fog-200">CLINICAL_PERF_DIAGNOSTICS=true</span>{" "}
            in the backend environment. On Render this requires a service
            restart or redeploy to take effect. Nothing is measured or logged
            while disabled.
          </p>
          <p className="mt-2 text-[13px] text-fog-400">
            Production mode:{" "}
            <span className="font-mono text-fog-200">{health.risk_model_mode}</span>
            {" · "}simulation{" "}
            <span className="font-mono text-fog-200">{health.simulation}</span>
          </p>
        </section>
      )}

      {enabled && (
        <>
          <section className="panel p-5">
            <h2 className="flex items-center gap-2 font-display text-[15px] font-semibold text-fog-100">
              <Activity size={15} className="text-emerald-400" />
              Latest pass
              {latest && (
                <span className="ml-auto font-mono text-[12px] font-normal text-fog-500">
                  {passes.length} pass{passes.length === 1 ? "" : "es"} observed
                </span>
              )}
            </h2>
            {!latest ? (
              wsConnected === false ? (
                <EmptyState
                  title="Live stream disconnected"
                  detail="The diagnostics feed lost its connection. It will resume automatically when the stream reconnects."
                />
              ) : wsConnected === null ? (
                <EmptyState
                  title="Connecting to live diagnostics"
                  detail="Establishing the live event stream…"
                />
              ) : (
                <EmptyState
                  title="Connected — waiting for the next clinical pass"
                  detail="Pass metrics arrive over the live event stream about once per pass."
                />
              )
            ) : (
              <>
                <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3">
                  <Stat label="Pass duration" value={fmt(latest.pass_ms)} />
                  <Stat
                    label="Pass-start interval"
                    value={fmt(latest.pass_start_interval_ms)}
                    hint="time since previous pass started"
                  />
                  <Stat label="SQL statements" value={String(latest.sql_count)} />
                  <Stat
                    label="DB interaction"
                    value={fmt(latest.sql_ms)}
                    hint="server + network + driver"
                  />
                  <Stat
                    label="First SQL (checkout)"
                    value={fmt(latest.first_sql_ms)}
                    hint="incl. connection open"
                  />
                  <Stat
                    label="WS publish (prev)"
                    value={fmt(latest.ws_publish_ms)}
                    hint="previous pass broadcast"
                  />
                </div>
                <PhaseBars phases={latest.phases} total={latest.pass_ms} />
              </>
            )}
          </section>

          <section className="panel p-5">
            <h2 className="font-display text-[15px] font-semibold text-fog-100">
              Rolling aggregate
              <span className="ml-2 text-[12px] font-normal text-fog-500">
                last {agg.n} observed pass{agg.n === 1 ? "" : "es"}
                {agg.failed > 0 && ` · ${agg.failed} failed`}
              </span>
            </h2>
            {agg.n === 0 ? (
              wsConnected === false ? (
                <EmptyState
                  title="No passes observed yet"
                  detail="The stream is disconnected — aggregates will build once it reconnects."
                />
              ) : (
                <EmptyState
                  title="No passes observed yet"
                  detail="Aggregates build as perf.update events arrive."
                />
              )
            ) : (
              <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
                <Stat label="Mean" value={fmt(agg.mean)} />
                <Stat label="Median" value={fmt(agg.median)} />
                <Stat label="p95" value={fmt(agg.p95)} />
                <Stat label="Max" value={fmt(agg.max)} />
                <Stat label="Mean SQL/pass" value={agg.sqlMean.toFixed(1)} />
              </div>
            )}
            <p className="mt-3 text-[11px] leading-relaxed text-fog-500">
              SQL interaction time overlaps pass duration and phase durations —
              do not add them together. The backend also emits one structured
              summary log line per 20 passes.
            </p>
          </section>
        </>
      )}
    </div>
  );
}
