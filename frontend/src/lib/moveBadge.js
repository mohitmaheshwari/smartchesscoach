// Which badge the board draws on a reviewed move, and whether it draws one.
//
// Pulled out of the JSX closure in GameDecryptionV5 on 2026-09-29 so it can be
// tested. Behaviour is unchanged except for the opp_ prefix, noted below.

export const BADGE_TIERS = new Set([
  "brilliant", "best", "excellent", "good", "okay", "book",
  "inaccuracy", "mistake", "blunder", "miss", "checkmate",
]);

/** The severity word R12 used in the caption, so badge and words agree. */
export function tierFromCaption(move) {
  if (!move) return null;
  if (move.caption_severity_word) return move.caption_severity_word;
  // Legacy documents written before that field existed still carry the word
  // in their text; they get backfilled on the next V5 re-render.
  const narrative = (move.narrative || "").toLowerCase();
  if (narrative.includes("is a major blunder")) return "blunder";
  if (narrative.includes("is a serious mistake")) return "mistake";
  if (narrative.includes("is a mistake")) return "mistake";
  if (narrative.includes("is an inaccuracy")) return "inaccuracy";
  return null;
}

/**
 * The badge tier for a move, or null for no badge.
 *
 * The opp_ strip is the fix for Mohit 2026-09-29: "some opponent moves just
 * doesn't tell if they are good, blunder or you know?" The backend names the
 * opponent's tiers opp_inaccuracy / opp_mistake / opp_blunder, and the board's
 * icon table has no such keys, so those cards drew nothing at all. An opponent
 * move was badged only when its caption text happened to contain "is a
 * mistake" or "is an inaccuracy" for the parse above to catch -- which is why
 * Qd6 (76cp) and Qa5 (352cp) were badged and Bg4 (53cp), captioned "Lines up
 * the knight on f3 in front of the queen", was silent.
 */
export function resolveBadgeTier(move) {
  const tier = gradeTier(move);
  if (passedUpMate(move) && (!tier || FINE_TIERS.has(tier))) return "miss";
  return tier === "good" && namesStrongerMove(move) ? "okay" : tier;
}

