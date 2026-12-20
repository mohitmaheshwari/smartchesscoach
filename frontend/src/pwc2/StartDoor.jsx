import { useEffect, useLayoutEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowUpDown } from "lucide-react";

import { API } from "@/App";
import Layout from "@/components/Layout";
import { Button } from "@/components/ui/button";
import { START_FEN } from "@/components/openings/openingStory";
import { readCoachAccess } from "@/lib/coachPlayAccess";
import { isOpeningPractice, OPENING_PRACTICE_LEDE } from "@/lib/openingPractice";
import LichessBoard from "./LichessBoard";
import { Speech } from "./UnifiedCoachPanel";
import "./pwc-room.css";

export const NOTHING_TO_SAY = "Ready when you are.";
const WELCOME_MS = 2500;

/** What the coach truly has to say to this student, or null when that is nothing. */
async function fetchWelcome(signal) {
  const response = await fetch(`${API}/coach/play/welcome`, { credentials: "include", signal });
  const data = response.ok ? await response.json() : null;
  return data?.words || null;
}

/** The coach opening the door: the board is set up, and one thing to press. */
const StartDoor = ({
  user, loading, experienceLoading, experienceConfig, upgradeInfo,
  practiceMode, practicePosition, selectedColor, setSelectedColor,
  startGame, onLearnOpening, onPlayLichess, onModeSelected,
}) => {
  const navigate = useNavigate();
  useLayoutEffect(() => { window.scrollTo(0, 0); }, []);
  // undefined while it is being asked, so the coach never changes its mind mid-sentence.
  const [welcome, setWelcome] = useState(undefined);
  useEffect(() => {
    if (practiceMode) return undefined;
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(), WELCOME_MS);
    let gone = false;
    fetchWelcome(stop.signal).catch(() => null).then((words) => { if (!gone) setWelcome(words); });
    return () => { gone = true; clearTimeout(timer); stop.abort(); };
  }, [practiceMode]);

  const { coachAllowed, playAllowed, upgradeHref } = readCoachAccess({
    experienceConfig, upgradeInfo, gameMode: "coach",
  });
  const busy = loading || experienceLoading;
  const play = (gameMode) => {
    onModeSelected?.(gameMode);
    startGame({ gameMode });
  };

  let words = welcome || NOTHING_TO_SAY;
  let after = null;
  let start = { label: "Start", act: () => play("coach") };
  if (practiceMode) {
    words = isOpeningPractice(practicePosition) ? "Let’s practise your opening." : "Let’s play this moment again.";
    after = isOpeningPractice(practicePosition) ? OPENING_PRACTICE_LEDE : "Try a different plan from here.";
  }
  if (!coachAllowed) {
    // The server's own message here is an advertisement, not a coach speaking.
    words = playAllowed
      ? "You’ve had today’s game with me. You can still play, but I won’t talk."
      : "You’ve had today’s game with me.";
    after = null;
    start = playAllowed
      ? { label: "Start", act: () => play("play") }
      : { label: "See coaching access", act: () => navigate(upgradeHref) };
  }

  const theirs = selectedColor === "white" ? "black" : "white";
  const other = theirs === "white" ? "White" : "Black";
  return (
    <Layout user={user} fullBleed>
      <div className="experience-page experience-pwc-page pwc-root pwc-unified pwc-lesson pwc-door flex flex-col flex-1 min-h-0">
        <div className="pwc-shell" data-testid="unified-coach-play-setup">
          <div className="pwc-board-col">
            <div className="flex flex-1 min-h-0 flex-col">
              <div className="w-full mx-auto max-w-[min(96vw,calc(100dvh-340px))] lg:max-w-[min(calc(100vh-230px),100%)]">
                <div className="pwc-room-bar">
                  <div className="pwc-room-who">
                    <span className="pwc-room-dot" data-color={theirs} />Coach
                  </div>
                </div>
                <div className="experience-board-stage relative aspect-square overflow-hidden rounded-lg">
                  <LichessBoard
                    fen={(practiceMode && practicePosition?.fen) || START_FEN}
                    orientation={selectedColor}
                    interactive={false}
                    viewOnly
                  />
                </div>
                <div className="pwc-room-bar mt-2">
                  <div className="pwc-room-who">
                    <span className="pwc-room-dot" data-color={selectedColor} />You
                  </div>
                  {!practiceMode && (
                    <button
                      type="button"
                      className="pwc-room-tool"
                      onClick={() => setSelectedColor(theirs)}
                      data-testid="door-other-side"
                    >
                      <ArrowUpDown className="h-4 w-4" aria-hidden="true" />
                      <span>Play {other}</span>
                    </button>
                  )}
                </div>
              </div>
            </div>
          </div>
          <div className="pwc-coach-col pwc-sheet-hold">
            <div className="pwc-coach-body">
              <section className="pwc-room-panel" data-testid="door-panel">
                <header className="pwc-room-head pwc-hold-aside">
                  <span className="pwc-room-face" aria-hidden="true">♞</span>
                  <p className="pwc-room-name">Your coach</p>
                </header>
                {welcome !== undefined || practiceMode || !coachAllowed
                  ? <Speech words={words} after={after} />
                  : <div className="pwc-door-waiting" />}
                <Button
                  className="h-12 w-full text-base"
                  disabled={busy}
                  onClick={start.act}
                  data-testid="unified-start-game"
                >
                  {busy ? "One moment…" : start.label}
                </Button>
                <div className="pwc-door-links">
                  {!coachAllowed && playAllowed ? (
                    <button type="button" onClick={() => navigate(upgradeHref)}>See coaching access</button>
                  ) : coachAllowed && !practiceMode && (
                    <>
                      <button type="button" onClick={onLearnOpening} disabled={busy} data-testid="unified-learn-opening">
                        Learn an opening<span className="pwc-door-more"> with me</span>
                      </button>
                      <button type="button" onClick={() => play("play")} disabled={busy} data-testid="door-just-a-game">
                        Just a game
                      </button>
                    </>
                  )}
                  {onPlayLichess && !practiceMode && (
                    <button type="button" onClick={onPlayLichess} data-testid="door-lichess">
                      Play on Lichess
                    </button>
                  )}
                </div>
              </section>
            </div>
          </div>
        </div>
      </div>
    </Layout>
  );
};

export default StartDoor;
