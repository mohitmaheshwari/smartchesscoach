import LichessBoard from "@/components/LichessBoard";

/** The one moment the coach has already proved, while the rest is still being
 *  read (backend/services/first_moment.py). It says which move, and shows the
 *  position after it. It asks nothing: the question belongs to the next scene,
 *  once the whole game has been read, and it is asked about this same move.
 */
export default function FirstMoment({ item }) {
  if (!item?.played?.fen) return null;
  const from = item.played.uci?.slice(0, 2);
  const to = item.played.uci?.slice(2, 4);

  return (
    <div className="fl-while" data-testid="reading-first-moment">
      <p className="fl-lead">
        I’ve already found the moment I want to show you: your {item.san} on
        move {item.move_number}.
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
      <p className="fl-note">I’m still reading the rest of this game.</p>
    </div>
  );
}
