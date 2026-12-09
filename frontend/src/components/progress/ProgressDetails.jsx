/**
 * Everything else the coach has counted, folded away at the foot of /progress.
 *
 * Nothing here is fetched until the student opens it: the counts run over all
 * of his moves, and most visits never need them. Each block has its own source
 * and renders, or does not, without the others.
 */
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, ChevronDown, Loader2 } from "lucide-react";

import { API } from "@/App";
import LichessBoard from "@/components/LichessBoard";
import HowYouPlayCard from "@/components/coach/HowYouPlayCard";
import ProgressChances from "@/components/progress/ProgressChances";

const evidenceSentence = (item, recent) => {
  const piece = item.piece || "piece";
  const square = item.destination || "that square";
  if (item.outcome === "handled") {
    return `This time, your ${piece} stayed safe on ${square}.`;
  }
  return recent
    ? `It came up again: your ${piece} could be won on ${square}.`
    : `You moved your ${piece} to ${square}, where it could be won.`;
};

/** Two exact positions from his own games, earlier and later. */
export function EvidenceBoard({ item, label, recent = false }) {
  const navigate = useNavigate();
  if (!item) return null;
  const meta = [
    item.opponent ? `against ${item.opponent}` : null,
    item.move_number ? `move ${item.move_number}` : null,
  ].filter(Boolean).join(" · ");
  return (
    <article className="cg-panel overflow-hidden">
      <div className="flex items-center justify-between gap-3 border-b border-border/60 px-4 py-3">
        <p className="cg-eyebrow">{label}</p>
        <p className="text-meta text-muted-foreground">{meta}</p>
      </div>
      <div className="grid gap-4 p-4 sm:grid-cols-[minmax(150px,220px)_1fr] sm:items-center">
        <div className="aspect-square w-full overflow-hidden rounded-xl">
          <LichessBoard
            fen={item.fen}
            orientation={item.fen?.split(" ")[1] === "b" ? "black" : "white"}
            viewOnly
            interactive={false}
            showDests={false}
          />
        </div>
        <div>
          <p className="text-body font-medium text-foreground">{evidenceSentence(item, recent)}</p>
          {item.move_san && (
            <p className="mt-2 text-note text-muted-foreground">You played {item.move_san}.</p>
          )}
          {item.game_id && (
            <button
              type="button"
              onClick={() => navigate(`/game/${encodeURIComponent(item.game_id)}`)}
              className="cg-secondary-action mt-4"
            >
              Review the game <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          )}
        </div>
      </div>
    </article>
  );
}

const read = (path) =>
  fetch(`${API}${path}`, { credentials: "include" })
    .then((r) => (r.ok ? r.json() : null))
    .catch(() => null);

function Loaded({ habits }) {
  const [chances, setChances] = useState(undefined);
  const [journey, setJourney] = useState(null);

  useEffect(() => {
    let alive = true;
    read("/progress/chances").then((d) => alive && setChances(d));
    read("/progress/complete-coaching").then((d) => alive && setJourney(d));
    return () => { alive = false; };
  }, []);

  const before = journey?.enabled ? journey.evidence_examples?.before : null;
  const recent = journey?.enabled ? journey.evidence_examples?.recent : null;

  return (
    <div className="space-y-5 pt-5" data-testid="progress-details-body">
      {habits?.length > 0 && (
        <section className="cg-panel p-5 md:p-6" data-testid="progress-habits">
          <h3 className="font-heading text-lead text-foreground">What has been costing you</h3>
          <ul className="mt-3 divide-y divide-border/60">
            {habits.map((h) => (
              <li key={h.label} className="flex flex-wrap justify-between gap-x-5 gap-y-0.5 py-3">
                <span className="text-body font-medium text-foreground">{h.label}</span>
                <span className="text-note text-muted-foreground">{h.text}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {chances === undefined ? (
        <div className="grid place-items-center p-8" aria-label="Loading the details">
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        </div>
      ) : chances?.has_evidence ? (
        <div className="[&>section]:p-5 [&>section]:md:p-6">
          <ProgressChances data={chances} />
        </div>
      ) : (
        <p className="text-note text-muted-foreground" data-testid="progress-details-empty">
          {chances ? "There is nothing more to count yet." : "The counts did not load this time."}
        </p>
      )}
      <HowYouPlayCard />
      {(before || recent) && (
        <div className="grid gap-5 lg:grid-cols-2" data-testid="progress-evidence">
          <EvidenceBoard item={before} label="Earlier" />
          <EvidenceBoard item={recent} label="Recently" recent />
        </div>
      )}
    </div>
  );
}

export default function ProgressDetails({ habits }) {
  const [opened, setOpened] = useState(false);
  return (
    <details
      className="group border-t border-border/60 pt-4"
      data-testid="progress-details"
      onToggle={(e) => { if (e.currentTarget.open) setOpened(true); }}
    >
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 text-body font-semibold text-foreground [&::-webkit-details-marker]:hidden">
        <ChevronDown className="h-4 w-4 transition-transform group-open:rotate-180" aria-hidden="true" />
        Everything I have counted
      </summary>
      {opened && <Loaded habits={habits} />}
    </details>
  );
}
