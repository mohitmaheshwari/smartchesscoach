/**
 * OpeningLibrary — every lesson there is, deliberately kept out of the way.
 *
 * T1 §2: "The opening library must not dominate the experience." So it is
 * the last thing on the page, closed until asked for, and when it opens it
 * is a searchable list of the two colours rather than a wall of equal-weight
 * cards competing with the coach's one recommendation.
 *
 * Each row shows the position the lesson starts from, played out from
 * `first_moves` (routes/openings.py library_list), so the student recognises
 * the opening by sight instead of by name.
 */
import { useMemo, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Chess } from "chess.js";
import { ChevronDown, ChevronRight, Library, Search } from "lucide-react";

import LichessBoard from "@/components/LichessBoard";

/* The library gives the main line as SAN. Playing it out is what lets every
   row show the position it is about. Moves missing or unparseable -> no
   board rather than a guessed position. */
export function positionFromMoves(moves) {
  if (!Array.isArray(moves) || moves.length === 0) return null;
  try {
    const game = new Chess();
    for (const san of moves) {
      if (typeof san !== "string" || !san.trim()) return null;
      game.move(san);
    }
    const history = game.history({ verbose: true });
    if (!history.length) return null;
    const final = history[history.length - 1];
    return { fen: game.fen(), lastMove: [final.from, final.to] };
  } catch {
    return null;
  }
}

function Thumb({ position, orientation, className = "" }) {
  if (!position) {
    /* A lesson we have no line for still holds its slot: without it one row
       starts at a different x than its neighbours. */
    return <div aria-hidden="true" className={`rounded-control bg-muted/40 ${className}`} />;
  }
  return (
    <div className={`overflow-hidden rounded-control border border-border/60 ${className}`}>
      <LichessBoard
        fen={position.fen}
        orientation={orientation === "black" ? "black" : "white"}
        lastMove={position.lastMove}
        viewOnly
        interactive={false}
        showDests={false}
        showCoordinates={false}
      />
    </div>
  );
}

export default function OpeningLibrary({ openings = [], count = 0, onOpen, defaultOpen = false }) {
  const reduce = useReducedMotion();
  const [open, setOpen] = useState(defaultOpen);
  const [query, setQuery] = useState("");
  const inputRef = useRef(null);

  const positions = useMemo(() => {
    const map = new Map();
    for (const entry of openings) {
      const position = positionFromMoves(entry.first_moves);
      if (position) map.set(entry.key, position);
    }
    return map;
  }, [openings]);

  const groups = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const match = (o) =>
      !needle ||
      String(o.name || "").toLowerCase().includes(needle) ||
      String(o.eco || "").toLowerCase().includes(needle);
    const sorted = [...openings].filter(match)
      .sort((a, b) => String(a.name || "").localeCompare(String(b.name || "")));
    return [
      { id: "white", label: "Lessons as White", rows: sorted.filter((o) => o.color !== "black") },
      { id: "black", label: "Lessons as Black", rows: sorted.filter((o) => o.color === "black") },
    ];
  }, [openings, query]);

  const total = count || openings.length;

  return (
    <section className="mt-16" data-testid="opening-library">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => {
          setOpen((v) => !v);
          if (!open) setTimeout(() => inputRef.current?.focus(), 360);
        }}
        className="group flex w-full items-center gap-4 rounded-card border border-border bg-card/50 p-5 text-left transition-colors hover:bg-card"
      >
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-control bg-muted">
          <Library className="h-4 w-4 text-muted-foreground" aria-hidden />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block font-heading text-base font-semibold text-foreground">
            Every opening lesson
          </span>
          <span className="mt-0.5 block text-note text-muted-foreground">
            {total} lessons, for when you want to look around rather than be taught.
          </span>
        </span>
        <ChevronDown
          className={`h-4 w-4 shrink-0 text-muted-foreground transition-transform duration-300 ${open ? "rotate-180" : ""}`}
          aria-hidden
        />
      </button>

      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            key="library-body"
            initial={reduce ? false : { height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={reduce ? { opacity: 0 } : { height: 0, opacity: 0 }}
            transition={{ duration: 0.38, ease: [0.22, 1, 0.36, 1] }}
            className="overflow-hidden"
          >
            <div className="pt-5">
              <label className="relative block max-w-sm">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
                <input
                  ref={inputRef}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  type="search"
                  placeholder="Find an opening"
                  aria-label="Find an opening"
                  className="w-full rounded-control border border-border bg-background py-2 pl-9 pr-3 text-note text-foreground placeholder:text-muted-foreground focus:border-foreground/30 focus:outline-none"
                />
              </label>

              {groups.map((group) =>
                group.rows.length === 0 ? null : (
                  <div key={group.id} className="mt-7">
                    <h3 className="cg-eyebrow mb-3">{group.label}</h3>
                    <ul className="grid grid-cols-1 gap-2 lg:grid-cols-2">
                      {group.rows.map((opening) => (
                        <li key={opening.key}>
                          <button
                            type="button"
                            data-card="library-opening"
                            onClick={() => onOpen(opening)}
                            className="group flex w-full items-center gap-3 rounded-card border border-border bg-card/50 p-3 text-left transition-colors hover:bg-card"
                          >
                            <Thumb
                              position={positions.get(opening.key)}
                              orientation={opening.color}
                              className="aspect-square w-14 shrink-0"
                            />
                            <span className="min-w-0 flex-1">
                              <span className="block truncate text-note font-medium text-foreground">
                                {opening.name}
                              </span>
                              {opening.eco && (
                                <span className="mt-0.5 block font-mono text-meta text-muted-foreground">
                                  {opening.eco}
                                </span>
                              )}
                            </span>
                            <ChevronRight
                              className="h-4 w-4 shrink-0 text-muted-foreground transition-transform duration-200 group-hover:translate-x-1"
                              aria-hidden
                            />
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                )
              )}

              {groups.every((g) => g.rows.length === 0) && (
                <p className="mt-6 text-note text-muted-foreground">
                  No lesson matches “{query}”.
                </p>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}
