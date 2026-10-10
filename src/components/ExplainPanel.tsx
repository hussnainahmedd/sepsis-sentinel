import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import type { Patient } from "../types/contracts";
import { DISCLAIMER, RECOMMENDED_ACTION } from "../utils/format";

/** "Why did the risk increase?" — renders the backend's contributor
 *  breakdown. Nothing here invents an explanation. */
export function ExplainPanel({ patient }: { patient: Patient }) {
  const contributors = patient.contributors ?? [];
  const top = contributors.slice(0, 2);

  const verdict =
    top.length >= 2
      ? `${top[0].label} and ${top[1].label.toLowerCase()} are the primary drivers of the current risk elevation.`
      : top.length === 1
        ? `${top[0].label} is the primary driver of the current risk elevation.`
        : "No single system is dominating the score right now — the risk reflects the overall pattern.";

  return (
    <div className="panel p-5">
      <div className="flex items-baseline justify-between">
        <h3 className="font-display text-[15px] font-semibold text-fog-100">
          Why did the risk increase?
        </h3>
        <span className="rounded-md bg-ink-800 px-2 py-0.5 font-mono text-[11px] text-fog-400">
          {patient.model_version}
        </span>
      </div>

      {contributors.length === 0 ? (
        <p className="mt-3 text-[13px] leading-relaxed text-fog-400">
          No physiological system is contributing abnormally at this time. All tracked
          signals are within their expected patterns.
        </p>
      ) : (
        <>
          <p className="mt-2.5 text-[13.5px] leading-relaxed text-fog-300">{verdict}</p>
          <ul className="mt-4 space-y-3">
            {contributors.map((c) => {
              const DirIcon =
                c.direction === "up" ? ArrowUpRight : c.direction === "down" ? ArrowDownRight : Minus;
              const barColor =
                c.severity === "high" ? "#c22e22" : c.severity === "moderate" ? "#bc4c08" : "#0d7038";
              return (
                <li key={c.key}>
                  <div className="flex items-center gap-2 text-[13px]">
                    <DirIcon
                      size={14}
                      className={c.direction === "stable" ? "text-fog-500" : ""}
                      style={c.direction !== "stable" ? { color: barColor } : undefined}
                    />
                    <span className="font-medium text-fog-100">{c.label}</span>
                    <span className="tnum text-fog-400">
                      {c.value !== null
                        ? `${c.key === "temperature" ? c.value.toFixed(1) : Math.round(c.value)} ${c.unit}`
                        : "—"}
                    </span>
                    {c.delta !== null && Math.abs(c.delta) >= 0.5 && (
                      <span className="tnum text-[12px] text-fog-500">
                        ({c.delta > 0 ? "+" : ""}
                        {c.key === "temperature" ? c.delta.toFixed(1) : Math.round(c.delta)} in 30 min)
                      </span>
                    )}
                    <span
                      className="tnum ml-auto text-[12px] font-semibold"
                      style={{ color: barColor }}
                    >
                      {Math.round(c.contribution * 100)}%
                    </span>
                  </div>
                  <div className="ml-6 mt-1.5 h-1 overflow-hidden rounded-full bg-ink-750">
                    <div
                      className="h-full rounded-full transition-[width] duration-700 ease-out"
                      style={{ width: `${Math.min(100, c.contribution * 100)}%`, background: barColor }}
                    />
                  </div>
                </li>
              );
            })}
          </ul>
        </>
      )}

      <div className="mt-5 border-t border-line pt-4">
        <p className="text-[13px] font-medium leading-relaxed text-fog-100">{RECOMMENDED_ACTION}</p>
        <p className="mt-1.5 text-xs leading-relaxed text-fog-500">{DISCLAIMER}</p>
      </div>
    </div>
  );
}
