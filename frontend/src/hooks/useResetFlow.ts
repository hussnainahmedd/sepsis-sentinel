import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  DemoResetConflictError,
  DemoResetFailedError,
  demoErrorMessage,
} from "../services/api";
import type { ResetAccepted } from "../types/contracts";
import { waitForResetStatus } from "../services/resetFlow";
import { useClinicalStore } from "../stores/clinicalStore";

export type ResetNotice = { kind: "ok" | "err"; text: string } | null;

/**
 * Shared Start-Event-Demo / Reset-Demo flow for the 202-based backend.
 *
 * - POST returns 202 (or 409 if a reset is already running).
 * - While resetting: `resetting` is true — pages disable conflicting
 *   controls with `busy || resetting` and show progress copy.
 * - Polls GET /reset/status until completed/failed, then refreshes the
 *   authoritative snapshots (patients, alerts, charts, sim status) only
 *   on success, and surfaces the sanitized backend error on failure.
 */
export function useResetFlow(setNotice: (n: ResetNotice) => void) {
  const [resetting, setResetting] = useState(false);
  /** Human-readable reset progress ("pass 41/72") while resetting. */
  const [resetProgress, setResetProgress] = useState<string | null>(null);
  const refreshAll = useClinicalStore((s) => s.refreshAll);
  const cancelledRef = useRef(false);
  useEffect(() => () => {
    cancelledRef.current = true;
  }, []);

  const trackToCompletion = useCallback(async () => {
    try {
      const s = await waitForResetStatus(api.resetStatus, {
        isCancelled: () => cancelledRef.current,
        onProgress: (st) => {
          if (cancelledRef.current) return;
          if (st.state !== "running") {
            setResetProgress(null);
            return;
          }
          if (st.pass_total && st.pass_total > 0) {
            setResetProgress(`pass ${st.pass_completed ?? 0}/${st.pass_total}`);
          } else if (st.stage === "wait-for-clinical-pass") {
            setResetProgress("waiting for the clinical pass to finish");
          } else if (st.stage === "audit") {
            setResetProgress("finalizing");
          } else {
            setResetProgress("rebuilding the virtual hospital");
          }
        },
      });
      if (cancelledRef.current) return;
      if (s.state === "completed") {
        await refreshAll();
        return { ok: true as const };
      }
      if (s.state === "failed") {
        throw new DemoResetFailedError(
          s.error ?? "The reset failed. Check the server logs and try again.",
        );
      }
      throw new Error("Reset did not reach a terminal state.");
    } finally {
      if (!cancelledRef.current) setResetting(false);
    }
  }, [refreshAll]);

  const runReset = useCallback(
    async (request: () => Promise<ResetAccepted>, okMsg: string) => {
      if (resetting) return;
      setResetting(true);
      setNotice(null);
      try {
        await request(); // 202 → accepted; 409 → already running
        setNotice({
          kind: "ok",
          text: "Reset accepted — rebuilding the virtual hospital. This takes a few minutes; live data will refresh automatically.",
        });
      } catch (e) {
        if (e instanceof DemoResetConflictError) {
          setNotice({
            kind: "ok",
            text: "A reset is already running — tracking its progress.",
          });
        } else {
          if (!cancelledRef.current) {
            setNotice({ kind: "err", text: demoErrorMessage(e) });
            setResetting(false);
          }
          return;
        }
      }
      try {
        const done = await trackToCompletion();
        if (!cancelledRef.current && done?.ok) {
          setNotice({ kind: "ok", text: okMsg });
        }
      } catch (e) {
        if (!cancelledRef.current) {
          setNotice({ kind: "err", text: demoErrorMessage(e) });
        }
      }
    },
    [resetting, setNotice, trackToCompletion],
  );

  return { resetting, resetProgress, runReset };
}
