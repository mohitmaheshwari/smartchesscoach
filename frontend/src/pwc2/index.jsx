import { Navigate } from "react-router-dom";
import CoachPlay2 from "./CoachPlay2";
import usePageTwo from "./usePageTwo";

/** /play-with-coach-2: the new game screen, only for an account the server
 *  opens it for. Everyone else gets today's page. */
export default function PlayWithCoach2({ user }) {
  const open = usePageTwo("play_2", user?.user_id);
  if (open === null) return null;
  return open ? <CoachPlay2 user={user} /> : <Navigate to="/play-with-coach" replace />;
}
