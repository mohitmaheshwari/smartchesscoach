import { useCallback, useEffect, useRef, useState } from "react";
import { callApi } from "@/lib/firstLesson";

/** One position at a time: fetch it, answer it, hear why.
 *  `onEmpty` fires when there is nothing to show, for any reason: a lesson
 *  never stops on a position that could not be loaded. */
export default function useMoment(active, onEmpty) {
  const [item, setItem] = useState(null);
  const [myMove, setMyMove] = useState(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [round, setRound] = useState(0);
  const [sending, setSending] = useState(false);
  const shownAt = useRef(0);
  const empty = useRef(onEmpty);
  empty.current = onEmpty;

  // The old position stays up until the next one is here. Resolves true
  // once it is.
  const load = useCallback(async () => {
    setSending(true);
    try {
      const data = await callApi("/diagnostic/probe/next?context=first_lesson");
      if (data.item) {
        shownAt.current = Date.now();
        setMyMove(null); setResult(null); setError("");
        setItem(data.item);
        return true;
      }
    } catch { /* same as having nothing to show */ } finally {
      setSending(false);
    }
    empty.current();
    return false;
  }, []);

  useEffect(() => { if (active) load(); }, [active, load]);

  const answer = async (payload, move = null) => {
    if (!item || result || sending) return;
    setSending(true);
    setError("");
    setMyMove(move);
    try {
      setResult(await callApi("/diagnostic/probe/answer", {
        item_id: item.item_id,
        elapsed_s: (Date.now() - shownAt.current) / 1000,
        context: "first_lesson",
        ...payload,
      }));
    } catch {
      setMyMove(null);
      setRound((r) => r + 1);      // put the piece back
      setError("I didn’t catch that. Please try again.");
    } finally {
      setSending(false);
    }
  };

  return { item, myMove, result, error, round, sending, load, answer };
}
