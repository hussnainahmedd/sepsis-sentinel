import { useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import type { RiskLevel } from "../types/contracts";
import { RISK_META } from "../utils/format";
import { cn } from "../utils/cn";

/* ---------- animated number (smooth interpolation, physics-eased) ------- */
export function useAnimatedNumber(value: number, durationMs = 600): number {
  const [display, setDisplay] = useState(value);
  const fromRef = useRef(value);

  useEffect(() => {
    const from = fromRef.current;
    if (from === value) return;
    let raf = 0;
    const start = performance.now();
    const tick = (t: number) => {
      const p = Math.min(1, Math.max(0, (t - start) / durationMs));
      const eased = 1 - Math.pow(1 - p, 3);
      const current = from + (value - from) * eased;
      fromRef.current = current;
      setDisplay(current);
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [value, durationMs]);

  return display;
}

/* ------------------------------- buttons -------------------------------- */
type BtnVariant = "primary" | "secondary" | "danger" | "ghost";

export function Button({
  variant = "secondary",
  className,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: BtnVariant }) {
  const styles: Record<BtnVariant, string> = {
    primary:
      "bg-clinical-600 text-white hover:bg-clinical-500 border border-clinical-500/60",
    secondary:
      "bg-ink-800 text-fog-100 hover:bg-ink-750 border border-line hover:border-line-strong",
    danger:
      "bg-critical-deep/90 text-white hover:bg-critical-deep border border-critical/50",
    ghost: "text-fog-300 hover:text-fog-100 hover:bg-ink-800 border border-transparent",
  };
  return (
    <button
      className={cn(
        "inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-[13px] font-medium",
        "transition-colors duration-150 disabled:opacity-50 disabled:pointer-events-none",
        styles[variant],
        className,
      )}
      {...props}
    />
  );
}

/* ------------------------------- badges --------------------------------- */
export function RiskBadge({ level, className }: { level: RiskLevel; className?: string }) {
  const meta = RISK_META[level];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-[11px] font-semibold tracking-wide",
        className,
      )}
      style={{ color: meta.color, background: meta.bg }}
    >
      <span className="h-1.5 w-1.5 rounded-full" style={{ background: meta.color }} />
      {meta.label}
    </span>
  );
}

export function TrendIndicator({
  direction, delta,
}: {
  direction: "rising" | "falling" | "stable" | "rapidly_rising";
  delta: number;
}) {
  if (direction === "stable" || Math.abs(delta) < 2)
    return (
      <span className="inline-flex items-center gap-1 text-fog-500 text-xs">
        <Minus size={13} /> stable
      </span>
    );
  const rising = direction === "rising" || direction === "rapidly_rising";
  const color = rising ? "#fb923c" : "#34d399";
  const Icon = rising ? ArrowUpRight : ArrowDownRight;
  return (
    <span className="inline-flex items-center gap-1 text-xs font-medium" style={{ color }}>
      <Icon size={13} />
      {delta > 0 ? "+" : ""}
      {delta.toFixed(0)} / 30m
      {direction === "rapidly_rising" && <span className="text-critical font-semibold">rapid</span>}
    </span>
  );
}

export function RiskMeter({ risk, level }: { risk: number; level: RiskLevel }) {
  const animated = useAnimatedNumber(risk);
  return (
    <div className="flex items-center gap-2.5">
      <span className="tnum font-display text-[17px] font-semibold text-fog-100 w-9">
        {Math.round(animated)}
      </span>
      <div className="h-1.5 w-20 overflow-hidden rounded-full bg-ink-750">
        <div
          className="h-full rounded-full transition-[width] duration-700 ease-out"
          style={{ width: `${Math.min(100, animated)}%`, background: RISK_META[level].color }}
        />
      </div>
    </div>
  );
}

/* ------------------------------ feedback -------------------------------- */
export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("animate-pulse rounded-lg bg-ink-800", className)} aria-hidden />;
}

export function EmptyState({
  icon, title, detail,
}: {
  icon?: ReactNode; title: string; detail?: string;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-1.5 px-6 py-10 text-center">
      {icon && <div className="mb-1 text-fog-500">{icon}</div>}
      <p className="text-sm font-medium text-fog-300">{title}</p>
      {detail && <p className="max-w-sm text-[13px] leading-relaxed text-fog-500">{detail}</p>}
    </div>
  );
}

export function StatCell({
  label, value, sub, accent,
}: {
  label: string; value: ReactNode; sub?: string; accent?: string;
}) {
  return (
    <div className="panel px-5 py-4">
      <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-fog-500">{label}</p>
      <p className="tnum mt-1.5 font-display text-[26px] font-semibold leading-none" style={accent ? { color: accent } : undefined}>
        {value}
      </p>
      {sub && <p className="mt-1.5 text-xs text-fog-400">{sub}</p>}
    </div>
  );
}
