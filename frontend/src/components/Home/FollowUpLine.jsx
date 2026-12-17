/**
 * FollowUpLine — Home 1's "did it hold?" (9G journey, 17 Dec).
 *
 * The talk on /home ends "I'll tell you how it looks tomorrow". This is that
 * answer: the watch's verdict on the new games for the topic the coach gave
 * advice on (GET /home/follow-up, the read Home 2 uses). It sits inside the
 * talk, in the coach's voice, with a link to the move. Renders nothing until
 * the server answers, and nothing when there is no follow-up yet.
 */
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";

import { API } from "@/App";

function timeZone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "";
  } catch {
    return "";
  }
}

export default function FollowUpLine() {
  const [line, setLine] = useState(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const res = await fetch(`${API}/home/follow-up?tz=${encodeURIComponent(timeZone())}`, {
          credentials: "include",
        });
        if (!res.ok) return;
        const body = await res.json();
        if (alive) setLine(body?.follow_up || null);
      } catch {
        /* The talk reads fine without it. */
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  if (!line?.text) return null;

  return (
    <div data-testid="home-follow-up" data-state={line.state} className="mb-5">
      <p className="text-body leading-relaxed text-foreground">
        <span className="font-medium">{line.question}</span> {line.text}
      </p>
      {line.href && line.link && (
        <Link
          to={line.href}
          data-testid="home-follow-up-link"
          className="mt-2 inline-flex items-center gap-1 text-note font-medium text-primary hover:underline"
        >
          {line.link}
          <ArrowRight className="h-3.5 w-3.5" strokeWidth={2} />
        </Link>
      )}
    </div>
  );
}