const bare = (san) => String(san || "").replace(/[+#!?]+$/, "");

/**
 * The card's own words name a better move than the one played. Mohit
 * (2026-12-21): such a card says "Okay", not "Good" -- G-S12-35 29.Qd4 read
 * "Good" beside "Qd4 lets them play Qe7. Bxd5 was better".
 */
export function namesStrongerMove(move) {
  const best = bare(move?.best_move_san);
  if (!best || best === bare(move?.move_san)) return false;
  const text = String(move?.caption || move?.narrative || "");
  const esc = best.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`(^|[^A-Za-z0-9])${esc}(?![A-Za-z0-9])`).test(text);
}

const FINE_TIERS = new Set(["brilliant", "best", "excellent", "good", "book"]);

/**
 * Checkmate was there in one move and another move was played. A player who
 * stays winning loses nothing by the engine's count, so the grade says "Good"
 * beside a card that says "Rh3 was checkmate at once". The board settles this
 * one: no such move is good, for either side.
 */
export const passedUpMate = (move) =>
  /#$/.test(move?.best_move_san || "") && !/#$/.test(move?.move_san || "");

function gradeTier(move) {
  if (!move) return null;

  // The move that ended the game, whoever played it. It read "Good".
  if (/#$/.test(move.move_san || "")) return "checkmate";

  const fromCaption = tierFromCaption(move);
  if (fromCaption) return fromCaption;

  let severity = move.severity;
  if (typeof severity === "string" && severity.startsWith("opp_")) {
    severity = severity.slice(4);
  }
  // The server has a grade between mistake and blunder (severity.py TIER_ORDER)
  // that the board has no icon for, so those cards drew nothing: a won game
  // given away as a draw (Ne4, Bh2+ and Bf4 repeating) had no badge at all.
  if (severity === "serious") severity = "mistake";

  // Nothing usable on an opponent card: say how the move went from its cost,
  // rather than leaving the player unable to tell good from bad.
  if ((!severity || severity === "context" || severity === "good") && !move.is_user_move) {
    const cpLoss = Math.abs(move.cp_loss || 0);
    if (cpLoss >= 200) severity = "blunder";
    else if (cpLoss >= 100) severity = "mistake";
    else if (cpLoss >= 50) severity = "inaccuracy";
    else if (cpLoss <= 5) severity = "best";
    else severity = "good";
  }

  // The words win when they contradict the tier.
  //
  // This file exists so "badge and words agree", and on 8.1% of reviewed
  // cards they do not: measured over 55,135 stored cards, 4,465 carry a
  // bad `severity` while `severity_practical` -- the classifier the CAPTION
  // is written from -- says the move was fine. Mohit 2026-10-17 on move 12
  // d4, badged Mistake above a card reading "d4 is fine - you're still
  // winning." at +7.4: "it shouldn't be call mistake, really, see for
  // yourself." The worst of them badge a forced best move: "You were in
  // check with only 2 legal moves, and Kh1 is the best of them" -- Blunder.
  //
  // classify_severity_practical is the right authority here. It scores the
  // win-probability change rather than raw cp_loss, which is what softens
  // "+8.6 -> +7.4" to nothing, and its docstring quotes the instruction it
  // was built for: "don't purely threshold on cp_loss."
  //
  // Only ever SOFTENS, and only when the caption itself said nothing bad.
  // Where the caption does say "is an inaccuracy", badge and words already
  // agree and the badge stays -- overriding there would re-open the same
  // gap from the other side. Nothing is hardened: the 2,038 cards whose
  // practical tier is worse than their severity keep the gentler badge,
  // because the sentence beside them is the gentler one too.
  const practical = move.severity_practical;
  const BAD = new Set(["inaccuracy", "mistake", "blunder", "miss", "serious"]);
  if (practical === "good" && BAD.has(severity)) return "good";

  if (!severity || severity === "context") return null;
  // A tier the board cannot draw is the same as no badge, so never return one.
  return BADGE_TIERS.has(severity) ? severity : null;
}

/**
 * The mark beside a move in the move list: the same grade the card's badge
 * shows, so the list never says "?" over a card badged Good (tester, R141:
 * 8d8b53b1 20.hxg4 read "?" in the list and Good on the card).
 */
export const LIST_MARKS = { blunder: "??", mistake: "?", inaccuracy: "?!" };

export function moveListTier(move) {
  const tier = resolveBadgeTier(move);
  if (tier && LIST_MARKS[tier]) return tier;
  return move?.is_best_move && tier !== "miss" ? "best" : null;
}

/** The tags a review card may show. A tag that names a reason has to be the
 *  reason the note gives (the server says which: services/card_reason.py), and
 *  the tags are the student's own, so the opponent's card carries none. */
/** The second half of a tag, when a student should read it, else "".
 *
 * Only a card's own reason carries one ("Missed chance · attack first"). The
 * analysis tags -- "seq. miscalc", "missed tactic", a time spent like "4.0s"
 * -- are our names for things; the tester read them as internal text
 * (2026-12-14). Those badges carry a subtype_key or are time badges.
 */
export function badgeDetail(b) {
  const d = b?.subtype_short;
  if (!d || b.subtype_key || b.kind === "time") return "";
  return d.toLowerCase() === String(b.label || "").toLowerCase() ? "" : d;
}

export function badgesForCard(move, badges) {
  if (!move?.is_user_move) return [];
  const reason = move.card_reason;
  const kept = (badges || []).filter(
    (b) => b?.kind !== "topic" || !reason || (
      (reason.topics || []).includes(b.topic_key)
      // "missed fork" beside a note about a free bishop: right topic, wrong tactic.
      && !(reason.hide_tags || []).includes(b.subtype_key)
    )
  );
  return reason?.badge ? [{ kind: "topic", ...reason.badge }, ...kept] : kept;
}
