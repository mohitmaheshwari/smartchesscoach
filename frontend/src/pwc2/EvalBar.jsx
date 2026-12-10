/**
 * EvalBar - Visual evaluation bar showing position advantage
 * 
 * A vertical bar that fills its container height:
 * - Score displayed in the CENTER of the bar for readability, on a label that
 *   may be wider than the bar: the bar clips its colours, never the number
 * - Can be hidden during pedagogical opponent moves (hide_eval mode)
 */

const EvalBar = ({ evaluation, userColor, orientation = "white", hidden = false, gameOver = false, fen = "" }) => {
  const { score, mate_in } = evaluation || { score: 0, mate_in: null };
  
  // "M1" beside a finished game is about a move that will never be played.
  const done = mate_in === 0 || (gameOver && mate_in !== null);

  // If hidden, show a mystery bar
  if (hidden) {
    return (
      <div 
        className="w-full h-full flex flex-col rounded overflow-hidden border border-zinc-700 relative select-none bg-gradient-to-b from-zinc-800 via-zinc-700 to-zinc-800"
        data-testid="eval-bar"
        title="Evaluation hidden - find the opportunity!"
      >
        <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
          <div className="px-2 py-1.5 rounded text-xs font-bold leading-none whitespace-nowrap shadow-md bg-amber-500 text-white animate-pulse">
            ?
          </div>
        </div>
      </div>
    );
  }
  
  // Calculate percentage for the bar (50% = equal, >50% = white advantage)
  const getBarPercentage = () => {
    // Mate in none: it has happened, to whoever is to move.
    if (mate_in === 0) return String(fen).split(" ")[1] === "b" ? 100 : 0;
    if (mate_in !== null) {
      return mate_in > 0 ? 95 : 5;
    }
    const clamped = Math.max(-10, Math.min(10, score));
    return 50 + (clamped * 4.5);
  };
  
  const whitePercent = getBarPercentage();
  
  // Determine display text with sign
  const getEvalText = () => {
    if (done) return "";
    if (mate_in !== null) {
      const sign = mate_in > 0 ? "+" : "-";
      return `${sign}M${Math.abs(mate_in)}`;
    }
    if (Math.abs(score) < 0.1) return "0.0";
    const sign = score > 0 ? "+" : "-";
    const size = Math.abs(score);
    // Past ten the decimal says nothing, and it is the widest thing here.
    return `${sign}${size >= 10 ? size.toFixed(0) : size.toFixed(1)}`;
  };
  
  // Determine who is winning
  const isWhiteWinning = score > 0.3 || (mate_in !== null && mate_in > 0);
  const isBlackWinning = score < -0.3 || (mate_in !== null && mate_in < 0);
  
  // Color coding based on user's perspective
  const userIsWhite = userColor === "white";
  const userWinning = (userIsWhite && isWhiteWinning) || (!userIsWhite && isBlackWinning);
  const userLosing = (userIsWhite && isBlackWinning) || (!userIsWhite && isWhiteWinning);
  
  return (
    <div 
      className="w-full h-full relative select-none"
      data-testid="eval-bar"
      data-orientation={orientation}
      title={done ? "Game over" : `Evaluation: ${getEvalText()}`}
    >
      <div className={`absolute inset-0 flex ${orientation === "black" ? "flex-col-reverse" : "flex-col"} rounded overflow-hidden border border-zinc-700`}>
        {/* Black portion: top, or bottom when Black sits at the bottom */}
        <div
          className="bg-zinc-800 transition-all duration-500 ease-out"
          style={{ height: `${100 - whitePercent}%` }}
        />

        {/* White portion */}
        <div
          className="bg-zinc-200 transition-all duration-500 ease-out"
          style={{ height: `${whitePercent}%` }}
        />
      </div>

      {/* Outside the clipped box above: at 24px the bar cut "-4.6" in half. */}
      <div 
        className="absolute inset-0 flex items-center justify-center pointer-events-none"
      >
        {!done && <div 
          className={`shrink-0 px-0.5 py-1 rounded text-[11px] font-bold leading-none tabular-nums whitespace-nowrap shadow-md ${
            userWinning 
              ? "bg-green-500 text-white" 
              : userLosing 
                ? "bg-red-500 text-white"
                : "bg-zinc-600 text-white"
          }`}
          data-testid="eval-text"
        >
          {getEvalText()}
        </div>}
      </div>
    </div>
  );
};

export default EvalBar;
