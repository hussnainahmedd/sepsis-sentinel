/** Audible alarms for SEPSIS SENTINEL alerts (Stage 3 + Task 6).
 *
 * WebAudio-synthesized patterns — no audio files, no external
 * services. Distinct, recognizable patterns per alert kind:
 *   CAMERA LEVEL 1 EARLY WARNING — one short double-beep per alert.
 *   CAMERA LEVEL 2 URGENT        — triple-beep burst, 4 s cycle.
 *   CAMERA LEVEL 3 EMERGENCY     — alternating two-tone siren,
 *                                  2.5 s cycle.
 *   CAMERA CARDIAC EMERGENCY     — rapid high pulse train, 3 s
 *                                  cycle (kind beats level).
 *   CLINICAL SEPSIS WARNING      — triple low beep (784 Hz), 5 s
 *     (DEMO-RISK/V1 alert, severity HIGH, status NEW)
 *   CLINICAL CRITICAL            — the two-tone siren, 2.5 s cycle
 *     (severity CRITICAL, status NEW)
 *
 * Rules (owner spec): alarms fire ONLY for qualifying NEW alerts —
 * never merely because monitoring is ACTIVE, never for historical
 * or acknowledged alerts, and never endlessly: a repeating pattern
 * sounds only while its alert remains unacknowledged, reconciled
 * from the alert lists on every change (WebSocket events and API
 * polling take the same path, so duplicates cannot double-sound).
 * Clinical alerts loaded at page start are baselined silently —
 * only alerts appearing afterwards sound.
 *
 * Browsers block audio until a user gesture. The sound PREFERENCE
 * persists across reloads (localStorage), but the unlock never
 * does: after a reload the status is "blocked" until the operator
 * clicks Enable Alarm Audio (or Test Alarm Sound). All alerts are
 * simulated research warnings, not clinical diagnoses.
 */
import type { CameraAlert, ClinicalAlert } from "../types/contracts";

export interface AlarmNote {
  freq: number;
  /** Offset within the burst, ms. */
  at: number;
  /** Duration, ms. */
  dur: number;
}

export interface AlarmPattern {
  notes: AlarmNote[];
  /** Repeat interval for the burst; null = play once per alert. */
  cycleMs: number | null;
}

export const ALARM_PATTERNS: Record<1 | 2 | 3, AlarmPattern> = {
  1: {
    notes: [
      { freq: 880, at: 0, dur: 140 },
      { freq: 880, at: 220, dur: 140 },
    ],
    cycleMs: null,
  },
  2: {
    notes: [
      { freq: 988, at: 0, dur: 160 },
      { freq: 988, at: 240, dur: 160 },
      { freq: 988, at: 480, dur: 160 },
    ],
    cycleMs: 4000,
  },
  3: {
    notes: [
      { freq: 720, at: 0, dur: 220 },
      { freq: 960, at: 240, dur: 220 },
      { freq: 720, at: 480, dur: 220 },
      { freq: 960, at: 720, dur: 220 },
    ],
    cycleMs: 2500,
  },
};

/** Cardiac emergency: faster and higher than every other pattern. */
export const CARDIAC_PATTERN: AlarmPattern = {
  notes: [
    { freq: 1175, at: 0, dur: 120 },
    { freq: 1175, at: 180, dur: 120 },
    { freq: 1175, at: 360, dur: 120 },
    { freq: 1175, at: 540, dur: 120 },
  ],
  cycleMs: 3000,
};

/** Clinical sepsis deterioration warning (severity HIGH). */
export const SEPSIS_PATTERN: AlarmPattern = {
  notes: [
    { freq: 784, at: 0, dur: 180 },
    { freq: 784, at: 280, dur: 180 },
    { freq: 784, at: 560, dur: 180 },
  ],
  cycleMs: 5000,
};

export function patternForLevel(level: number): AlarmPattern | null {
  return level === 1 || level === 2 || level === 3
    ? ALARM_PATTERNS[level]
    : null;
}

/** The pattern a camera alert should sound with: its KIND wins
 *  over its level (a cardiac emergency must not sound like a
 *  generic urgent alert). Null = this alert makes no sound. */
export function patternForCameraAlert(
  alert: CameraAlert,
): AlarmPattern | null {
  if (alert.status !== "ACTIVE") return null;
  if (alert.kind === "cardiac" && alert.level >= 2) {
    return CARDIAC_PATTERN;
  }
  return patternForLevel(alert.level);
}

/** Repeat-key + priority for the shared repeating slot. Higher
 *  wins. 0/"" = this alert does not repeat. */
export function cameraRepeatKey(alert: CameraAlert): string {
  if (alert.status !== "ACTIVE") return "";
  if (alert.kind === "cardiac" && alert.level >= 2) {
    return "cardiac";
  }
  if (alert.level >= 2) return `cam${alert.level}`;
  return "";
}

