/**
 * The mute button for board sounds (T2, 2026-12-09). One preference for every
 * board, kept in the browser.
 *
 * Pages with the app's header show it there. A page with boards and no header
 * gets the small floating one, so there is always exactly one place to find it.
 */
import { useEffect, useSyncExternalStore } from "react";
import { Volume2, VolumeX } from "lucide-react";
import { isMuted, onMuteChange, setMuted, wantSound } from "@/lib/chessSounds";

/** [soundOff, setSoundOff], the same everywhere on the page. */
export function useBoardMuted() {
  const muted = useSyncExternalStore(onMuteChange, isMuted, () => false);
  return [muted, setMuted];
}

// How many audible boards and how many mute buttons are on the page right now.
const counts = { boards: 0, buttons: 0 };
const listeners = new Set();
const subscribe = (fn) => { listeners.add(fn); return () => { listeners.delete(fn); }; };
const count = (what, by) => { counts[what] += by; listeners.forEach((fn) => fn()); };
const needsFloating = () => counts.boards > 0 && counts.buttons === 0;

/** Called by every audible board while it is on the page. */
export function useAudibleBoard(audible) {
  useEffect(() => {
    if (!audible) return undefined;
    wantSound();
    count("boards", 1);
    return () => count("boards", -1);
  }, [audible]);
}

/** Called by anything that shows a mute button of its own. */
export function useMuteButtonShown() {
  useEffect(() => {
    count("buttons", 1);
    return () => count("buttons", -1);
  }, []);
}

function SoundButton({ className, label = false, iconClass = "w-4 h-4", testId }) {
  const [off, setOff] = useBoardMuted();
  const Icon = off ? VolumeX : Volume2;
  return (
    <button type="button" onClick={() => setOff(!off)} className={className} aria-pressed={!off}
            aria-label={off ? "Turn board sound on" : "Turn board sound off"}
            title={off ? "Board sound off" : "Board sound on"} data-testid={testId}>
      <Icon className={iconClass} strokeWidth={1.5} aria-hidden="true" />
      {label && <span className="text-note">{off ? "Sound off" : "Sound on"}</span>}
    </button>
  );
}

export default function BoardSoundToggle(props) {
  useMuteButtonShown();
  return <SoundButton testId="sound-toggle" {...props} />;
}

/** Mounted once for the whole app; shows itself only where nothing else does. */
export function FloatingBoardSoundToggle() {
  const show = useSyncExternalStore(subscribe, needsFloating, () => false);
  if (!show) return null;
  return (
    <SoundButton testId="sound-toggle-floating"
      className="absolute right-3 top-3 lg:fixed lg:left-3 lg:right-auto lg:top-auto lg:bottom-4 z-40 flex h-11 w-11 items-center justify-center rounded-full border border-border bg-background/90 text-muted-foreground shadow-md backdrop-blur hover:text-foreground" />
  );
}
