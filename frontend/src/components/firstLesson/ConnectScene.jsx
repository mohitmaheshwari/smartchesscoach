import { useState } from "react";
import { connectAccounts, PLATFORM_NAME } from "@/lib/firstLesson";
import Stage from "./Stage";

const PLATFORMS = [
  { platform: "chess.com", field: "chess_com_username", testId: "chesscom-input" },
  { platform: "lichess", field: "lichess_username", testId: "lichess-input" },
];

/** Scene 4. Two optional names, one button, and an equal way past it. */
export default function ConnectScene({ me, onConnected, onNoAccount, onSkip, onBack }) {
  const [names, setNames] = useState(() =>
    Object.fromEntries(PLATFORMS.map((p) => [p.platform, me?.[p.field] || ""])));
  const [step, setStep] = useState("");
  const [problem, setProblem] = useState("");

  const accounts = PLATFORMS
    .map(({ platform, field }) => {
      const username = names[platform].trim().toLowerCase();
      // Already checked by the server on an earlier visit, so only its
      // games need bringing in again.
      return { platform, username, linked: username === (me?.[field] || "").toLowerCase() };
    })
    .filter((a) => a.username);

  const submit = async (e) => {
    e.preventDefault();
    if (!accounts.length || step) return;
    setProblem("");
    setStep("Looking…");
    try {
      const got = await connectAccounts(accounts, setStep);
      if (!got.found) {
        setProblem("I found you, but there are no games there I can read yet. You can start with me instead.");
        setStep("");
        return;
      }
      await onConnected(got, accounts, setStep);
    } catch (err) {
      setProblem(err.message || "Something went wrong. Please try again.");
      setStep("");
    }
  };

  return (
    <Stage
      title="Now I’d love to see your actual games."
      lead="Tell me your username. It’s public, so there’s no password. I’ll read your recent games and start from those."
      testId="scene-connect"
      onSkip={onSkip}
      onBack={onBack}
    >
      <form onSubmit={submit} className="fl-form">
        {PLATFORMS.map(({ platform, testId }) => (
          <label key={platform} className="fl-field">
            <span>{PLATFORM_NAME[platform]} username</span>
            <input
              className="fl-input"
              data-testid={testId}
              value={names[platform]}
              disabled={Boolean(step)}
              autoCapitalize="none"
              autoCorrect="off"
              autoComplete="off"
              spellCheck={false}
              onChange={(e) => setNames({ ...names, [platform]: e.target.value })}
            />
          </label>
        ))}
        <p className="fl-note">One is enough. Use both if you play on both.</p>
        {problem && <p className="fl-problem" role="alert" data-testid="connect-problem">{problem}</p>}
        <div className="fl-actions">
          <button type="submit" className="fl-btn" data-testid="connect-submit" disabled={!accounts.length || Boolean(step)}>
            <span aria-live="polite">{step || "Read my games"}</span>
          </button>
          <button type="button" className="fl-btn fl-btn-ghost" data-testid="hub-no-account" disabled={Boolean(step)} onClick={onNoAccount}>
            I don’t play online yet
          </button>
        </div>
      </form>
    </Stage>
  );
}
