/**
 * One First Steps lesson, item by item (docs/first_steps_scope.md).
 *
 * Shared by the academy child's class link (pages/FirstStepsClass.jsx) and a
 * signed-in student's first lesson at /welcome (components/firstLesson/
 * StepsScene.jsx). Every tap goes to the server, which judges it by the rules
 * of chess (services/first_steps.py); nothing here decides an answer.
 *
 * `api(path, body)` posts to "answer", "next" or "retry" for this session.
 */
import { useEffect, useRef, useState } from "react";
import { woodClick } from "@/components/room/roomSound";

// square -> "w" or "b", for every piece on the board.
function pieceColours(fen) {
  const out = {};
  String(fen || "").split(" ")[0].split("/").forEach((row, i) => {
    let file = 0;
    for (const ch of row) {
      if (/\d/.test(ch)) { file += Number(ch); continue; }
      out[`${"abcdefgh"[file]}${8 - i}`] = ch === ch.toUpperCase() ? "w" : "b";
      file += 1;
    }
  });
  return out;
}

// Whose pieces he moves: the side to move in a move item (a position from a
// real game is often Black's: habit_positions), the child's side in a game.
function ownColour(cur) {
  if (cur.kind === "game") return cur.child === "b" ? "b" : "w";
  return String(cur.fen || "").split(" ")[1] === "b" ? "b" : "w";
}

export default function useStepsLesson({ api, view, setView, onDone, speak = () => {} }) {
  const cur = view?.current;
  const [say, setSay] = useState(null);
  const [pick, setPick] = useState(null);
  const [reveal, setReveal] = useState(null);
  const [miss, setMiss] = useState(null);
  const [lastMove, setLastMove] = useState(null);
  const [after, setAfter] = useState(null);
  // Where to look after a first miss (server-computed, never the answer), and
  // the lines that show why a wrong answer was wrong, drawn for a moment.
  const [hint, setHint] = useState(null);
  const [flash, setFlash] = useState([]);
  const box = useRef(null);
  const busy = useRef(false);
  const pending = useRef(null);
  const sendRef = useRef(null);
  const flashTimer = useRef(null);
  const speakRef = useRef(speak);
  speakRef.current = speak;

  useEffect(() => {
    setSay(null); setPick(null); setReveal(null); setMiss(null); setLastMove(null); setAfter(null);
    setHint(null); setFlash([]);
    if (cur && cur.kind !== "show") speakRef.current(`${cur.say} ${cur.sub || ""}`);
  }, [cur?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { if (flashTimer.current) clearTimeout(flashTimer.current); }, []);

  const nudge = () => {
    const el = box.current;
    if (!el) return;
    el.classList.remove("nudge");
    void el.offsetWidth;
    el.classList.add("nudge");
  };

  const send = async (answer, tapped) => {
    // A tap made while the last one is being checked is kept (only the latest).
    if (busy.current) { pending.current = [answer, tapped]; return; }
    busy.current = true;
    try {
      const out = await api("answer", { session_id: view.session_id, item_id: cur.id, answer });
      const r = out.result;
      if (r.outcome !== "ignored") {
        let text = r.say;
        if (r.reveal?.choice) text = `${text} The answer is ${r.reveal.choice}.`;
        if (r.reveal?.sans?.length) text = `${text} ${r.reveal.sans.length === 1 ? "The move is" : "Moves that work:"} ${r.reveal.sans.join(", ")}.`;
        const good = r.outcome === "right" || r.outcome === "progress" || r.outcome === "skipped";
        if (r.hint_marks?.length) {
          setHint(r.hint_marks);
          text = `${text || ""} Look at the squares I lit up.`.trim();
        }
        if (text) { setSay([good ? "good" : r.outcome === "wrong" ? "bad" : "", text]); speakRef.current(text); }
        else if (r.outcome === "progress") setSay(null);
        if (r.reveal) setReveal(r.reveal);
        if (r.fen_after) setAfter(r.fen_after);
        if (r.played) {
          const m = r.played[r.played.length - 1];
          setLastMove([m.slice(0, 2), m.slice(2, 4)]);
        } else if (r.move && r.outcome === "right") {
          setLastMove([r.move.slice(0, 2), r.move.slice(2, 4)]);
        }
        if (r.outcome === "wrong") {
          nudge();
          setMiss(tapped || null);
          setTimeout(() => setMiss(null), 650);
          if (r.arrows?.length) {
            // The coach draws why: the protector that takes back, the attacker left in place.
            setFlash(r.arrows);
            if (flashTimer.current) clearTimeout(flashTimer.current);
            flashTimer.current = setTimeout(() => setFlash([]), 2800);
          }
        } else if (r.outcome === "right" || r.outcome === "progress") {
          woodClick(r.outcome === "right");
        }
      }
      setView(out.session);
    } catch (e) {
      setSay(["bad", e.message]);
      pending.current = null;
    } finally {
      busy.current = false;
    }
    if (pending.current) {
      const queued = pending.current;
      pending.current = null;
      setTimeout(() => sendRef.current(...queued), 0);  // after the new view is drawn
    }
  };
  sendRef.current = send;

  const moves = cur && (cur.kind === "move_goal" || cur.kind === "game");
  const colours = cur ? pieceColours(cur.fen) : {};
  const own = cur ? ownColour(cur) : "w";

  const onSquare = (sq) => {
    if (!cur || cur.finished) return;
    if (!moves) { send({ square: sq }, sq); return; }
    if (colours[sq] === own) { woodClick(); setPick(sq); return; }
    if (pick) { const from = pick; setPick(null); send({ move: from + sq }, sq); return; }
    setSay(["", "Tap one of your pieces first."]);
  };

  const next = async () => {
    try {
      const out = await api("next", { session_id: view.session_id });
      if (out.finished_at) onDone(out); else setView(out);
    } catch (e) { setSay(["bad", e.message]); }
  };
  const retry = async () => {
    try { setView(await api("retry", { session_id: view.session_id })); setSay(null); setLastMove(null); }
    catch (e) { setSay(["bad", e.message]); }
  };
  const watched = async () => {
    try {
      await api("answer", { session_id: view.session_id, item_id: cur.id, answer: { watched: true } });
      await next();
    } catch (e) { setSay(["bad", e.message]); }
  };

  const marks = cur ? [
    ...(cur.marks || []).map((square) => ({ square, kind: "target" })),
    ...(hint || []).filter((s) => !(cur.found || []).includes(s)).map((square) => ({ square, kind: "target" })),
    ...(cur.found || []).map((square) => ({ square, kind: "found" })),
    ...(reveal?.squares || []).filter((s) => !(cur.found || []).includes(s)).map((square) => ({ square, kind: "answer" })),
    ...(pick ? [{ square: pick, kind: "picked" }] : []),
    ...(miss ? [{ square: miss }] : []),
  ] : [];
  // Every "find them all" task carries `total` from the server: squares for the
  // piece lessons, pieces for the thinking habits (captures, threats, loose pieces).
  const tally = !cur ? ""
    : cur.kind === "tap_reach" ? `${(cur.found || []).length} of ${cur.total} squares found`
      : cur.kind === "stars" ? `${cur.moves} moves · ${(cur.stars_left || []).length} left`
        : typeof cur.total === "number" ? `${(cur.found || []).length} of ${cur.total} found` : "";

  return {
    cur, say, box, after, lastMove, marks, tally, onSquare, send, next, retry, watched,
    arrows: cur ? [...(cur.arrows || []), ...flash] : [],
  };
}
