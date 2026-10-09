import type { ResetStatus } from "../types/contracts";

/**
 * Poll the backend reset lifecycle until it reaches a terminal state.
 *
 * Pure async helper (no React) so the polling contract is unit-testable:
 * resolves with the terminal ResetStatus for completed/failed/idle, and
 * throws only when cancelled or when the status fetch itself fails.
 */
export async function waitForResetStatus(
  getStatus: () => Promise<ResetStatus>,
  opts: {
    intervalMs?: number;
    isCancelled?: () => boolean;
    /** Fires with every polled status (including the terminal one). */
    onProgress?: (s: ResetStatus) => void;
  } = {},
): Promise<ResetStatus> {
  const intervalMs = opts.intervalMs ?? 2000;
  for (;;) {
    if (opts.isCancelled?.()) throw new Error("reset polling cancelled");
    const status = await getStatus();
    opts.onProgress?.(status);
    if (
      status.state === "completed" ||
      status.state === "failed" ||
      status.state === "idle"
    ) {
      return status;
    }
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
}
