/**
 * The student's openings, one line per family.
 *
 * A row says only what the count can carry (how often they play it) and what
 * the measured habits can carry (a choice that keeps costing them, or not). It
 * never says the student knows or does not know an opening.
 */
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowRight, ChevronDown } from "lucide-react";
import LichessBoard from "@/components/LichessBoard";
import { START_FEN, walk } from "@/components/openings/openingStory";

const NONE = [];

const HOW_OFTEN = {
  regular: "You play this a lot",
  occasional: "You play this sometimes",
  rare: "You have tried this",
};
// The same counts when the opening is the other side's choice: a student with
// White does not play the Scandinavian, they meet it.
const HOW_OFTEN_FACED = {
  regular: "You face this a lot",
  occasional: "You face this sometimes",
  rare: "You have faced this",
};

// Only what is worth the student's attention. "Nothing keeps coming back" is
// true of most rows, so saying it on each one would say nothing.
const EARLY = {
  one_repeated_problem: "One early choice to fix",
  repeated_problems: "A few early choices to fix",
};

export const familyNote = (family) =>
  `${[(family.chosen_by === "opponent" ? HOW_OFTEN_FACED : HOW_OFTEN)[family.familiarity], EARLY[family.early_decisions]].filter(Boolean).join(". ")}.`;

function studiedNote(studied = {}) {
  if (studied.independent) return "Practised on your own";
  if (studied.assisted) return "Practised with help";
  if (studied.lesson_views) return "Lesson opened";
  return "";
}

// "Italian Game: Giuoco Pianissimo 4.c3" reads as "Giuoco Pianissimo" under its
// family: the imported names carry move lists, and the board shows the moves.
const lineNames = (family) => {
  const names = (family.variations || []).map((v) => {
    const name = String(v.name || "").replace(/[\s.]*\d+\..*$/, "").trim();
    return name.split(":").slice(1).join(":").trim() || name;
  });
  return [...new Set(names)].filter((n) => n && n !== family.name);
};

/** The family's first moves, developing on the board when the row opens. */
function DevelopingBoard({ sans, fen, orientation, reduce }) {
  const frames = useMemo(() => {
    const line = walk(START_FEN, sans);
    return line.length ? [{ fen: START_FEN, lastMove: NONE }, ...line] : [{ fen, lastMove: NONE }];
  }, [sans, fen]);
  const [i, setI] = useState(reduce ? frames.length - 1 : 0);
  useEffect(() => {
    if (reduce || i >= frames.length - 1) return undefined;
    const t = setTimeout(() => setI(i + 1), i === 0 ? 500 : 650);
    return () => clearTimeout(t);
  }, [i, frames.length, reduce]);
  return (
    <LichessBoard
      fen={frames[i].fen}
      lastMove={frames[i].lastMove}
      orientation={orientation}
      viewOnly
      interactive={false}
      showDests={false}
      showCoordinates={false}
    />
  );
}

