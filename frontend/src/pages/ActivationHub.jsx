/**
 * THE FIRST LESSON — /welcome (docs/meet_your_coach_scope.md).
 *
 * A new student meets their coach: hello → what would you change → where are
 * you with chess → up to three positions at that level (or, for someone new
 * to chess, how the pieces move) → your real games → reading them → one
 * moment from the first game → one thing to work on. Every step can be
 * skipped, and leaving and coming back lands on the same step.
 *
 * Rules that outlive this design:
 *  - Connecting an account is never a wall. 32% of sign-ups were lost when it
 *    was (docs/activation_hub_scope.md:9), so the first screen does not
 *    mention it and the step that does has an equal way past.
 *  - Never ask a student which part of chess to work on (Mohit, 2026-12-09).
 *  - /settings/profile marks onboarding finished unless it is told
 *    still_in_lesson, so without that it is called only on the way out.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { API } from "@/App";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";
import { MOTIVATIONS, MOTIVATION_QUESTION } from "@/lib/coachingMotivations";
import {
  LEVEL_QUESTION, MOMENTS_PER_LESSON, MOTIVATION_REPLIES, SELF_LEVELS, SIGNED_OUT, callApi, clearLesson,
  isNewSitting, lessonForAccount, lessonFromAccount, latestLesson, loadLesson, openingScene, saveLesson,
} from "@/lib/firstLesson";
import Stage from "@/components/firstLesson/Stage";
import OpeningBoard from "@/components/firstLesson/OpeningBoard";
import MomentsScene from "@/components/firstLesson/MomentsScene";
import ConnectScene from "@/components/firstLesson/ConnectScene";
import ReadingScene from "@/components/firstLesson/ReadingScene";
import DiscoveryScene from "@/components/firstLesson/DiscoveryScene";
import ObjectiveScene from "@/components/firstLesson/ObjectiveScene";
import StartScene from "@/components/firstLesson/StartScene";
import StepsScene from "@/components/firstLesson/StepsScene";

// What the coach says back to the level answer. Each one is what happens next.
const LEVEL_REPLIES = Object.freeze({
  learning_moves: "Then we’ll start at the beginning: how the pieces move, right here on the board.",
  know_rules: "Then I’ll start with easier positions.",
  plays_regularly: "Then I’ll pick positions at your level.",
  experienced: "Then I’ll pick positions at your level.",
});

export default function ActivationHub({ startAt = "welcome" }) {
  const navigate = useNavigate();
  const location = useLocation();
  const cameFrom = location.state?.from || "";
  const fromDayCard = startAt === "steps" && new URLSearchParams(location.search).has("class");
  const [me, setMe] = useState(null);
  const [lesson, setLesson] = useState(null); // null until we know where to open
  const leaving = useRef(false);
  const openedAt = useRef(null); // when the place we opened on was reached

  useEffect(() => {
    let gone = false;
    (async () => {
      const [status, user] = await Promise.all([
        // A failed check must never leave a new student on a blank page.
        callApi("/onboarding/status").catch(() => ({})),
        callApi("/auth/me").catch(() => ({})),
      ]);
      if (gone) return;
      const saved = latestLesson(loadLesson(user.user_id), lessonFromAccount(status.lesson));
      const scene = openingScene({
        startAt,
        saved,
        needsOnboarding: status.needs_onboarding,
        finishedAt: status.finished_at,
        hasAccount: Boolean(user.chess_com_username || user.lichess_username),
      });
      if (!scene) {
        clearLesson(user.user_id);
        navigate("/home", { replace: true });
        return;
      }
      setMe(user);
      openedAt.current = saved?.at || null;
      setLesson({ answered: 0, ...saved, scene });
      track(ANALYTICS_EVENTS.ONBOARDING_STARTED, { source: startAt, resumed: Boolean(saved) });
      const newSitting = isNewSitting(user.user_id);
      if (saved && newSitting) track(ANALYTICS_EVENTS.ONBOARDING_RETURN_VISIT, { state: scene });
    })();
    return () => { gone = true; };
  }, [navigate, startAt]);

  // Straight to the sign-in page, and back here after it. Left to the route
  // guard they land on the front page, which on a phone has no way to sign in.
  useEffect(() => {
    const onSignedOut = () => {
      window.sessionStorage.setItem("post_auth_redirect", "/welcome");
      navigate("/login?redirect_to=%2Fwelcome", { replace: true });
    };
    window.addEventListener(SIGNED_OUT, onSignedOut);
    return () => window.removeEventListener(SIGNED_OUT, onSignedOut);
  }, [navigate]);

  const update = useCallback((patch) => setLesson((was) => {
    const next = { ...was, ...patch, ...(patch.scene && { at: Date.now() }) };
    saveLesson(me?.user_id, next);
    return next;
  }), [me]);

  // Their name is linked and we do not know which game we were reading. That
  // happens when the connect was interrupted before it could save where they
  // were. Choose the first game and go straight on with the reading, because
  // the one thing we must not do is ask for a username they already gave.
  useEffect(() => {
    if (lesson?.scene !== "resume") return undefined;
    let gone = false;
    (async () => {
      let first = null;
      try {
        first = await callApi("/journey/first-aha", {});
      } catch {
        first = null;
      }
      if (gone) return;
      // No game to open: now the form is the honest thing to show, because
      // there is nothing of theirs to read.
      if (!first?.game_id) {
        update({ scene: "connect" });
        return;
      }
      // The same funnel step the ordinary connect records, so a student who
      // came back is not missing from the count.
      track(ANALYTICS_EVENTS.FUNNEL_FIRST_AHA, { was_loss: first.was_loss });
      update({
        scene: "reading", gameId: first.game_id, wasLoss: first.was_loss,
        readingSince: Date.now(),
      });
    })();
    return () => { gone = true; };
  }, [lesson?.scene, update]);

  // Kept on the account each time they move on, so that a closed page or
  // another device costs a student nothing they have already told us. Only
  // then: opening /onboarding for a look must not lose a game being read.
  const latest = useRef(lesson);
  latest.current = lesson;
  const movedAt = lesson?.at;
  useEffect(() => {
    if (movedAt && movedAt !== openedAt.current) {
      callApi("/settings/profile", lessonForAccount(latest.current)).catch(() => {});
    }
  }, [movedAt]);

  const toConnect = useCallback(() => update({ scene: "connect" }), [update]);

  if (!lesson) return null;

  /** The only ways out. Saving must not delay the door opening. */
  const leave = (path, { level = null } = {}) => {
    if (leaving.current) return;
    leaving.current = true;
    fetch(`${API}/settings/profile`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      keepalive: true,
      body: JSON.stringify({
        player_motivation: lesson.motivation || null,
        self_assessed_level: level || lesson.level || null,
        detected_rating: lesson.detected?.rating ?? null,
        detected_platform: lesson.detected?.platform ?? null,
      }),
    }).catch(() => {});
    clearLesson(me?.user_id);
    navigate(path, { state: { fromActivationHub: true } });
  };
  const finish = (path, nextAction, extra) => {
    track(ANALYTICS_EVENTS.ONBOARDING_INTRO_COMPLETED, { next_action: nextAction });
    leave(path, extra);
  };
  const openGame = () => finish(`/game/${lesson.gameId}`, "first_game");
  const skip = () => {
    track(ANALYTICS_EVENTS.ONBOARDING_INTRO_SKIPPED, { state: lesson.scene });
    // They asked for a game and were sent here first: skipping gives it to them.
    leave(cameFrom.startsWith("/play-with-coach") ? cameFrom : "/home");
  };

  const onConnected = async (got, accounts, say) => {
    track(ANALYTICS_EVENTS.ONBOARDING_ACCOUNT_CONNECTED, {
      source: accounts.length > 1 ? "both" : accounts[0].platform,
    });
    track(ANALYTICS_EVENTS.FUNNEL_IMPORT_DONE, {
      source: "onboarding",
      status: got.imported > 0 ? "new_games" : "already_current",
      total_items: got.imported,
    });
    say("Choosing a game to start with…");
    const first = await callApi("/journey/first-aha", {});
    if (!first.game_id) throw new Error("Your games are in, but I couldn’t open one yet. Please try again.");
    track(ANALYTICS_EVENTS.FUNNEL_FIRST_AHA, { was_loss: first.was_loss });
    const reading = {
      scene: "reading", gameId: first.game_id, wasLoss: first.was_loss,
      found: got.found, detected: got.detected, readingSince: Date.now(),
      // One site imported and the other saved name is not there. The student
      // sees their games plus a line about the dead name, never a failure.
      note: got.note || "",
    };
    update(reading);
    // /onboarding always opens on the games. From here on the lesson lives at
    // /welcome, where a page that is thrown away mid-wait comes back to it.
    if (startAt === "connect") {
      saveLesson(me?.user_id, { ...lesson, ...reading, at: Date.now() });
      navigate("/welcome", { replace: true });
    }
  };

  switch (lesson.scene) {
    case "why":
      return (
        <Stage
          key="why"
          title={MOTIVATION_QUESTION}
          testId="scene-why"
          onSkip={skip}
          onBack={() => update({ scene: "meet" })}
        >
          <div className="fl-choices" role="group" aria-label={MOTIVATION_QUESTION}>
            {MOTIVATIONS.map((m) => (
              <button
                key={m.value}
                type="button"
                className="fl-choice"
                aria-pressed={lesson.motivation === m.value}
                data-testid={`hub-motivation-${m.value}`}
                onClick={() => update({ motivation: m.value })}
              >
                {m.label}
              </button>
            ))}
          </div>
          <div aria-live="polite">
            {lesson.motivation && (
              <p className="fl-reply" data-testid="motivation-reply">{MOTIVATION_REPLIES[lesson.motivation]}</p>
            )}
          </div>
          <div className="fl-actions">
            <button
              type="button"
              className="fl-btn"
              data-testid="why-continue"
              onClick={() => update({ scene: "level" })}
            >
              {lesson.motivation ? "Continue" : "I’d rather not say"}
            </button>
          </div>
        </Stage>
      );

    case "level":
      return (
        <Stage
          key="level"
          title={LEVEL_QUESTION}
          lead="It only decides where I start."
          testId="scene-level"
          onSkip={skip}
          onBack={() => update({ scene: "why" })}
        >
          <div className="fl-choices" role="group" aria-label={LEVEL_QUESTION}>
            {SELF_LEVELS.map((l) => (
              <button
                key={l.value}
                type="button"
                className="fl-choice"
                aria-pressed={lesson.level === l.value}
                data-testid={`hub-level-${l.value}`}
                onClick={() => {
                  track(ANALYTICS_EVENTS.ONBOARDING_LEVEL_CHOSEN, { level: l.value });
                  update({ level: l.value });
                }}
              >
                {l.label}
              </button>
            ))}
          </div>
          <div aria-live="polite">
            {lesson.level && (
              <p className="fl-reply" data-testid="level-reply">{LEVEL_REPLIES[lesson.level]}</p>
            )}
          </div>
          <div className="fl-actions">
            <button
              type="button"
              className="fl-btn"
              data-testid="level-continue"
              onClick={async () => {
                // The first position is chosen from the saved level, so the
                // level is on the account before that position is asked for.
                if (lesson.level && lesson.level !== "learning_moves") {
                  // A slow save must not hold the lesson: after 3s the
                  // position comes anyway, matched as well as we can.
                  await Promise.race([
                    callApi("/settings/profile", lessonForAccount(lesson)).catch(() => {}),
                    new Promise((r) => { setTimeout(r, 3000); }),
                  ]);
                }
                update({ scene: lesson.level === "learning_moves" ? "steps" : "moments" });
              }}
            >
              {!lesson.level ? "I’d rather not say"
                : lesson.level === "learning_moves" ? "Teach me the moves" : "Show me a position"}
            </button>
          </div>
        </Stage>
      );

    case "steps":
      return (
        <StepsScene
          onSkip={skip}
          // From the day card (?class=): a lesson, not onboarding. Saying
          // "learning the moves" for a rated student would hide his day.
          onHome={fromDayCard ? () => navigate("/home")
            : () => finish("/home", "first_steps", { level: lesson.level || "learning_moves" })}
        />
      );

    case "moments":
      return (
        <MomentsScene
          answered={lesson.answered}
          onAnswered={(n) => update({ answered: Math.min(n, MOMENTS_PER_LESSON) })}
          onDone={toConnect}
          onSkip={skip}
        />
      );

    case "connect":
      return (
        <ConnectScene
          key="connect"
          me={me}
          onConnected={onConnected}
          onNoAccount={() => update({ scene: "start" })}
          onSkip={startAt === "connect" ? undefined : skip}
          onBack={startAt === "connect" ? () => navigate(-1) : () => update({ scene: "why" })}
        />
      );

    case "resume":
      // The same waiting page, while the first game is being chosen. One
      // second of it, and never the connect form.
      return (
        <ReadingScene
          gameId={null}
          wasLoss={null}
          onSkip={skip}
          onHome={() => finish("/home", "home")}
        />
      );

    case "reading":
      return (
        <ReadingScene
          gameId={lesson.gameId}
          wasLoss={lesson.wasLoss}
          found={lesson.found}
          note={lesson.note}
          since={lesson.readingSince}
          onOpen={() => update({ scene: "discovery" })}
          onStart={() => update({ scene: "start" })}
          onHome={() => finish("/home", "home")}
        />
      );

    case "discovery":
      return (
        <DiscoveryScene
          gameId={lesson.gameId}
          onDone={(objective) => update({ scene: "objective", objective })}
          // Their game is still there to look at, with or without this.
          onUnavailable={openGame}
        />
      );

    case "objective":
      return (
        <ObjectiveScene
          objective={lesson.objective}
          wanted={MOTIVATIONS.find((m) => m.value === lesson.motivation)?.label}
          onPractise={(href) => finish(href, "practice")}
          onOpen={openGame}
          onHome={() => finish("/home", "home")}
        />
      );

    case "start":
      return (
        <StartScene
          key="start"
          level={lesson.level}
          onLearn={(level) => update({ level, scene: "steps" })}
          onStart={(cta, path, level) => {
            track(ANALYTICS_EVENTS.FUNNEL_ACTIVATION_CTA, { cta });
            finish(path, cta, { level });
          }}
          onSkip={skip}
          onBack={toConnect}
        />
      );

    default:
      return (
        <Stage
          key="meet"
          title="Hey, I’m your new chess coach."
          lead="Before we start improving your chess, I’d love to understand how you play."
          testId="scene-meet"
          onSkip={skip}
          aside={<OpeningBoard />}
          asideLast
        >
          <div className="fl-actions">
            <button type="button" className="fl-btn" data-testid="meet-start" onClick={() => update({ scene: "why" })}>
              Let’s get to know each other
            </button>
            <button type="button" className="fl-quiet" data-testid="meet-games" onClick={toConnect}>
              Start from my own games
            </button>
          </div>
        </Stage>
      );
  }
}
