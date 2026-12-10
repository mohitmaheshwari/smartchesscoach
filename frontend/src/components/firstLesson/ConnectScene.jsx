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

  // The platforms whose saved name we already know is not there.
  const dead = new Set(me?.dead_links || []);

  const accounts = PLATFORMS
    .map(({ platform, field }) => {
      const username = names[platform].trim().toLowerCase();
      // Already checked by the server on an earlier visit, so only its
      // games need bringing in again -- UNLESS the server has since been
      // told the name is not there. One student sat with "p" saved: the
      // form filled itself in, called the name checked, skipped the check
      // and failed at the import, which told them nothing. A name we know
      // is wrong is never treated as checked.
      const saved = (me?.[field] || "").toLowerCase();
      return {
        platform,
        username,
        linked: username === saved && !dead.has(platform),
      };
    })
    .filter((a) => a.username);

  // Said before anything runs, not after an import fails.
  const deadNames = PLATFORMS
    .filter(({ platform, field }) =>
      dead.has(platform) && names[platform].trim().toLowerCase() === (me?.[field] || "").toLowerCase())
    .map(({ platform }) => PLATFORM_NAME[platform]);
  const deadNotice = deadNames.length
    ? `I couldn’t find your ${deadNames.join(" or ")} account. Please check the spelling and give me the right name.`
    : "";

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
      // One site worked and the other name is dead: the student goes on, and
      // the dead name is a note beside the success rather than a failure that
      // hides it. The note travels with `got` to the scene they land on --
      // this one is gone the moment onConnected moves them along.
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
        {/* Said as soon as the page opens, before anything is tried. A
            student whose saved name is wrong used to learn it only from a
            failed import, which told them nothing about why. */}
        {deadNotice && !problem && (
          <p className="fl-problem" role="alert" data-testid="connect-dead-name">{deadNotice}</p>
        )}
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
