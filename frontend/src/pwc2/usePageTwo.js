import { useEffect, useState } from "react";
import { API } from "@/App";

let asked = null;

/** Does the server open this second page for the account signed in?
 *  null while it is being asked. Asked once per account, not once per page.
 *  Only a real answer is kept: during a live Lichess game the server refuses
 *  this question too, and that refusal must not close the page afterwards. */
export default function usePageTwo(name, userId) {
  const [open, setOpen] = useState(null);
  useEffect(() => {
    if (!userId) return undefined;
    let gone = false;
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
    asked.answer.then((answer) => {
      if (!gone) setOpen(Boolean(answer?.on && answer.pages?.includes(name)));
    });
    return () => { gone = true; };
  }, [name, userId]);
  return open;
}
