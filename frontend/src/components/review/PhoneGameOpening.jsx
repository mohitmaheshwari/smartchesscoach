import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";

/**
 * The phone review before its first move: what the coach says about the game,
 * Start, and everything else folded away. `words` is null while it is on its
 * way; when there are none, the board and Start are the whole screen.
 */
export default function PhoneGameOpening({ words, start, children }) {
  const [open, setOpen] = useState(false);

  return (
    <>
      {words === null ? (
        // The height of four lines, so Start stays put when they arrive.
        <div className="h-[104px] animate-pulse space-y-3 pt-1.5 motion-reduce:animate-none" data-testid="opening-words-loading" aria-hidden="true">
          {["w-full", "w-11/12", "w-5/6", "w-2/3"].map((w) => <div key={w} className={`h-3.5 rounded bg-foreground/10 ${w}`} />)}
        </div>
      ) : words.length > 0 && (
        <p className="text-base leading-relaxed text-foreground" data-testid="opening-words">{words.join(" ")}</p>
      )}
      {start}
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} data-testid="more-about-game"
              className="flex min-h-[48px] w-full items-center justify-between rounded-xl border border-border px-4 text-sm font-medium text-foreground">
        More about this game
        <ChevronDown className={`h-4 w-4 text-muted-foreground transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && <div className="space-y-3" data-testid="more-about-game-content">{children}</div>}
    </>
  );
}

/** What else the coach could say about this game: nothing said above Start. */
export function PhoneGameMore({ opening, onOpenMove }) {
  const more = opening?.more || [];
  if (!more.length) return null;
  return (
    <div className="rounded-xl border border-border" data-testid="more-lines">
      {more.map((line) => (
        <button key={`${line.move_number}-${line.side}-${line.san}`} type="button" data-testid="more-line"
                onClick={() => onOpenMove?.({ move_number: line.move_number, move_san: line.san, side: line.side })}
                className="flex min-h-[48px] w-full items-center gap-3 border-b border-border px-4 py-2.5 text-left text-sm leading-snug text-foreground last:border-b-0">
          <span className="w-8 shrink-0 font-mono text-muted-foreground">{line.move_number}.</span>
          <span className="min-w-0 flex-1">{line.text}</span>
          <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        </button>
      ))}
    </div>
  );
}
