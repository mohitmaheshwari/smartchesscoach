import { useEffect, useState } from "react";
import { API } from "@/App";

let asked = null;

/** The server's answer to "what does this account see?". Asked once per
 *  account, not once per page. Only a real answer is kept: during a live
 *  Lichess game the server refuses this question too, and that refusal must
 *  not close the page afterwards. */
function askPageTwo(userId) {
  if (asked?.userId !== userId) {
    const mine = { userId };
    mine.answer = fetch(`${API}/page-two`, { credentials: "include" })
      .then((response) => (response.ok ? response.json() : null))
      .catch(() => null)
      .then((answer) => {
        if (!answer && asked === mine) asked = null;
        return answer;
      });
    asked = mine;
  }
  return asked.answer;
}

/** Does the server open this second page for the account signed in?
 *  null while it is being asked. `pages` is the whole answer: with Play with
 *  Coach 2's own switch on, "play_2" is in it for everyone while `on` stays
 *  the page-2 list. */
export default function usePageTwo(name, userId) {
  const [open, setOpen] = useState(null);
  useEffect(() => {
    if (!userId) return undefined;
    let gone = false;
    askPageTwo(userId).then((answer) => {
      if (!gone) setOpen(Boolean(answer?.pages?.includes(name)));
    });
    return () => { gone = true; };
  }, [name, userId]);
  return open;
}

/** Whether /play-with-coach opens Play with Coach 2 for everyone
 *  (PLAY_WITH_COACH_2_FOR_ALL on the server). null while it is being asked. */
export function usePlayTwoForAll(userId) {
  const [on, setOn] = useState(null);
  useEffect(() => {
    if (!userId) return undefined;
    let gone = false;
    askPageTwo(userId).then((answer) => {
      if (!gone) setOn(Boolean(answer?.play_two_for_all));
    });
    return () => { gone = true; };
  }, [userId]);
  return on;
}
