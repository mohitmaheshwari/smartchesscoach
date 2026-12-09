/**
 * Any address we do not know.
 *
 * Until 2026-12-09 a mistyped or out-of-date link drew an empty page: no
 * words, no way out. This one has a single job, which is to get the visitor
 * somewhere useful: a signed-in student goes to their own home, everybody
 * else to the front page.
 *
 * It uses the theme's colours rather than the dark ones the public pages
 * hardcode, because a signed-in student on the light theme lands here too.
 */

import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { API } from "@/App";

export default function NotFound() {
  const navigate = useNavigate();
  const [signedIn, setSignedIn] = useState(false);

  useEffect(() => {
    let alive = true;
    const title = document.title;
    document.title = "Page not found | ChessGuru";
    fetch(`${API}/auth/me`, { credentials: "include" })
      .then((r) => { if (alive && r.ok) setSignedIn(true); })
      .catch(() => {});
    return () => {
      alive = false;
      document.title = title;
    };
  }, []);

  return (
    <main
      className="flex min-h-screen flex-col items-center justify-center bg-background px-6 py-16 text-center text-foreground"
      data-testid="not-found"
    >
      <img src="/chessguru-logo.svg" alt="ChessGuru" className="h-14 w-14" />
      <h1 className="mt-8 font-heading text-3xl font-semibold sm:text-4xl">
        This page isn&rsquo;t here
      </h1>
      <p className="mt-4 max-w-sm leading-7 text-muted-foreground">
        The link may be old, or there may be a small typing mistake in it.
        {signedIn ? " Your games and your coaching are safe." : null}
      </p>
      <button
        type="button"
        onClick={() => navigate(signedIn ? "/home" : "/")}
        data-testid="not-found-home"
        className="mt-8 inline-flex min-h-[48px] w-full max-w-xs items-center justify-center rounded-full bg-primary px-6 text-sm font-bold text-primary-foreground transition-transform hover:-translate-y-0.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-background"
      >
        {signedIn ? "Go to my home page" : "Go to the home page"}
      </button>
      {!signedIn && (
        <button
          type="button"
          onClick={() => navigate("/login")}
          className="mt-3 inline-flex min-h-[44px] items-center px-4 text-sm font-semibold text-muted-foreground underline underline-offset-4 hover:text-foreground"
        >
          Sign in
        </button>
      )}
    </main>
  );
}
