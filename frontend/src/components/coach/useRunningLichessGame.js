import { useEffect, useState } from "react";

const API = `${process.env.REACT_APP_BACKEND_URL || ""}/api`;
const WAIT_MS = 4000;

/**
 * Is this student in a Lichess game, or waiting for one, right now?
 * null while it is being asked.
 *
 * Asked when a play page opens, because the clock of a real game keeps running
 * through a reload: the page has to open on the game, not on the start screen.
 * /live/state is the one address the live-game guard answers mid-game, so this
 * must not ask anything else.
 */
export default function useRunningLichessGame() {
  const [running, setRunning] = useState(null);
  useEffect(() => {
    let gone = false;
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(), WAIT_MS);
    fetch(`${API}/coach/play/live/state`, { credentials: "include", signal: stop.signal })
      .then((response) => (response.ok ? response.json() : null))
      .catch(() => null)
      .then((state) => {
        if (gone) return;
        setRunning(Boolean(state && (state.seeking || (state.game && !state.game.finished))));
      });
    return () => { gone = true; clearTimeout(timer); stop.abort(); };
  }, []);
  return running;
}
