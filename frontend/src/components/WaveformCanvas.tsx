import { useEffect, useRef } from "react";
import { waveValue, type WaveformKind } from "../utils/waveforms";

/**
 * Scrolling waveform trace drawn on a canvas.
 *
 * The trace is a pure function of absolute time (see utils/waveforms),
 * so drawing is stateless: each frame samples the visible time window
 * directly — no ring buffers, no drift. These are SIMULATED
 * illustrations derived from the patient's current simulated rates,
 * never measured signals.
 */

const RANGES: Record<WaveformKind, { min: number; max: number }> = {
  ecg: { min: -0.4, max: 1.3 },
  pleth: { min: -0.08, max: 1.2 },
  resp: { min: -0.08, max: 1.1 },
};

interface WaveformCanvasProps {
  kind: WaveformKind;
  /** Beats (ecg/pleth) or breaths (resp) per minute; null → flat trace. */
  rate: number | null;
  color: string;
  height?: number;
  /** Seconds of trace visible across the width. */
  windowSeconds?: number;
  /** Draw a single static trace and stop (used for OCR-friendly mode). */
  frozen?: boolean;
  label: string;
}

export function WaveformCanvas({
  kind,
  rate,
  color,
  height = 64,
  windowSeconds = 6,
  frozen = false,
  label,
}: WaveformCanvasProps) {
  const ref = useRef<HTMLCanvasElement | null>(null);
  const rateRef = useRef(rate);
  rateRef.current = rate;

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    let raf = 0;
    let stopped = false;
    const { min, max } = RANGES[kind];

    const draw = (nowMs: number) => {
      const dpr = window.devicePixelRatio || 1;
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      if (w > 0 && h > 0) {
        const pw = Math.round(w * dpr);
        const ph = Math.round(h * dpr);
        if (canvas.width !== pw || canvas.height !== ph) {
          canvas.width = pw;
          canvas.height = ph;
        }
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, w, h);
        // Faint baseline grid (monitor aesthetic, kept subtle).
        ctx.strokeStyle = "rgba(255,255,255,0.05)";
        ctx.lineWidth = 1;
        for (let gy = 1; gy < 4; gy++) {
          ctx.beginPath();
          ctx.moveTo(0, (h / 4) * gy);
          ctx.lineTo(w, (h / 4) * gy);
          ctx.stroke();
        }
        const r = rateRef.current;
        const tNow = nowMs / 1000;
        ctx.beginPath();
        for (let x = 0; x <= w; x += 2) {
          const t = tNow - ((w - x) / w) * windowSeconds;
          const v = waveValue(kind, t, r);
          const y = h - ((v - min) / (max - min)) * h;
          if (x === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = color;
        ctx.lineWidth = 2;
        ctx.lineJoin = "round";
        ctx.stroke();
      }
      if (!frozen && !stopped) raf = requestAnimationFrame(draw);
    };

    raf = requestAnimationFrame(draw);
    return () => {
      stopped = true;
      cancelAnimationFrame(raf);
    };
  }, [kind, color, windowSeconds, frozen]);

  return (
    <canvas
      ref={ref}
      role="img"
      aria-label={label}
      className="block w-full"
      style={{ height }}
    />
  );
}
