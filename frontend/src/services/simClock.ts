import { api } from "./api";
import type { SimStatus } from "../types/contracts";

/**
 * Backend-authoritative simulation clock poller.
 *
 * The backend broadcasts `simulation.status` only on discrete transitions,
 * so the header clock polls `simStatus()` on an interval. Two guards keep
 * it honest:
 * - Visibility: hidden tabs don't poll (no background churn).
 * - In-flight: if a poll hasn't resolved when the next tick fires (slow
 *   Render cold start), the tick is skipped instead of stacking requests
 *   that could resolve out of order and briefly move the clock backward.
 */
export function createSimPoller(opts: {
  intervalMs?: number;
  onSim: (s: SimStatus) => void;
  isVisible?: () => boolean;
}) {
  const intervalMs = opts.intervalMs ?? 5000;
  let cancelled = false;
  let inFlight = false;
  let timer: number | undefined;

  const tick = async (): Promise<void> => {
    if (cancelled) return;
    if (opts.isVisible && !opts.isVisible()) return;
    if (inFlight) return;
    inFlight = true;
    try {
      const sim = await api.simStatus();
      if (!cancelled) opts.onSim(sim);
    } catch {
      /* keep last-known state */
    } finally {
      inFlight = false;
    }
  };

  return {
    /** Single poll attempt — the interval calls this; tests call it directly. */
    tick,
    start(): void {
      this.stop();
      cancelled = false;
      timer = window.setInterval(() => void tick(), intervalMs);
    },
    stop(): void {
      cancelled = true;
      if (timer !== undefined) {
        window.clearInterval(timer);
        timer = undefined;
      }
    },
  };
}

export type SimPoller = ReturnType<typeof createSimPoller>;
