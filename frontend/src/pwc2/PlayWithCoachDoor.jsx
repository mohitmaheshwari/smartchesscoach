import { Navigate, useLocation } from "react-router-dom";
import { usePlayTwoForAll } from "./usePageTwo";

/**
 * /play-with-coach: today's page, unless the server has Play with Coach 2's own
 * switch on (PLAY_WITH_COACH_2_FOR_ALL). Then every link to the old address
 * opens version 2, with everything after the "?" kept, so the 60-odd places
 * that name the old address keep working. Switching it off brings the old
 * page back, with no build.
 *
 * Nothing shows until the server has answered: the old page would otherwise
 * start for a moment (a trap link starts a game) and then be thrown away.
 * The answer is the one the menu asks for too, asked once per account. A
 * refused question (during a live Lichess game) reads as "off": the old page
 * already handles a running game.
 */
export default function PlayWithCoachDoor({ user, children }) {
  const location = useLocation();
  const forAll = usePlayTwoForAll(user?.user_id);
  if (forAll === null) return null;
  if (forAll) return <Navigate to={`/play-with-coach-2${location.search}`} replace />;
  return children;
}