export const REPEAT_PRIORITY: Record<string, number> = {
  "clin-critical": 5,
  "cardiac": 4,
  "cam3": 3,
  "cam2": 2,
  "clin-sepsis": 1,
};

export function patternForRepeatKey(key: string): AlarmPattern | null {
  switch (key) {
    case "clin-critical": return ALARM_PATTERNS[3];
    case "cardiac": return CARDIAC_PATTERN;
    case "cam3": return ALARM_PATTERNS[3];
    case "cam2": return ALARM_PATTERNS[2];
    case "clin-sepsis": return SEPSIS_PATTERN;
    default: return null;
  }
}

/** Which clinical alerts qualify for sound, and as what kind.
 *  HIGH + NEW = sepsis deterioration warning; CRITICAL + NEW =
 *  critical/emergency. Anything acknowledged, resolved, escalated
 *  out of NEW, or MODERATE stays visual-only. */
export type ClinicalSoundKind = "sepsis" | "critical";

export function clinicalSoundKind(
  alert: ClinicalAlert,
): ClinicalSoundKind | null {
  if (alert.status !== "NEW") return null;
  if (alert.severity === "CRITICAL") return "critical";
  if (alert.severity === "HIGH") return "sepsis";
  return null;
}

export function clinicalRepeatKey(alert: ClinicalAlert): string {
  const kind = clinicalSoundKind(alert);
  if (kind === "critical") return "clin-critical";
  if (kind === "sepsis") return "clin-sepsis";
  return "";
}

/** Highest level among alerts that should currently make sound:
 *  server status ACTIVE only (ACKNOWLEDGED/SILENCED stay visible
 *  but quiet). 0 = silent. (Kept for Stage-3 callers/tests.) */
export function soundingLevel(alerts: CameraAlert[]): 0 | 1 | 2 | 3 {
  let level = 0;
  for (const a of alerts) {
    if (a.status === "ACTIVE" && a.level > level) level = a.level;
  }
  return level as 0 | 1 | 2 | 3;
}

export type AudioStatus = "enabled" | "muted" | "blocked" | "error";

const PREF_KEY = "sepsis.alarmSound";

function loadPreference(): boolean {
  try {
    return localStorage.getItem(PREF_KEY) !== "off";
  } catch {
    return true; // default: sound wanted; the gesture gate still applies
  }
}

function savePreference(on: boolean): void {
  try {
    localStorage.setItem(PREF_KEY, on ? "on" : "off");
  } catch {
    /* storage unavailable — preference is session-only then */
  }
}

class AlarmAudioEngine {
  private ctx: AudioContext | null = null;
  private timer: ReturnType<typeof setInterval> | null = null;
  private currentRepeatKey = "";
  private playedOneShots = new Set<string>();
  /** Clinical alerts present at the first sync are historical:
   *  they go into the SEEN set (dedup) but never into the SOUNDED
   *  set, so they can never drive the repeating slot. Only alerts
   *  appearing after the baseline may sound. */
  private clinicalBaselined = false;
  private clinicalSeen = new Set<number>();
  private clinicalSounded = new Set<number>();
  private lastCamera: CameraAlert[] = [];
  private lastClinical: ClinicalAlert[] = [];
  private lastError = false;
  /** Sound preference (persisted). True = the operator wants sound;
   *  actual playback additionally requires the browser unlock. */
  soundOn = loadPreference();
  private listeners = new Set<() => void>();

  subscribe(fn: () => void): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  private emit() {
    this.listeners.forEach((fn) => fn());
  }

  /** Back-compat for Stage-3 callers: "armed" = sound wanted AND
   *  the browser context is unlocked and running. */
  get armed(): boolean {
    return this.soundOn && !!this.ctx && this.ctx.state === "running";
  }

  status(): AudioStatus {
    if (!this.soundOn) return "muted";
    if (this.lastError) return "error";
    if (!this.ctx || this.ctx.state !== "running") return "blocked";
    return "enabled";
  }

  /** User-gesture unlock: remember the preference, create/resume
   *  the context. Call from click handlers only. */
  arm(): void {
    this.soundOn = true;
    savePreference(true);
    try {
      if (!this.ctx) {
        const Ctor = window.AudioContext
          ?? (window as unknown as {
            webkitAudioContext?: typeof AudioContext;
          }).webkitAudioContext;
        if (!Ctor) {
          this.lastError = true;
          this.emit();
          return;
        }
        this.ctx = new Ctor();
        this.ctx.onstatechange = () => this.emit();
      }
      // resume() settles asynchronously — re-emit when it lands so
      // status chips move blocked → enabled without another click.
      void this.ctx.resume().then(
        () => this.emit(), () => this.emit());
      this.lastError = false;
    } catch {
      this.lastError = true;
    }
    this.emit();
    // Alerts already qualifying should start sounding now.
    this.reconcile();
  }

