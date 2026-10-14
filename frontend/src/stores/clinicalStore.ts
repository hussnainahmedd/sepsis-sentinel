import { create } from "zustand";
import type {
  ClinicalAlert, Patient, SimStatus, WsEvent,
} from "../types/contracts";
import { api } from "../services/api";

const RANK = { LOW: 3, MODERATE: 2, HIGH: 1, CRITICAL: 0 } as const;

export function sortPatients(list: Patient[]): Patient[] {
  return [...list].sort(
    (a, b) => RANK[a.risk_level] - RANK[b.risk_level] || b.risk - a.risk,
  );
}

interface ClinicalState {
  patients: Record<string, Patient>;
  alerts: ClinicalAlert[];
  sim: SimStatus | null;
  connected: boolean;
  loaded: boolean;
  loadError: string | null;
  /** Critical alert currently presented in the modal (by alert id). */
  presentingAlertId: number | null;
  /** Alert ids the presenter has already seen in the modal this session. */
  seenAlertIds: Set<number>;
  pollTick: number;
  /** Timestamp (ms) of last fresh patient data (WS event or API refresh).
   * Used by the freshness watchdog to detect silent WebSocket. */
  lastDataAt: number;

  setPatients: (list: Patient[]) => void;
  setAlerts: (list: ClinicalAlert[]) => void;
  applyEvent: (event: WsEvent) => void;
  setSim: (sim: SimStatus) => void;
  setConnected: (connected: boolean) => void;
  setLoaded: (error?: string) => void;
  presentAlert: (id: number | null) => void;
  markAlertSeen: (id: number) => void;
  bumpPoll: () => void;
  /** Authoritative refetch of patients, alerts and sim status — used
   *  after a reset completes (and on the simulation.reset WS event). */
  refreshAll: () => Promise<void>;
}

export const useClinicalStore = create<ClinicalState>((set) => ({
  patients: {},
  alerts: [],
  sim: null,
  connected: false,
  loaded: false,
  loadError: null,
  presentingAlertId: null,
  seenAlertIds: new Set<number>(),
  pollTick: 0,
  lastDataAt: Date.now(),

  setPatients: (list) =>
    set({ patients: Object.fromEntries(list.map((p) => [p.display_id, p])),
          lastDataAt: Date.now() }),

  setAlerts: (list) => set({ alerts: list }),

  applyEvent: (event) =>
    set((state) => {
      switch (event.type) {
        case "patient.updated": {
          const p = event.payload as unknown as Patient;
          const existing = state.patients[p.display_id];
          if (!existing) return state;
          return {
            patients: {
              ...state.patients,
              [p.display_id]: {
                ...existing,
                vitals: p.vitals,
                labs: p.labs?.length ? p.labs : existing.labs,
                risk: p.risk,
                risk_level: p.risk_level,
                risk_trend: p.risk_trend,
                trend_direction: p.trend_direction,
                contributors: p.contributors,
                last_update: p.last_update,
                // Stage 3: backend only sends `v1` when a new hourly V1
                // prediction landed; an absent key means "no change".
                // A present null clears back to "awaiting assessment".
                v1: "v1" in p ? p.v1 ?? null : existing.v1 ?? null,
              },
            },
            // Freshness watchdog: track last WS data arrival
            lastDataAt: Date.now(),
          };
        }
        // Patient turnover (additive): a replacement admission arrives as a
        // full snapshot; a discharge removes the patient from the board.
        // patient.updated intentionally ignores unknown patients, so these
        // two types are required — not optional.
        case "patient.admitted": {
          const p = event.payload as unknown as Patient;
          if (!p?.display_id) return state;
          return {
            patients: { ...state.patients, [p.display_id]: p },
          };
        }
        case "patient.discharged": {
          const id = event.patient_id;
          if (!id || !state.patients[id]) return state;
          const next = { ...state.patients };
          delete next[id];
          return { patients: next };
        }
        case "alert.created":
        case "alert.acknowledged":
        case "alert.escalated":
        case "alert.resolved": {
          const alert = event.payload as unknown as ClinicalAlert;
          const rest = state.alerts.filter((a) => a.id !== alert.id);
          const next = { alerts: [alert, ...rest] };
          // New CRITICAL/NEW alerts interrupt — once per alert, ever.
          if (
            event.type === "alert.created" &&
            alert.severity === "CRITICAL" &&
            alert.status === "NEW" &&
            !state.seenAlertIds.has(alert.id)
          ) {
            return { ...next, presentingAlertId: alert.id };
          }
          return next;
        }
        case "simulation.status":
        case "simulation.reset": {
          return { sim: event.payload as unknown as SimStatus };
        }
        default:
          return state;
      }
    }),

  setSim: (sim) => set({ sim }),
  setConnected: (connected) => set({ connected }),
  setLoaded: (error) => set({ loaded: true, loadError: error ?? null }),
  presentAlert: (id) => set({ presentingAlertId: id }),
  markAlertSeen: (id) =>
    set((s) => ({ seenAlertIds: new Set(s.seenAlertIds).add(id) })),
  bumpPoll: () => set((s) => ({ pollTick: s.pollTick + 1 })),

  refreshAll: async () => {
    const [patients, alerts, sim] = await Promise.all([
      api.patients(),
      api.alerts(),
      api.simStatus(),
    ]);
    set({
      patients: Object.fromEntries(patients.map((p) => [p.display_id, p])),
      alerts,
      sim,
    });
  },
}));
