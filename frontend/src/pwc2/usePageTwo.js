import { useEffect, useState } from "react";
import { API } from "@/App";

let asked = null;

/** Does the server open this second page for the account signed in?
 *  null while it is being asked. Asked once per account, not once per page. */
export default function usePageTwo(name, userId) {
  const [open, setOpen] = useState(null);
  useEffect(() => {
    if (!userId) return undefined;
    let gone = false;
    if (asked?.userId !== userId) {
      asked = {
        userId,
        answer: fetch(`${API}/page-two`, { credentials: "include" })
          .then((response) => (response.ok ? response.json() : null))
          .catch(() => null),
      };
    }
    asked.answer.then((answer) => {
      if (!gone) setOpen(Boolean(answer?.on && answer.pages?.includes(name)));
    });
    return () => { gone = true; };
  }, [name, userId]);
  return open;
}
