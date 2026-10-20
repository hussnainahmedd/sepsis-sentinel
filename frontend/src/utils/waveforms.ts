/**
 * Synthetic waveform generators for the Bedside Monitor.
 *
 * IMPORTANT — these are illustrative traces computed from the patient's
 * current SIMULATED rates (heart rate / respiratory rate). They are not
 * measured ECG, plethysmography, or respiration signals, and the UI
 * labels them as simulated illustrations wherever they appear.
 *
 * Each generator is a pure function of phase (position within one
 * beat/breath cycle, [0,1)), which makes them deterministic and unit
 * testable. `waveValue` maps an absolute time + rate to a sample.
 */

export type WaveformKind = "ecg" | "pleth" | "resp";

/** Gaussian bump on a circular phase domain (wraps at 0/1). */
function gauss(phase: number, mu: number, sigma: number): number {
  let d = Math.abs(phase - mu);
  d = Math.min(d, 1 - d);
  return Math.exp(-(d * d) / (2 * sigma * sigma));
}

function wrap(phase: number): number {
  return ((phase % 1) + 1) % 1;
}

/** Synthetic ECG beat: P wave, QRS complex, T wave. Range ≈ [-0.25, 1.02]. */
export function ecgPhase(phase: number): number {
  const p = wrap(phase);
  return (
    0.14 * gauss(p, 0.14, 0.025) - // P wave
    0.12 * gauss(p, 0.235, 0.007) + // Q dip
    1.0 * gauss(p, 0.25, 0.006) - // R spike
    0.22 * gauss(p, 0.265, 0.008) + // S dip
    0.3 * gauss(p, 0.42, 0.032) // T wave
  );
}

/** Synthetic pulse (pleth) wave: fast upstroke peaking early in the
 *  cycle, decay with a dicrotic bump on the shoulder, rest period.
 *  Range ≈ [0, 1.0]. Phase-locked to the heart rate, like a real
 *  pulse-oximeter trace following the ECG. */
export function plethPhase(phase: number): number {
  const p = wrap(phase);
  const stroke = Math.pow(Math.sin(Math.PI * Math.min(p * 1.6, 1)), 1.2);
  const dicrotic = p < 0.7 ? 0.16 * gauss(p, 0.45, 0.03) : 0;
  return stroke + dicrotic;
}

/** Synthetic respiration wave: inhale ~40% of the cycle, exhale ~60%.
 *  Range [0, 1]. */
export function respPhase(phase: number): number {
  const p = wrap(phase);
  const warped = p < 0.4 ? (p / 0.4) * 0.5 : 0.5 + ((p - 0.4) / 0.6) * 0.5;
  return (1 - Math.cos(2 * Math.PI * warped)) / 2;
}

const GENERATORS: Record<WaveformKind, (phase: number) => number> = {
  ecg: ecgPhase,
  pleth: plethPhase,
  resp: respPhase,
};

/**
 * Sample a waveform at absolute time `tSec` for a rate in cycles/minute
 * (heart rate for ecg/pleth, respiratory rate for resp). A null or
 * non-positive rate yields 0 (flat trace — the "no signal" rendering).
 */
export function waveValue(
  kind: WaveformKind,
  tSec: number,
  ratePerMin: number | null | undefined,
): number {
  if (!ratePerMin || ratePerMin <= 0) return 0;
  return GENERATORS[kind]((tSec * ratePerMin) / 60);
}