  /** Mute: preference off, all sound stops immediately. Visual
   *  alerts are unaffected (they live in the store, not here). */
  disarm(): void {
    this.soundOn = false;
    savePreference(false);
    this.stopTimer();
    this.currentRepeatKey = "";
    this.emit();
  }

  private stopTimer(): void {
    if (this.timer) {
      clearInterval(this.timer);
      this.timer = null;
    }
  }

  private playPattern(pattern: AlarmPattern): boolean {
    if (!this.ctx || !this.armed) return false;
    try {
      const t0 = this.ctx.currentTime;
      for (const note of pattern.notes) {
        const osc = this.ctx.createOscillator();
        const gain = this.ctx.createGain();
        osc.type = "sine";
        osc.frequency.value = note.freq;
        const start = t0 + note.at / 1000;
        const end = start + note.dur / 1000;
        gain.gain.setValueAtTime(0.0001, start);
        gain.gain.exponentialRampToValueAtTime(0.22, start + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, end);
        osc.connect(gain).connect(this.ctx.destination);
        osc.start(start);
        osc.stop(end + 0.05);
      }
      return true;
    } catch {
      this.lastError = true;
      this.emit();
      return false;
    }
  }

  /** Speaker check: unlocks (this call IS the user gesture when it
   *  comes from the button) and plays the emergency pattern once.
   *  Creates no alerts and writes nothing anywhere. */
  testAlarm(): boolean {
    if (!this.soundOn || !this.ctx || this.ctx.state !== "running") {
      this.arm();
    }
    return this.playPattern(ALARM_PATTERNS[3]);
  }

  /** Reconcile the single repeating slot across BOTH channels:
   *  the highest-priority currently-qualifying pattern wins, so
   *  two repeating alarms never overlap into noise. */
  private reconcile(): void {
    if (!this.armed || !this.ctx) return;
    let want = "";
    let wantPriority = 0;
    const consider = (key: string) => {
      const p = REPEAT_PRIORITY[key] ?? 0;
      if (key && p > wantPriority) {
        want = key;
        wantPriority = p;
      }
    };
    for (const a of this.lastCamera) consider(cameraRepeatKey(a));
    for (const a of this.lastClinical) {
      // Only clinical alerts that have SOUNDED (appeared after the
      // baseline) may drive the repeating slot.
      if (this.clinicalSounded.has(a.id)) {
        consider(clinicalRepeatKey(a));
      }
    }
    if (want === this.currentRepeatKey) return;
    this.stopTimer();
    this.currentRepeatKey = want;
    if (!want) return;
    const pattern = patternForRepeatKey(want);
    if (!pattern) return;
    this.playPattern(pattern);
    if (pattern.cycleMs) {
      this.timer = setInterval(
        () => this.playPattern(pattern), pattern.cycleMs);
    }
  }

  /** Camera channel sync (Stage-3 contract): one-shot level-1
   *  beeps once per alert id + the shared repeating slot. */
  sync(alerts: CameraAlert[]): void {
    this.lastCamera = alerts;
    if (!this.armed || !this.ctx) return;
    for (const a of alerts) {
      if (a.level === 1 && a.status === "ACTIVE"
          && !this.playedOneShots.has(a.id)) {
        this.playedOneShots.add(a.id);
        const p = patternForCameraAlert(a);
        if (p) this.playPattern(p);
      }
    }
    this.reconcile();
  }

  /** Clinical channel sync: baselines the first list silently,
   *  sounds for alerts appearing afterwards, stops when they are
   *  acknowledged/resolved (they leave the qualifying set). */
  syncClinical(alerts: ClinicalAlert[]): void {
    this.lastClinical = alerts;
    if (!this.clinicalBaselined) {
      this.clinicalBaselined = true;
      for (const a of alerts) this.clinicalSeen.add(a.id);
      return; // historical alerts never sound
    }
    for (const a of alerts) {
      if (clinicalSoundKind(a) && !this.clinicalSeen.has(a.id)) {
        // First appearance after the baseline: eligible to sound.
        // reconcile() plays immediately when this alert takes (or
        // shares) the repeating slot and sustains it while the
        // alert stays NEW.
        this.clinicalSeen.add(a.id);
        this.clinicalSounded.add(a.id);
      }
    }
    this.reconcile();
  }
}

/** Process-wide singleton: one sound per app, however many
 *  components render alarm controls. */
export const alarmAudio = new AlarmAudioEngine();