function FamilyRow({ family, side, open, onToggle, reduce }) {
  const done = studiedNote(family.studied);
  const id = `opening-family-${side}-${family.family_key}`;
  return (
    <li className="border-b border-border/60 last:border-b-0" data-testid={id}>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="group flex w-full items-center gap-4 py-3 text-left"
      >
        <span
          /* Chessground sizes its squares in whole pixels, so the slot is a
             multiple of eight and carries no border of its own. */
          className="block w-14 shrink-0 overflow-hidden rounded-control sm:w-16"
          aria-hidden="true"
        >
          {family.preview_fen ? (
            <LichessBoard
              fen={family.preview_fen}
              orientation={side}
              viewOnly
              interactive={false}
              showDests={false}
              showCoordinates={false}
            />
          ) : (
            <span className="grid aspect-square w-full place-items-center bg-muted/50 font-heading text-lead font-semibold text-muted-foreground">
              {family.name.charAt(0)}
            </span>
          )}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block font-heading text-body font-semibold text-foreground">
            {family.name}
          </span>
          <span className="mt-0.5 block text-note text-muted-foreground">{familyNote(family)}</span>
          {done && (
            <span className="mt-0.5 block text-note font-semibold text-foreground/80">{done}</span>
          )}
        </span>
        <ChevronDown
          className={`h-4 w-4 shrink-0 text-muted-foreground transition-transform duration-200 ${
            open ? "rotate-180" : ""
          }`}
        />
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            initial={reduce ? false : { height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={reduce ? { opacity: 0 } : { height: 0, opacity: 0 }}
            transition={{ duration: 0.26, ease: [0.22, 1, 0.36, 1] }}
            className="overflow-hidden"
          >
            <div className="flex flex-col gap-4 pb-5 sm:flex-row">
              {family.preview_fen && (
                <div className="w-full shrink-0 overflow-hidden rounded-control border border-border/60 sm:w-56">
                  <DevelopingBoard
                    sans={family.preview_line_san}
                    fen={family.preview_fen}
                    orientation={side}
                    reduce={reduce}
                  />
                </div>
              )}
              <div className="min-w-0 flex-1">
                {lineNames(family).length > 0 && (
                  <>
                    <p className="text-note font-semibold text-foreground">Lines you have met</p>
                    <ul className="mt-1.5 space-y-1 text-note text-muted-foreground">
                      {lineNames(family).map((n) => (
                        <li key={n}>{n}</li>
                      ))}
                    </ul>
                  </>
                )}
                {family.lesson_key ? (
                  <Link
                    to={`/openings/${family.lesson_key}?player_color=${side}`}
                    className="cg-secondary-action mt-4"
                  >
                    Open the lesson <ArrowRight className="h-4 w-4" />
                  </Link>
                ) : (
                  <p className="mt-3 text-note text-muted-foreground">
                    I do not have a lesson for this one yet.
                  </p>
                )}
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </li>
  );
}

const SHOWN = 5;

function Side({ title, families, side, reduce }) {
  const [openKey, setOpenKey] = useState(null);
  const [all, setAll] = useState(false);
  // The ones with something to fix first, then the ones they play most.
  const ordered = useMemo(
    () => [...families].sort((a, b) => Boolean(EARLY[b.early_decisions]) - Boolean(EARLY[a.early_decisions])),
    [families]
  );
  const shown = all ? ordered : ordered.slice(0, SHOWN);
  return (
    <section aria-label={title}>
      <h3 className="font-heading text-lead font-semibold">{title}</h3>
      {families.length === 0 ? (
        <p className="mt-2 text-body text-muted-foreground">No games with this colour yet.</p>
      ) : (
        <>
          <ul className="mt-2">
            {shown.map((family) => (
              <FamilyRow
                key={family.family_key}
                family={family}
                side={side}
                open={openKey === family.family_key}
                onToggle={() =>
                  setOpenKey((k) => (k === family.family_key ? null : family.family_key))
                }
                reduce={reduce}
              />
            ))}
          </ul>
          {families.length > SHOWN && (
            <button
              type="button"
              className="mt-1 min-h-11 text-note font-semibold text-muted-foreground transition-colors hover:text-foreground"
              aria-expanded={all}
              onClick={() => setAll((v) => !v)}
            >
              {all ? "Show fewer" : `Show all your openings with ${side === "white" ? "White" : "Black"}`}
            </button>
          )}
        </>
      )}
    </section>
  );
}

export default function OpeningFamilies({ white, black, reduce }) {
  const [phoneSide, setPhoneSide] = useState(white.length || !black.length ? "white" : "black");
  return (
    <>
      {/* A phone shows one colour at a time; a desktop has room for both. */}
      <div
        className="mb-4 inline-flex rounded-full bg-muted/60 p-1 lg:hidden"
        role="group"
        aria-label="Which colour"
      >
        {["white", "black"].map((c) => (
          <button
            key={c}
            type="button"
            aria-pressed={phoneSide === c}
            onClick={() => setPhoneSide(c)}
            className={`min-h-10 rounded-full px-5 text-note font-semibold transition-colors ${
              phoneSide === c ? "bg-background text-foreground shadow-e1" : "text-muted-foreground"
            }`}
          >
            As {c === "white" ? "White" : "Black"}
          </button>
        ))}
      </div>
      <div className="grid items-start gap-x-14 gap-y-8 lg:grid-cols-2">
        <div className={phoneSide === "white" ? "" : "hidden lg:block"}>
          <Side title="With White" families={white} side="white" reduce={reduce} />
        </div>
        <div className={phoneSide === "black" ? "" : "hidden lg:block"}>
          <Side title="With Black" families={black} side="black" reduce={reduce} />
        </div>
      </div>
    </>
  );
}
