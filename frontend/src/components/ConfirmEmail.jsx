/**
 * "Confirm your email", in Settings. Also where the link in that email lands.
 *
 * Nobody is kept out for not confirming. It only matters for being given
 * access to other people, such as an academy's children.
 */
import { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { API } from "@/App";

async function post(path, body) {
  const res = await fetch(`${API}/auth/${path}`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : "Something went wrong. Please try again.");
  }
  return data;
}

export default function ConfirmEmail({ user }) {
  const [code] = useState(() => new URLSearchParams(window.location.search).get("confirm_email") || "");
  const [state, setState] = useState(code ? "confirming" : "ask");   // ask | sending | sent | confirming | done
  const [error, setError] = useState("");
  const opened = useRef(false);
  const card = useRef(null);

  useEffect(() => {
    if (!code || opened.current) return;
    opened.current = true;             // once, even if React runs this twice
    // Straight on the address bar: telling the router would reload the page.
    window.history.replaceState(window.history.state, "", window.location.pathname);
    card.current?.scrollIntoView?.({ block: "center" });
    post("confirm-email", { code })
      .then(() => setState("done"))
      .catch((err) => { setError(err.message); setState("ask"); });
  }, [code]);

  const send = async () => {
    const before = state;
    setError("");
    setState("sending");
    try {
      const out = await post("send-confirm-email");
      setState(out.confirmed ? "done" : "sent");
    } catch (err) {
      setError(err.message);
      setState(before);
    }
  };

  // Only someone who has an email and has not confirmed it, or who just
  // followed the link.
  if (!code && state === "ask" && user?.email_confirmed !== false) return null;
  if (state === "done") {
    return (
      <p ref={card} role="status" data-testid="email-confirmed" className="text-[13.5px] text-foreground">
        Your email is confirmed.
      </p>
    );
  }
  const busy = state === "sending" || state === "confirming";
  return (
    <div ref={card} data-testid="confirm-email" className="grid gap-3 border-t border-border/60 pt-6">
      <div>
        <div className="text-[13.5px] text-foreground">Confirm your email</div>
        <p role="status" className="mt-0.5 text-[12px] leading-snug text-muted-foreground">
          {state === "confirming" && "Confirming…"}
          {state === "sent" && "We sent you a link. Open it where you are signed in. Can’t find it? Look in your spam folder."}
          {(state === "ask" || state === "sending") && "We’ll send you a link. An academy can add you as a coach once you’ve opened it."}
        </p>
        {error && <p role="alert" className="mt-1 text-[12px] text-red-500">{error}</p>}
      </div>
      {state !== "confirming" && (
        <button type="button" onClick={send} disabled={busy} data-testid="send-confirm-email"
          className="inline-flex min-h-[44px] w-fit items-center gap-2 rounded-md border border-border px-4 text-[13px] text-foreground hover:bg-muted disabled:opacity-50">
          {busy && <Loader2 className="h-3 w-3 animate-spin" />}
          {state === "sent" ? "Send again" : "Send link"}
        </button>
      )}
    </div>
  );
}
