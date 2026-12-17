import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { API } from "@/App";
import Layout from "@/components/Layout";
import LichessBoard from "@/components/LichessBoard";
import { Button } from "@/components/ui/button";

// Step 9D: is it the clock, or the rook ending? Three positions with no clock.
// Every chess fact here comes from the server (the tablebase or the engine);
// the page names no idea and gives no hint, so each answer is his alone.

const call = async (path, body) => {
  const res = await fetch(`${API}/lessons/rook-endings-check${path}`, {
    method: body ? "POST" : "GET",
    credentials: "include",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) throw new Error(`${path} ${res.status}`);
  return res.json();
};

export default function RookEndingsCheck({ user }) {
  const [page, setPage] = useState(null);
  const [error, setError] = useState(null);
  const [started, setStarted] = useState(false);
  const [index, setIndex] = useState(0);
  const [result, setResult] = useState(null);
  const [verdict, setVerdict] = useState(null);
  const [lastMove, setLastMove] = useState(null);
  const [busy, setBusy] = useState(false);
  const boardRef = useRef(null);

  useEffect(() => {
    call("")
      .then((d) => { setPage(d); setVerdict(d); })
      .catch(() => setError("This check could not be loaded."));
  }, []);

  const items = page?.items || [];
  const item = items[index];
  const answeredBefore = page ? page.total - items.length : 0;
  const finished = verdict && verdict.verdict && verdict.verdict.status !== "open";

  const onMove = useCallback(async (m) => {
    if (!item || busy || result) return;
    setBusy(true);
    setLastMove([m.from, m.to]);
    try {
      const out = await call("/answer", { token: item.token, move: `${m.from}${m.to}${m.promotion || ""}` });
      setResult(out);
      setVerdict(out);
    } catch {
      setError("Your answer could not be checked. Please try again.");
      boardRef.current?.setPosition(item.fen);
    } finally {
      setBusy(false);
    }
  }, [item, busy, result]);

  const next = () => {
    setResult(null);
    setLastMove(null);
    setIndex((i) => i + 1);
  };

  if (error && !page) {
    return <Layout user={user}><p className="p-6" data-testid="rec-error">{error}</p></Layout>;
  }
  if (!page) {
    return <Layout user={user}><p className="p-6">Your coach is reading your games…</p></Layout>;
  }

  // One view at a time. A verdict (2 of 3) ends the questions: once he has
  // read his last answer, the page shows what the coach found.
  const view = finished && !result ? "end" : !started ? "intro" : item ? "board" : "end";
  const arrows = result ? (result.keeps_uci || []).slice(0, 4).map((u) => [u.slice(0, 2), u.slice(2, 4), "green"]) : [];

  return (
    <Layout user={user}>
      <div className="mx-auto max-w-5xl p-3 pb-32 sm:p-6 md:pb-6" data-testid="rec-page">
        <header className="mb-3">
          <h1 className="text-2xl font-semibold">{page.title}</h1>
        </header>

        {view === "intro" && (
          <div className="space-y-3 rounded-lg border p-4" data-testid="rec-intro">
            <p data-testid="rec-suspicion">{page.suspicion}</p>
            <p>{page.total} positions. In each one, find a move. There are no hints.</p>
            {answeredBefore > 0 && <p className="text-sm text-muted-foreground">You have answered {answeredBefore} already.</p>}
            <Button onClick={() => setStarted(true)} disabled={!items.length} data-testid="rec-start">Start</Button>
          </div>
        )}

        {view === "end" && verdict && (
          <div className="space-y-3 rounded-lg border p-4" data-testid="rec-end">
            <p className="text-lg" data-testid="rec-verdict">{verdict.verdict_text}</p>
            {verdict.lead && <p data-testid="rec-lead">{verdict.lead}</p>}
            {verdict.next_text && <p className="font-medium" data-testid="rec-next">{verdict.next_text}</p>}
            {verdict.next?.url && (
              <Button asChild data-testid="rec-next-open"><Link to={verdict.next.url}>Open the lesson</Link></Button>
            )}
          </div>
        )}

        {view === "board" && (
          <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_320px]">
            <div className="w-full max-w-[560px] justify-self-center" data-testid="rec-board">
              <LichessBoard
                ref={boardRef}
                fen={item.fen}
                orientation={item.side}
                onMove={onMove}
                viewOnly={busy || !!result}
                arrows={arrows}
                lastMove={lastMove}
                result={result ? (result.correct ? "correct" : "wrong") : null}
              />
            </div>
            <aside className="space-y-3" data-testid="rec-panel">
              <p className="text-sm text-muted-foreground">Position {answeredBefore + index + 1} of {page.total}</p>
              <p data-testid="rec-prompt">{item.prompt}</p>
              {result && (
                <div className="space-y-2" data-testid="rec-result">
                  <p>{result.text}</p>
                  {result.your_game && <p className="text-sm text-muted-foreground" data-testid="rec-your-game">{result.your_game}</p>}
                  <Button onClick={next} data-testid="rec-next-button">
                    {finished || index + 1 >= items.length ? "See what your coach found" : "Next position"}
                  </Button>
                </div>
              )}
              {error && <p className="text-sm text-red-600">{error}</p>}
            </aside>
          </div>
        )}
      </div>
    </Layout>
  );
}
