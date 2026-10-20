/** Audible alarms for camera-channel alerts (Stage 3).
 *
 * Three levels, three unmistakably different patterns, generated
 * with WebAudio — no audio files, nothing to download:
 *   LEVEL 1 EARLY WARNING — one short double-beep when raised.
 *   LEVEL 2 URGENT        — triple-beep burst repeating every 4 s.
 *   LEVEL 3 EMERGENCY     — alternating two-tone burst repeating
 *                           every 2.5 s.
 *
 * Browsers block audio until a user gesture, so the engine must be
 * ARMED explicitly (the "Enable Sound" control). An alert sounds
 * only while it is ACTIVE on the server: acknowledging or silencing
 * it (server-side, audit-logged) stops its sound here, while it
 * stays visibly active until resolved. A level-1 alert beeps once
 * per alert id — it never loops.
 */
import type { CameraAlert } from "../types/contracts";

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

export function patternForLevel(level: number): AlarmPattern | null {
  return level === 1 || level === 2 || level === 3
    ? ALARM_PATTERNS[level]
    : null;
}

/** Highest level among alerts that should currently make sound:
 *  server status ACTIVE only (ACKNOWLEDGED/SILENCED stay visible
 *  but quiet). 0 = silent. */
export function soundingLevel(alerts: CameraAlert[]): 0 | 1 | 2 | 3 {
  let level = 0;
  for (const a of alerts) {
    if (a.status === "ACTIVE" && a.level > level) level = a.level;
  }
  return level as 0 | 1 | 2 | 3;
}

class AlarmAudioEngine {
  private ctx: AudioContext | null = null;
  private timer: ReturnType<typeof setInterval> | null = null;
  private currentLevel: 0 | 1 | 2 | 3 = 0;
  private playedOneShots = new Set<string>();
  armed = false;
  private listeners = new Set<() => void>();

  subscribe(fn: () => void): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  private emit() {
    this.listeners.forEach((fn) => fn());
  }

  /** Must be called from a user gesture (click) at least once. */
  arm(): void {
    if (!this.ctx) {
      const Ctor = window.AudioContext
        ?? (window as unknown as { webkitAudioContext?: typeof AudioContext })
          .webkitAudioContext;
      if (!Ctor) return;
      this.ctx = new Ctor();
    }
    void this.ctx.resume();
    this.armed = true;
    this.emit();
  }

  disarm(): void {
    this.armed = false;
    this.stopTimer();
    this.currentLevel = 0;
    this.emit();
  }

  private stopTimer(): void {
    if (this.timer) {
      clearInterval(this.timer);
      this.timer = null;
    }
  }

  private playBurst(level: 1 | 2 | 3): void {
    if (!this.ctx || !this.armed) return;
    const pattern = ALARM_PATTERNS[level];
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
  }

  /** Reconcile sound with the current alert list. Called whenever
   *  the store's camera alerts change. */
  sync(alerts: CameraAlert[]): void {
    if (!this.armed || !this.ctx) return;
    // Level-1 one-shots: beep once per newly-ACTIVE alert id.
    for (const a of alerts) {
      if (a.level === 1 && a.status === "ACTIVE"
          && !this.playedOneShots.has(a.id)) {
        this.playedOneShots.add(a.id);
        this.playBurst(1);
      }
    }
    const target = soundingLevel(alerts);
    const repeating = target >= 2 ? target : 0;
    if (repeating === this.currentLevel) return;
    this.stopTimer();
    this.currentLevel = repeating as 0 | 2 | 3;
    if (repeating >= 2) {
      const level = repeating as 2 | 3;
      this.playBurst(level);
      this.timer = setInterval(
        () => this.playBurst(level),
        ALARM_PATTERNS[level].cycleMs ?? 4000);
    }
  }
}

/** Process-wide singleton: one sound per app, however many
 *  components render alarm controls. */
export const alarmAudio = new AlarmAudioEngine();
