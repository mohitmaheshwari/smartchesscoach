/**
 * The coaching conversation on the review board
 * (docs/coaching_conversations_scope.md).
 *
 * Shaped deliberately like useLineBoard: the board lives in the page, the state
 * lives here, the page wires one `onMove` to it. Same pattern, because the page
 * already knows that pattern.
 *
 * Three things it does that the static reflection form cannot:
 *
 *  1. It asks the server what is worth discussing in THIS game (cheap: stored
 *     analysis only, no engine, no model) and then opens one moment at a time.
 *  2. It supports the answer the moment calls for -- a line played on the board,
 *     free text, contextual choices, or nothing at all when the coach is just
 *     explaining.
 *  3. **Demonstration mode plays no engine reply.** When the student is showing
 *     the line he intended, both sides of it are his. Answering for the opponent
 *     would overwrite the one thing we are trying to learn, which is what reply
 *     he was expecting. That is the opposite of useLineBoard, where Stockfish
 *     answers at once, and the two must not be confused -- so the panel says
 *     which one the student is in.
 *
 * If the flag is off this hook reports nothing to show. If the coach could not
 * read a move (engine, model or network), the turn is marked `failed`: the panel
 * says so and offers `retry`, which only the student presses. It never reads a
 * failure as a verdict on the move.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Chess } from "chess.js";

import { API } from "@/App";

async function send(path, body) {
  const res = await fetch(`${API}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error("The coach could not answer just now.");
  return res.json();
}

export default function useCoachingConversation(gameId) {
  const [enabled, setEnabled] = useState(false);
  const [moments, setMoments] = useState([]);
  const [turn, setTurn] = useState(null); // { moveNumber, act, facts, reflectionId }
  const [follow, setFollow] = useState(null); // the coach's answer to his answer
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [text, setText] = useState("");
  const [demo, setDemo] = useState(null); // { fen, moves, startFen }
  // Two things can ask the coach to look at a move: the review page's move
  // navigation and, where chapters exist, opening a chapter. They share this
  // hook, but `busy` is React state and is not set until the next render, so
  // two calls in one tick both read it as false. That bought two engine runs,
  // two model calls and two stored turns for one moment -- three rows for move
  // 18 were in the pilot database before this guard. A ref settles it in the
  // same tick, and `answering` does the same for the reply.
  const openInFlight = useRef(null);   // the move number currently being opened
  const answering = useRef(false);
  // Questions he has been asked in this game, by move number, with what he has
  // said and played so far. Walking to another question and back must not ask
  // again (an engine run and a model call) or throw his line away.
  const kept = useRef(new Map());

  useEffect(() => {
    if (!gameId) return;
    kept.current = new Map();
    let live = true;
    (async () => {
      try {
        const res = await fetch(
          `${API}/coach/conversation/${gameId}/moments`,
          { credentials: "include" }
        );
        if (!res.ok) return;
        const data = await res.json();
        if (!live) return;
        setEnabled(Boolean(data.enabled));
        setMoments(Array.isArray(data.moments) ? data.moments : []);
      } catch {
        /* ordinary review carries on */
      }
    })();
    return () => {
      live = false;
    };
  }, [gameId]);

  const momentFor = useCallback(
    (moveNumber) =>
      moments.find((m) => Number(m.move_number) === Number(moveNumber)) || null,
    [moments]
  );

  const keepThisOne = useCallback(() => {
    if (turn) kept.current.set(Number(turn.moveNumber), { turn, follow, text, demo });
  }, [turn, follow, text, demo]);

  const reset = useCallback(() => {
    keepThisOne();
    setTurn(null);
    setFollow(null);
    setError("");
    setText("");
    setDemo(null);
  }, [keepThisOne]);

  /** Ask the coach what it wants to do at this move. Costs an engine run. */
  const open = useCallback(
    async (moveNumber, { again = false } = {}) => {
      if (!enabled) return null;
      const n = Number(moveNumber);
      // Opening costs an engine run and a model call, so a student walking
      // back and forth over the same move must not pay for it twice -- and
      // reopening would throw away the answer he already gave here.
      if (!again && turn && Number(turn.moveNumber) === n) return null;
      // An answer on its way belongs to the question on screen; the next one waits.
      if (openInFlight.current !== null || answering.current) return null;
      // A move the coach could not read is kept like any other, so the page
      // asking on every render never retries it; only `retry` does.
      keepThisOne();
      const before = again ? null : kept.current.get(n);
      if (before) {
        setError("");
        setTurn(before.turn);
        setFollow(before.follow);
        setText(before.text);
        setDemo(before.demo);
        return before.turn.act;
      }
      openInFlight.current = n;
      setBusy(true);
      setError("");
      setTurn(null);
      setFollow(null);
      setText("");
      setDemo(null);
      try {
        const data = await send("/coach/conversation/open", {
          game_id: gameId,
          move_number: Number(moveNumber),
        });
        const act = data?.act || { kind: "silent" };
        if (act.kind === "silent") {
          setTurn({
            moveNumber: n,
            act,
            silent: true,
            // Anything but a plain "it looked and chose not to speak" is a failure.
            failed: data?.outcome !== "quiet",
            engineSaysFine: data?.engine_says_fine === true,
          });
          return act;
        }
        setTurn({
          moveNumber: n,
          act,
          facts: data.facts || null,
          reflectionId: data.reflection_id || null,
          selectionReason: data.selection_reason || "",
        });
        if (act.input_mode === "board" && data?.facts?.fen_before) {
          setDemo({ startFen: data.facts.fen_before, fen: data.facts.fen_before, moves: [] });
        }
        return act;
      } catch {
        setTurn({ moveNumber: n, act: { kind: "silent" }, silent: true, failed: true });
        return null;
      } finally {
        openInFlight.current = null;
        setBusy(false);
      }
    },
    [enabled, gameId, turn, keepThisOne]
  );

  /** The student pressed "Try again" on a move the coach could not read. */
  const retry = useCallback(() => {
    if (!turn?.failed) return null;
    return open(turn.moveNumber, { again: true });
  }, [turn, open]);

  /** A move in the demonstration. No engine answers; both sides are his. */
  const demoPlay = useCallback((from, to, promotion) => {
    setDemo((current) => {
      if (!current) return current;
      const board = new Chess(current.fen);
      let move = null;
      try {
        move = board.move({ from, to, promotion: promotion || "q" });
      } catch {
        move = null;
      }
      if (!move) return current;
      return { ...current, fen: board.fen(), moves: [...current.moves, move.san] };
    });
  }, []);

  const demoUndo = useCallback(() => {
    setDemo((current) => {
      if (!current || !current.moves.length) return current;
      const board = new Chess(current.startFen);
      const moves = current.moves.slice(0, -1);
      moves.forEach((san) => {
        try {
          board.move(san);
        } catch {
          /* already validated when it went on */
        }
      });
      return { ...current, fen: board.fen(), moves };
    });
  }, []);

  const demoClear = useCallback(() => {
    setDemo((current) =>
      current ? { ...current, fen: current.startFen, moves: [] } : current
    );
  }, []);

  /** Send his answer and get the coach's reply to it. */
  const answer = useCallback(
    async ({ skipped = false, disagreed = false, option = "" } = {}) => {
      if (!turn || answering.current) return null;
      answering.current = true;
      setBusy(true);
      setError("");
      try {
        if (!skipped && demo?.moves?.length) {
          // Server-side truth about the line before the coach reads it.
          const check = await send("/coach/conversation/demonstrate", {
            fen_before: demo.startFen,
            moves: demo.moves,
          });
          if (check && check.ok === false) {
            setError(
              `${check.rejected} is not legal there. Take it back and try again.`
            );
            answering.current = false;
            setBusy(false);
            return null;
          }
        }
        const data = await send("/coach/conversation/reply", {
          game_id: gameId,
          move_number: Number(turn.moveNumber),
          asked: turn.act,
          text: skipped ? "" : text.trim(),
          moves_played: skipped ? [] : demo?.moves || [],
          option_chosen: skipped ? "" : option,
          skipped: Boolean(skipped),
          student_disagreed: Boolean(disagreed),
          reflection_id: turn.reflectionId || null,
        });
        const act = data?.act || { kind: "silent" };
        setFollow({
          act,
          skipped: Boolean(skipped),
          disagreed: Boolean(disagreed),
          said: skipped ? "" : text.trim(),
          moves: skipped ? [] : demo?.moves || [],
          option,
        });
        setDemo(null);
        return act;
      } catch (err) {
        setError(err.message || "The coach could not answer just now.");
        return null;
      } finally {
        answering.current = false;
        setBusy(false);
      }
    },
    [turn, gameId, text, demo]
  );

  const demoActive = Boolean(demo) && !follow;

  return useMemo(
    () => ({
      enabled,
      moments,
      momentFor,
      hasMoment: (n) => Boolean(momentFor(n)),
      turn,
      follow,
      busy,
      error,
      text,
      setText,
      open,
      retry,
      answer,
      reset,
      demo,
      demoActive,
      demoPlay,
      demoUndo,
      demoClear,
    }),
    [enabled, moments, momentFor, turn, follow, busy, error, text, open, retry,
     answer, reset, demo, demoActive, demoPlay, demoUndo, demoClear]
  );
}
