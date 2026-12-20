import { useState } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import CoachPlay2 from "./CoachPlay2";
import LichessRoom from "./LichessRoom";
import usePageTwo from "./usePageTwo";
import useRunningLichessGame from "@/components/coach/useRunningLichessGame";

const PAGE = "/play-with-coach-2";

/**
 * /play-with-coach-2: the new game screen, only for an account the server opens
 * it for. Everyone else gets today's page.
 *
 * A game against a person is a room of its own here, never a part of
 * CoachPlay2: opening it takes the coach's whole page away, so no evaluation,
 * arrow or word from a coach game can still be on screen when a Lichess game
 * starts (fair play: see live_play_guard.py).
 *
 * A game already running opens first and for everyone, whatever the address
 * says: after a reload, or after the browser's Back button. The question "is
 * the new page open for you?" is refused mid-game, and the clock does not wait.
 */
export default function PlayWithCoach2({ user }) {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const found = useRunningLichessGame();
  const [left, setLeft] = useState(false);
  const [playing, setPlaying] = useState(false);
  const inGame = playing || Boolean(found && !left);
  const open = usePageTwo("play_2", found === null || inGame ? null : user?.user_id);

  if (found === null) return null;
  if (!inGame) {
    if (open === null) return null;
    if (!open) return <Navigate to="/play-with-coach" replace />;
    if (params.get("play") !== "lichess") {
      return <CoachPlay2 user={user} onPlayLichess={() => navigate(`${PAGE}?play=lichess`)} />;
    }
  }
  return (
    <LichessRoom
      user={user}
      onPlaying={setPlaying}
      onExit={() => {
        setLeft(true);
        navigate(PAGE, { replace: true });
      }}
    />
  );
}
