/**
 * What the backend allows on the Play with Coach setup screen.
 *
 * It answers two separate questions and they disagree on the free tier: the
 * coached game is capped at one a day, an uncoached one is not. Both setup
 * screens read the answer here, so neither can refuse a game that is allowed.
 *
 * Measured on prod 2026-12-09: a student who had used today's coached game,
 * arriving from "Play from here" with a position out of his own game, got a
 * button that navigated to /pricing, while the same payload said
 * `play.allowed: true`.
 */
export const readCoachAccess = ({ experienceConfig, upgradeInfo, gameMode }) => {
  const access = experienceConfig?.access?.coach || {};
  const coachAllowed = access.allowed !== false && !upgradeInfo;
  const playAllowed = experienceConfig?.access?.play?.allowed !== false;
  return {
    access,
    coachAllowed,
    playAllowed,
    // The coach is gated but the board is not: playable, without the coach.
    coachGatedButPlayable: gameMode === "coach" && !coachAllowed && playAllowed,
    upgradeHref: upgradeInfo?.upgrade_url || access.upgrade_url || "/pricing",
    gatedMessage: access.message
      || upgradeInfo?.message
      || "Today’s coached game has been used.",
  };
};
