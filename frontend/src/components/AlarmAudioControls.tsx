/** Alarm audio controls (Task 6): explicit status + the three
 *  actions an operator needs — Enable Alarm Audio (the browser
 *  unlock gesture), Test Alarm Sound (speaker check that creates
 *  no alerts and writes nothing), and Mute.
 *
 *  Rendered on the Command Center and in Settings (System page).
 *  Critical alerts stay fully visible when audio is muted or
 *  blocked — sound is an addition to, never a replacement for,
 *  the visual alert path. All alerts here are simulated research
 *  warnings, not confirmed clinical diagnoses. */
import { useSyncExternalStore } from "react";
import { Volume2, VolumeX, BellRing, Unlock } from "lucide-react";
import { alarmAudio, type AudioStatus } from "../utils/alarmAudio";
import { Button } from "./ui";
import { cn } from "../utils/cn";

const STATUS_COPY: Record<AudioStatus, { label: string; cls: string }> = {
  enabled: {
    label: "Audio: Enabled",
    cls: "bg-emerald-500/15 text-emerald-300",
  },
  muted: {
    label: "Audio: Muted",
    cls: "bg-ink-700 text-fog-300",
  },
  blocked: {
    label: "Audio: Browser Blocked — click Enable Alarm Audio",
    cls: "bg-amber-500/15 text-amber-300",
  },
  error: {
    label: "Audio: Playback Error",
    cls: "bg-red-500/15 text-red-300",
  },
};

export function AlarmAudioControls() {
  const status = useSyncExternalStore(
    (fn) => alarmAudio.subscribe(fn),
    () => alarmAudio.status(),
    () => "blocked" as AudioStatus, // SSR: no gesture has happened
  );
  const copy = STATUS_COPY[status];
  return (
    <section
      aria-label="Alarm audio"
      className="panel flex flex-wrap items-center gap-x-4 gap-y-2 p-3"
    >
      <span
        className={cn(
          "inline-flex items-center gap-2 rounded-full px-3 py-1.5 " +
          "text-[12px] font-bold tracking-wide",
          copy.cls,
        )}
        role="status"
      >
        {status === "muted" ? <VolumeX size={13} /> : <Volume2 size={13} />}
        {copy.label}
      </span>
      <p className="text-[11px] text-fog-500">
        Alarms sound only for NEW simulated sepsis / cardiac warnings
        — research prototype, not a clinical device. Alerts stay
        visible even when audio is muted or blocked.
      </p>
      <div className="ml-auto flex flex-wrap items-center gap-2">
        {(status === "blocked" || status === "error") && (
          <Button variant="primary" onClick={() => alarmAudio.arm()}>
            <Unlock size={13} /> Enable Alarm Audio
          </Button>
        )}
        <Button
          variant="secondary"
          onClick={() => alarmAudio.testAlarm()}
        >
          <BellRing size={13} /> Test Alarm Sound
        </Button>
        {status === "muted" ? (
          <Button variant="secondary" onClick={() => alarmAudio.arm()}>
            <Volume2 size={13} /> Unmute
          </Button>
        ) : (
          <Button variant="secondary" onClick={() => alarmAudio.disarm()}>
            <VolumeX size={13} /> Mute
          </Button>
        )}
      </div>
    </section>
  );
}
