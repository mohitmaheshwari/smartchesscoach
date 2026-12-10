import { ChevronLeft, ChevronRight, Play, Undo2 } from "lucide-react";

const SIDE = "flex h-12 w-12 shrink-0 items-center justify-center rounded-xl border border-foreground/15 text-foreground "
  + "transition-colors active:bg-foreground/10 disabled:opacity-35";
const MIDDLE = "flex h-12 min-w-0 flex-1 items-center justify-center gap-2 rounded-xl text-base font-semibold "
  + "transition-colors disabled:opacity-50";

/**
 * Back, the one thing to do here, forward: the review's controls on a phone.
 * With nothing to show, the middle button is the next move, so a thumb can stay
 * where it is for the whole game.
 *
 * `onMain` is for when the middle button should go further than one move: to
 * the next move the coach named, say. The arrows always go one move.
 */
export default function PhoneMoveBar({
  onBack, onNext, onShow, onStopShowing, showing = false, nextLabel = "Next move", lead = false,
  onMain, mainOff = false,
}) {
  const go = onMain || onNext;
  const main = (strong) => (
    <button type="button" className={`${MIDDLE} ${strong ? "bg-primary text-primary-foreground" : "border border-primary/50 text-foreground"}`}
            onClick={go || undefined} disabled={mainOff || !go} data-testid="phone-next-wide">
      {nextLabel}
    </button>
  );
  return (
    <div className="flex items-center gap-2.5" data-testid="phone-move-bar">
      <button type="button" className={SIDE} onClick={onBack || undefined} disabled={!onBack}
              aria-label="Previous move" data-testid="phone-back">
        <ChevronLeft className="h-5 w-5" />
      </button>
      {showing ? (
        <button type="button" className={`${MIDDLE} border border-foreground/20 text-foreground`}
                onClick={onStopShowing} data-testid="phone-back-to-game">
          <Undo2 className="h-4 w-4" /> Back to the game
        </button>
      ) : onShow ? (
        <>
          <button type="button" className={`${MIDDLE} whitespace-nowrap bg-primary text-primary-foreground`}
                  onClick={onShow} data-testid="phone-show-me">
            {!onMain && <Play className="h-4 w-4 fill-current" />} Show me
          </button>
          {onMain && main(false)}
        </>
      ) : main(lead)}
      <button type="button" className={SIDE} onClick={onNext || undefined} disabled={!onNext}
              aria-label="Next move" data-testid="phone-next">
        <ChevronRight className="h-5 w-5" />
      </button>
    </div>
  );
}
