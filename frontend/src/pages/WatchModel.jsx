/**
 * A master game for an opening objective, watched with the coach (scope section 16, T1 section 8).
 *
 * /watch/model?fen=<teaching position>&move=<lesson move>&color=<white|black>
 * The Personal Opening Coach links here when the availability check says a master game
 * reached the lesson's position. Open to every signed-in student.
 */
import { useCallback } from "react";
import { createPortal } from "react-dom";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { ModelWatchOverlay } from "@/components/review/WatchWithCoach";

export default function WatchModel() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const fen = params.get("fen") || "";
  const move = params.get("move") || "";
  const color = params.get("color") === "black" ? "black" : "white";
  const back = params.get("back") || "";
  // Back to the page that sent the student here; a direct link goes home.
  const close = useCallback(() => {
    if (back.startsWith("/")) navigate(back);
    else if (window.history.length > 1) navigate(-1);
    else navigate("/home");
  }, [back, navigate]);

  if (!fen) return <Navigate to="/home" replace />;
  return createPortal(
    <ModelWatchOverlay fen={fen} move={move || null} color={color} onClose={close} />,
    document.body,
  );
}
