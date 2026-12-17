import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { API } from "@/App";
import Layout from "@/components/Layout";
import LichessBoard from "@/components/LichessBoard";
import { Button } from "@/components/ui/button";

// "The defensive move": a lesson for strong students, built from their own
// games (backend services/defensive_move_lesson.py). Every chess fact on this
// page comes from the server (python-chess and the engine); the page only
// shows it. What comes after the practice is decided by the server from his
// answers (coach memory), never by this page.

// API is read when called, never at import: App.js imports this page before
// it defines API.
const call = async (path, body) => {
  const res = await fetch(`${API}/lessons/defensive-move${path}`, body === undefined ? { credentials: "include" } : {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${path} ${res.status}`);
  return res.json();
};

const COUNT = { show: 1, guided: 1, practice: 3, worked: 1, harder: 2 };
// Pages that leave the idea unnamed: an answer there with no hint is "alone".
const UNNAMED = new Set(["practice", "harder"]);
const HEADINGS = {
  show: "From your own game",
  guided: "Your turn, with the idea on the page",
  practice: "Practice",
  worked: "A worked example",
  harder: "Practice",
};
const STATE_WORDS = {
  no_evidence: "Not enough answers yet to say.",
  with_help: "Right so far, but only with help.",
  struggling: "Several of these went wrong on the first try.",
  solid_alone: "You found these on your own.",
  slipped: "You had this, then the last one went wrong.",
  used_in_games: "You are doing this in your own games.",
};

export default function DefensiveMoveLesson({ user }) {
  const [intro, setIntro] = useState(null);
  const [error, setError] = useState(null);
  const [phase, setPhase] = useState(null); // null = intro, "end" = the coach's decision
  const [items, setItems] = useState([]);
  const [index, setIndex] = useState(0);
  const [loading, setLoading] = useState(false);
  const [hint, setHint] = useState(null);
  const [show, setShow] = useState(null);
  const [result, setResult] = useState(null);
  const [lastMove, setLastMove] = useState(null);
  const [decision, setDecision] = useState(null);
  const [empty, setEmpty] = useState(false); // no position of his passed the engine
  const [used, setUsed] = useState([]);
  const [busy, setBusy] = useState(false);
  const boardRef = useRef(null);

  useEffect(() => {
    call("")
      .then((d) => { setIntro(d); setDecision({ state: d.state, evidence: d.evidence, next: d.next, picker: d.picker }); })
      .catch(() => setError("This lesson could not be loaded."));
  }, []);

  const item = items[index];

  // Positions are checked with the engine when first asked for, which can
  // take a while; the next parts are asked for while he works on this one.
  const prefetched = useRef({});
  const fetchItems = (p, exclude) => call(`/items?phase=${p}&n=${COUNT[p]}&exclude=${exclude.join(",")}`);

  const startPhase = useCallback(async (p) => {
    setLoading(true);
    setError(null);
    try {
      const ready = prefetched.current[p];
      delete prefetched.current[p];
      let out = ready ? await ready.catch(() => null) : null;
      if (!out || !out.items.length || out.items.some((i) => used.includes(i.id))) {
        out = await fetchItems(p, used);
      }
      if (p === "show" && out.items.length) {
        const after = [...used, ...out.items.map((i) => i.id)];
        prefetched.current.guided = fetchItems("guided", after);
        prefetched.current.guided.then((g) => {
          prefetched.current.practice = fetchItems("practice", [...after, ...g.items.map((i) => i.id)]);
        }).catch(() => {});
      }
      if (!out.items.length) {
        setEmpty(true);
        setPhase("end");
        return;
      }
      setUsed((u) => [...u, ...out.items.map((i) => i.id)]);
      setItems(out.items);
      setIndex(0);
      setPhase(p);
    } catch {
      setError("The positions could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [used]);

  useEffect(() => {
    if (!item) return;
    setHint(null);
    setShow(null);
    setResult(null);
    setLastMove(null);
    if (phase === "worked") {
      // The worked example names the threat before he moves.
      call("/hint", { token: item.token, level: 2 }).then(setHint).catch(() => {});
    }
  }, [item, phase]);

  const onSquare = useCallback(async (square) => {
    if (phase !== "show" || !item || busy || (show && show.correct)) return;
    setBusy(true);
    try {
      setShow(await call("/show", { token: item.token, square }));
    } catch {
      setError("Your answer could not be checked.");
    } finally {
      setBusy(false);
    }
  }, [phase, item, busy, show]);

  const onMove = useCallback(async (m) => {
    if (!item || busy || phase === "show" || result) return;
    const uci = `${m.from}${m.to}${m.promotion || ""}`;
    setBusy(true);
    setLastMove([m.from, m.to]);
    try {
      const out = await call("/answer", { token: item.token, move: uci, hint_shown: !!hint });
      setResult(out);
      setDecision({ state: out.state, evidence: out.evidence, next: out.next, picker: out.picker });
    } catch {
      setError("Your answer could not be checked. Please try again.");
      boardRef.current?.setPosition(item.fen);
    } finally {
      setBusy(false);
    }
  }, [item, busy, phase, result, hint]);

  const askHint = async () => {
    try {
      setHint(await call("/hint", { token: item.token, level: hint ? 2 : 1 }));
    } catch {
      setError("The hint could not be loaded.");
    }
  };

  const nextItem = () => {
    if (index + 1 < items.length) { setIndex(index + 1); return; }
    if (phase === "show") { startPhase("guided"); return; }
    if (phase === "guided") { startPhase("practice"); return; }
    setPhase("end");
  };

  if (error && !intro) {
    return <Layout user={user}><p className="p-6" data-testid="dm-error">{error}</p></Layout>;
  }
  if (!intro) {
    return <Layout user={user}><p className="p-6">Loading…</p></Layout>;
  }

  const named = phase && !UNNAMED.has(phase);
  let arrows = [];
  if (hint?.arrow) arrows.push([hint.arrow[0], hint.arrow[1], "red"]);
  if (show?.correct) {
    arrows = [[show.game_uci.slice(0, 2), show.game_uci.slice(2, 4), "yellow"],
      [show.reply_uci.slice(0, 2), show.reply_uci.slice(2, 4), "red"],
      [show.best_uci.slice(0, 2), show.best_uci.slice(2, 4), "green"]];
  }
  if (result) {
    arrows = [[result.answer_uci.slice(0, 2), result.answer_uci.slice(2, 4), "green"]];
  }

  const nextPhase = decision?.next?.phase;

  return (
    <Layout user={user}>
      <div className="mx-auto max-w-5xl p-3 pb-32 sm:p-6 md:pb-6" data-testid="dm-page">
        {(phase === null || named || phase === "end") && (
          <header className="mb-3">
            <h1 className="text-2xl font-semibold">{intro.title}</h1>
            <p className="mt-1 text-base" data-testid="dm-idea">{intro.idea}</p>
          </header>
        )}
        {phase && UNNAMED.has(phase) && (
          <header className="mb-3"><h1 className="text-2xl font-semibold" data-testid="dm-practice-heading">{HEADINGS[phase]}</h1></header>
        )}

        {phase === null && (
          <div className="space-y-3 rounded-lg border p-4" data-testid="dm-intro">
            {intro.why_you && <p data-testid="dm-why-you">{intro.why_you}</p>}
            <ol className="list-decimal space-y-1 pl-5">
              {intro.routine.map((r) => <li key={r}>{r}</li>)}
            </ol>
            {intro.state !== "no_evidence" && (
              <p className="text-sm text-muted-foreground" data-testid="dm-intro-state">{STATE_WORDS[intro.state]} Next: {intro.next.title}</p>
            )}
            <Button disabled={loading} data-testid="dm-start"
              onClick={() => startPhase(intro.state === "no_evidence" ? "show" : (nextPhase || "show"))}>
              {loading ? "Your coach is reading your games…" : "Start"}
            </Button>
          </div>
        )}

        {phase === "end" && empty && (
          <div className="space-y-3 rounded-lg border p-4" data-testid="dm-empty">
            <p>There are no more positions from your games for this yet. Practise the same idea with puzzles.</p>
            {intro?.drill_url && (
              <Button asChild data-testid="dm-empty-drill"><Link to={intro.drill_url}>Practise with puzzles</Link></Button>
            )}
          </div>
        )}

        {phase === "end" && decision && !empty && (
          <div className="space-y-3 rounded-lg border p-4" data-testid="dm-end">
            <p className="text-lg" data-testid="dm-end-state">{STATE_WORDS[decision.state]}</p>
            <p className="text-sm text-muted-foreground" data-testid="dm-end-evidence">
              On your own: {decision.evidence.right_alone}. With help: {decision.evidence.right_with_help}. Wrong first time: {decision.evidence.wrong_positions}.
            </p>
            <p className="font-medium" data-testid="dm-end-next">Next: {decision.next.title}</p>
            {decision.picker && (
              <p className="text-sm" data-testid="dm-end-picker">
                Your day card: {decision.picker.title}. {decision.picker.reason_text}
              </p>
            )}
            {nextPhase && (
              <Button disabled={loading} onClick={() => startPhase(nextPhase)} data-testid="dm-end-go">
                {loading ? "Your coach is reading your games…" : "Go on"}
              </Button>
            )}
            {error && <p className="text-sm text-red-600">{error}</p>}
          </div>
        )}

        {item && phase && phase !== "end" && (
          <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_320px]">
            <div className="w-full max-w-[560px] justify-self-center" data-testid="dm-board">
              <LichessBoard
                ref={boardRef}
                fen={item.fen}
                orientation={item.side}
                onMove={onMove}
                onSquareClick={onSquare}
                selectionOnly={phase === "show"}
                viewOnly={busy || !!result || (phase === "show" && show?.correct)}
                arrows={arrows}
                lastMove={lastMove}
                result={result ? (result.correct ? "correct" : "wrong") : null}
              />
            </div>
            <aside className="space-y-3" data-testid="dm-panel">
              {named && <p className="text-sm font-medium">{HEADINGS[phase]}</p>}
              <p className="text-sm text-muted-foreground">Position {index + 1} of {items.length}</p>
              {phase === "show" && (
                <div className="space-y-2" data-testid="dm-show">
                  <p>{item.show.prompt}</p>
                  {show && <p data-testid="dm-show-result">{show.text}</p>}
                  {show?.correct && (
                    <>
                      <p data-testid="dm-show-game">{show.game}</p>
                      <p data-testid="dm-show-best">{show.best}</p>
                      <Button onClick={nextItem} data-testid="dm-next">Your turn</Button>
                    </>
                  )}
                </div>
              )}
              {phase !== "show" && (
                <div className="space-y-2">
                  <p data-testid="dm-prompt">{phase === "guided" || phase === "worked" ? "Find the move that deals with the threat." : "Your move."}</p>
                  {hint && <p className="rounded bg-muted p-2 text-sm" data-testid="dm-hint">{hint.text}</p>}
                  {!result && phase !== "worked" && (!hint || hint.level < 2) && (
                    <Button variant="outline" onClick={askHint} data-testid="dm-hint-button">
                      {hint ? "Another hint" : "Hint"}
                    </Button>
                  )}
                  {result && (
                    <div className="space-y-2" data-testid="dm-result">
                      <p>{result.text}</p>
                      {result.game_was && <p className="text-sm text-muted-foreground">{result.game_was}</p>}
                      <Button onClick={nextItem} data-testid="dm-next">
                        {index + 1 < items.length ? "Next position" : (phase === "guided" ? "Practice" : "Finish")}
                      </Button>
                    </div>
                  )}
                </div>
              )}
              {loading && <p className="text-sm" data-testid="dm-loading">Your coach is reading your games…</p>}
              {error && <p className="text-sm text-red-600">{error}</p>}
            </aside>
          </div>
        )}
      </div>
    </Layout>
  );
}
