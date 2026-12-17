import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { API } from "@/App";
import Layout from "@/components/Layout";
import LichessBoard from "@/components/LichessBoard";
import { Button } from "@/components/ui/button";

// "Checks first": find every check, then choose the move. Every chess fact on
// this page comes from the server (python-chess, the board provers, the
// engine); the page only shows it.

const post = async (path, body) => {
  const res = await fetch(`${API}/lessons/checks-first${path}`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${path} ${res.status}`);
  return res.json();
};

const STEP = { FIND: "find", CHOOSE: "choose", RESULT: "result", END: "end" };

export default function ChecksFirstLesson({ user }) {
  const [lesson, setLesson] = useState(null);
  const [error, setError] = useState(null);
  const [drillUrl, setDrillUrl] = useState(null);
  const [index, setIndex] = useState(0);
  const [step, setStep] = useState(STEP.FIND);
  const [taps, setTaps] = useState([]);
  const [hint, setHint] = useState(null);
  const [tapResult, setTapResult] = useState(null);
  const [result, setResult] = useState(null);
  const [boardFen, setBoardFen] = useState(null);
  const [lastMove, setLastMove] = useState(null);
  const [rightCount, setRightCount] = useState(0);
  const [busy, setBusy] = useState(false);
  const boardRef = useRef(null);

  useEffect(() => {
    fetch(`${API}/lessons/checks-first`, { credentials: "include" })
      .then(async (r) => {
        if (r.ok) return r.json();
        // Not ready: the server names the same idea's puzzle drill, so the
        // student is never left at a dead end.
        const body = await r.json().catch(() => ({}));
        if (body?.detail?.drill_url) setDrillUrl(body.detail.drill_url);
        throw new Error(String(r.status));
      })
      .then(setLesson)
      .catch((e) => setError(e.message === "503"
        ? "This lesson is not ready yet. Practise the same idea with puzzles."
        : "This lesson could not be loaded."));
  }, []);

  const position = lesson?.positions?.[index];

  useEffect(() => {
    if (!position) return;
    setStep(STEP.FIND);
    setTaps([]);
    setHint(null);
    setTapResult(null);
    setResult(null);
    setBoardFen(position.fen);
    setLastMove(null);
  }, [position]);

  const onMove = useCallback(async (m) => {
    if (!position || busy) return;
    const uci = `${m.from}${m.to}${m.promotion || ""}`;
    if (step === STEP.FIND) {
      // A check is marked, not played: put the piece back.
      setTaps((prev) => (prev.some((t) => t.slice(0, 4) === uci.slice(0, 4)) ? prev : [...prev, uci]));
      boardRef.current?.setPosition(position.fen);
      return;
    }
    if (step !== STEP.CHOOSE) return;
    setBusy(true);
    setLastMove([m.from, m.to]);
    try {
      const out = await post("/answer", { position_id: position.id, taps, move: uci, hint_shown: !!hint });
      setResult(out);
      if (out.correct) setRightCount((n) => n + 1);
      setStep(STEP.RESULT);
    } catch {
      setError("Your answer could not be checked. Please try again.");
      boardRef.current?.setPosition(position.fen);
    } finally {
      setBusy(false);
    }
  }, [position, step, taps, hint, busy]);

  const askHint = async () => {
    try {
      const out = await post("/hint", { position_id: position.id });
      setHint(out.hint);
    } catch {
      setError("The hint could not be loaded.");
    }
  };

  const done = async () => {
    setBusy(true);
    try {
      const out = await post("/taps", { position_id: position.id, taps });
      setTapResult(out);
      setStep(STEP.CHOOSE);
    } catch {
      setError("Your checks could not be checked. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  const next = () => {
    if (index + 1 >= lesson.positions.length) setStep(STEP.END);
    else setIndex(index + 1);
  };

  const tapped = new Set(taps.map((t) => t.slice(0, 4)));
  let arrows = [];
  if (step === STEP.FIND) {
    arrows = taps.map((t) => [t.slice(0, 2), t.slice(2, 4), "blue"]);
  } else if (step === STEP.CHOOSE && tapResult) {
    arrows = tapResult.checks.map((c) => [c.from, c.to, tapped.has(c.uci.slice(0, 4)) ? "green" : "yellow"]);
  }

  if (error && !lesson) {
    return (
      <Layout user={user}>
        <div className="space-y-3 p-6">
          <p data-testid="checks-first-error">{error}</p>
          {drillUrl && (
            <Button asChild data-testid="checks-first-drill"><Link to={drillUrl}>Practise with puzzles</Link></Button>
          )}
        </div>
      </Layout>
    );
  }
  if (!lesson) {
    return <Layout user={user}><p className="p-6">Loading…</p></Layout>;
  }

  const words = lesson.words;
  const total = lesson.positions.length;

  return (
    <Layout user={user}>
      <div className="mx-auto max-w-5xl p-3 sm:p-6" data-testid="checks-first-page">
        <header className="mb-3">
          <h1 className="text-2xl font-semibold">{words.title}</h1>
          <p className="mt-1 text-base" data-testid="checks-first-idea">{words.idea}</p>
        </header>

        {step === STEP.END ? (
          <div className="rounded-lg border p-4" data-testid="checks-first-end">
            <p className="text-lg">You finished all {total} positions.</p>
            <p className="mt-1">Right on the first try: {rightCount} of {total}.</p>
          </div>
        ) : (
          <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_320px]">
            <div className="w-full max-w-[560px] justify-self-center" data-testid="checks-first-board">
              <LichessBoard
                ref={boardRef}
                fen={boardFen || position.fen}
                orientation={position.orientation}
                onMove={onMove}
                viewOnly={busy || step === STEP.RESULT}
                arrows={arrows}
                lastMove={lastMove}
                sound={step !== STEP.FIND}
                showDests={step === STEP.CHOOSE}
                result={result ? (result.correct ? "correct" : "wrong") : null}
              />
            </div>

            <aside className="space-y-3" data-testid="checks-first-panel">
              <p className="text-sm text-muted-foreground">Position {index + 1} of {total}</p>
              <ol className="list-decimal space-y-1 pl-5 text-sm">
                {words.routine.map((r) => <li key={r}>{r}</li>)}
              </ol>

              {step === STEP.FIND && (
                <div className="space-y-3">
                  <p data-testid="checks-first-find-prompt">{words.find_prompt}</p>
                  <p className="text-sm">Checks marked: {taps.length}</p>
                  {hint && <p className="rounded bg-muted p-2 text-sm" data-testid="checks-first-hint">{hint}</p>}
                  <div className="flex flex-wrap gap-2">
                    <Button onClick={done} disabled={busy} data-testid="checks-first-done">Done</Button>
                    <Button variant="outline" onClick={() => setTaps((p) => p.slice(0, -1))}
                      disabled={!taps.length} data-testid="checks-first-undo">Undo</Button>
                    {!hint && (
                      <Button variant="outline" onClick={askHint} data-testid="checks-first-hint-button">Hint</Button>
                    )}
                  </div>
                </div>
              )}

              {step === STEP.CHOOSE && tapResult && (
                <div className="space-y-2">
                  {tapResult.words.map((w) => <p key={w} data-testid="checks-first-tap-words">{w}</p>)}
                  {tapResult.checks.length > 0 && (
                    <ul className="text-sm" data-testid="checks-first-check-list">
                      {tapResult.checks.map((c) => (
                        <li key={c.uci}>{c.san} {tapped.has(c.uci.slice(0, 4)) ? "✓" : "(missed)"}</li>
                      ))}
                    </ul>
                  )}
                  <p className="font-medium" data-testid="checks-first-choose-prompt">{words.choose_prompt}</p>
                </div>
              )}

              {step === STEP.RESULT && result && (
                <div className="space-y-2" data-testid="checks-first-result">
                  {result.words.map((w) => <p key={w}>{w}</p>)}
                  <Button onClick={next} data-testid="checks-first-next">
                    {index + 1 >= total ? "Finish" : "Next position"}
                  </Button>
                </div>
              )}
              {error && lesson && <p className="text-sm text-red-600">{error}</p>}
            </aside>
          </div>
        )}
      </div>
    </Layout>
  );
}
