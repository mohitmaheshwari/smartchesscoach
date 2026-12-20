import LichessBoard from "@/components/LichessBoard";

/** The one moment the coach has already proved, shown while the rest of the
 *  game is still being read (backend/services/first_moment.py: a quick look
 *  picks the worst-looking moves, and a full-depth check proves them).
 *  It shows the position after their move, with the move marked. It names no
 *  move and no number: a student's text carries neither.
 *  It asks nothing: the question belongs to the next scene, once the whole
 *  review is ready, and it is asked about this same move.
 */
export default function FirstMoment({ item }) {
  if (!item?.played?.fen) return null;
  const from = item.played.uci?.slice(0, 2);
  const to = item.played.uci?.slice(2, 4);

  return (
    <div className="fl-while" data-testid="reading-first-moment">
      <p className="fl-lead">
        I’ve already found the moment I want to show you.
      </p>
      <div className="fl-board">
        <LichessBoard
          fen={item.played.fen}
          orientation={item.you_are === "black" ? "black" : "white"}
          interactive={false}
          viewOnly
          lastMove={from && to ? [from, to] : null}
          showCoordinates={false}
          edgeCoordinates
        />
      </div>
      {/* The full read starts after this moment is proved, so it is still running. */}
      <p className="fl-note">I’m still reading the rest of this game.</p>
    </div>
  );
}
