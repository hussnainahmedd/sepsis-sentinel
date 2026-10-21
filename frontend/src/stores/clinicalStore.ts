import { create } from "zustand";
import type {
  CameraAlert, CameraReading, ClinicalAlert, MonitoringState, Patient,
  SimStatus, WsEvent,
} from "../types/contracts";
import { api } from "../services/api";

/** Stage 3 camera channel: insert or replace one camera alert. */
export function upsertCameraAlert(
  list: CameraAlert[], alert: CameraAlert,
): CameraAlert[] {
  const rest = list.filter((a) => a.id !== alert.id);
  return [alert, ...rest];
}

/** Stage 3 camera channel: drop one camera alert by id. */
export function removeCameraAlert(
  list: CameraAlert[], id: string,
): CameraAlert[] {
  return list.filter((a) => a.id !== id);
}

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
  /** Stage 3 camera channel: active CAMERA_OCR alerts (server-held). */
  cameraAlerts: CameraAlert[];
  /** Stage 3 camera channel: latest reading state per patient. */
  cameraByPatient: Record<string, CameraReading>;
  /** Manual monitoring control state (server-persisted). Null until
   *  the first fetch/event — the UI must not guess it. */
  monitoring: MonitoringState | null;
  /** Camera alert currently presented in the modal (by alert id). */
  presentingCameraAlertId: string | null;
  /** "id@level" keys already presented (escalation re-presents). */
  seenCameraAlertKeys: Set<string>;

  setPatients: (list: Patient[]) => void;
  setAlerts: (list: ClinicalAlert[]) => void;
  setCameraAlerts: (list: CameraAlert[]) => void;
  setMonitoring: (monitoring: MonitoringState | null) => void;
  setCameraReading: (patientId: string, reading: CameraReading) => void;
  presentCameraAlert: (id: string | null) => void;
  markCameraAlertSeen: (key: string) => void;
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
  /** Initial page-load fetch. Loads the core slices AND the
   *  monitoring state + camera alerts (both fail-soft). Throws if a
   *  core fetch fails so the caller can show its load-error state.
   *  REGRESSION GUARD (2026-10-21 production bug): the bootstrap
   *  previously fetched only patients/alerts/sim, leaving
   *  `monitoring` null forever on a fresh load — the Command Center
   *  card rendered STATUS ERROR despite a healthy backend, because
   *  nothing in standby ever triggered refreshAll. */
  bootstrap: () => Promise<void>;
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
  cameraAlerts: [],
  cameraByPatient: {},
  monitoring: null,
  presentingCameraAlertId: null,
  seenCameraAlertKeys: new Set<string>(),

  setCameraAlerts: (list) => set({ cameraAlerts: list }),
  setMonitoring: (monitoring) => set({ monitoring }),
  setCameraReading: (patientId, reading) =>
    set((s) => ({
      cameraByPatient: { ...s.cameraByPatient, [patientId]: reading },
    })),
  presentCameraAlert: (id) => set({ presentingCameraAlertId: id }),
  markCameraAlertSeen: (key) =>
    set((s) => ({
      seenCameraAlertKeys: new Set(s.seenCameraAlertKeys).add(key),
    })),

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
        // ---- Stage 3 camera channel (parallel CAMERA_OCR) --------
        case "camera.reading": {
          const id = event.patient_id;
          if (!id) return state;
          const reading = {
            ...(event.payload as unknown as CameraReading),
            patient_id: id,
            channel: "LIVE" as const,
          };
          return {
            cameraByPatient: { ...state.cameraByPatient, [id]: reading },
            lastDataAt: Date.now(),
          };
        }
        case "camera.alert": {
          const alert = event.payload as unknown as CameraAlert;
          const key = `${alert.id}@${alert.level}`;
          const next = {
            cameraAlerts: upsertCameraAlert(state.cameraAlerts, alert),
          };
          // Urgent/emergency camera alerts interrupt — once per
          // (alert, level); an escalation re-presents at the new level.
          if (alert.level >= 2 && alert.status === "ACTIVE"
              && !state.seenCameraAlertKeys.has(key)) {
            return { ...next, presentingCameraAlertId: alert.id };
          }
          return next;
        }
        case "camera.alert.updated": {
          const alert = event.payload as unknown as CameraAlert;
          return {
            cameraAlerts: upsertCameraAlert(state.cameraAlerts, alert),
          };
        }
        case "camera.alert.resolved": {
          const alert = event.payload as unknown as CameraAlert;
          return {
            cameraAlerts: removeCameraAlert(state.cameraAlerts, alert.id),
            presentingCameraAlertId:
              state.presentingCameraAlertId === alert.id
                ? null
                : state.presentingCameraAlertId,
          };
        }
        case "monitoring.updated": {
          return {
            monitoring: event.payload as unknown as MonitoringState,
          };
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

  bootstrap: async () => {
    const [patients, alerts, sim, cameraAlerts, monitoring] =
      await Promise.all([
        api.patients(),
        api.alerts(),
        api.simStatus(),
        api.cameraAlerts().catch(() => [] as CameraAlert[]),
        api.monitoringStatus().catch(() => null),
      ]);
    set({
      patients: Object.fromEntries(patients.map((p) => [p.display_id, p])),
      alerts,
      sim,
      cameraAlerts,
      monitoring,
      lastDataAt: Date.now(),
    });
  },

  refreshAll: async () => {
    const [patients, alerts, sim, cameraAlerts, monitoring] =
      await Promise.all([
        api.patients(),
        api.alerts(),
        api.simStatus(),
        // Fail-soft: a backend without the Stage 3 camera endpoints
        // (e.g. the current production deploy) must not break refresh.
        api.cameraAlerts().catch(() => [] as CameraAlert[]),
        // Fail-soft likewise for the monitoring control: an older
        // backend leaves monitoring null (unknown), never guessed.
        api.monitoringStatus().catch(() => null),
      ]);
    set({
      patients: Object.fromEntries(patients.map((p) => [p.display_id, p])),
      alerts,
      sim,
      cameraAlerts,
      monitoring,
    });
  },
}));
