/**
 * What only the page can tell coach memory about a talk from the student's
 * own games (POST /api/coach/topic-event, services/coaching_relationship.py
 * CLIENT_EVENTS):
 *   seen     the board and the question were on screen (half of it, once)
 *   skipped  the talk was seen, then left unanswered for one of the day's steps
 *
 * Only a talk about one of the student's moves ("mine:<game_id>:<ply>") is
 * remembered, and nothing is sent while an admin views the account as the
 * student. The server keeps one event of each kind per move, so a reload
 * cannot send it twice.
 */
import { useCallback, useEffect, useRef } from "react";

import { API } from "@/App";

function remembered(conversation, viewAs) {
  const id = conversation?.id || "";
  return !viewAs && Boolean(conversation?.topic_key) && id.startsWith("mine:");
}

function send(conversation, type, surface) {
  return fetch(`${API}/coach/topic-event`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      topic_key: conversation.topic_key, type, surface,
      ref: { kind: "game_move", id: conversation.id.slice("mine:".length) },
    }),
  }).catch(() => undefined);
}

/** Returns [ref for the talk's box, onFirstTouch for HomeConversation, skip()].
 *  Call skip() when the student opens one of the day's steps instead. */
export function useTalkMemory(conversation, viewAs, surface) {
  const ref = useRef(null);
  const seen = useRef("");
  const answered = useRef("");
  const skipped = useRef("");

  useEffect(() => {
    const node = ref.current;
    const id = conversation?.id || "";
    if (!node || !remembered(conversation, viewAs) || seen.current === id) return undefined;
    if (typeof IntersectionObserver === "undefined") return undefined;
    const watch = new IntersectionObserver((entries) => {
      if (!entries.some((e) => e.isIntersecting) || seen.current === id) return;
      seen.current = id;
      watch.disconnect();
      send(conversation, "seen", surface);
    }, { threshold: 0.5 });
    watch.observe(node);
    return () => watch.disconnect();
  }, [conversation, viewAs, surface]);

  const onFirstTouch = useCallback(() => {
    answered.current = conversation?.id || "";
  }, [conversation]);

  const skip = useCallback(() => {
    const id = conversation?.id || "";
    // A talk the student never had on screen was not skipped: on a phone the
    // day's steps come first and the talk sits below them.
    // A talk answered before this visit comes back with the answer in its turns.
    const answeredBefore = (conversation?.turns || []).some((t) => t.kind === "student");
    if (!remembered(conversation, viewAs) || seen.current !== id || answeredBefore
        || answered.current === id || skipped.current === id) return;
    skipped.current = id;
    send(conversation, "skipped", surface);
  }, [conversation, viewAs, surface]);

  return [ref, onFirstTouch, skip];
}
