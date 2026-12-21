/**
 * An opponent's move must say how it went.
 *
 * Mohit 2026-09-29, on a card reading "Bg4 [Opponent] — Bg4. Lines up the
 * knight on f3 in front of the queen." with no verdict anywhere on it:
 * "some opponent moves just doesn't tell if they are good, blunder or you
 * know?"
 *
 * Bg4 is 53cp, which the backend tiers as opp_inaccuracy. The board's icon
 * table has keys for inaccuracy/mistake/blunder and none beginning opp_, so
 * the lookup missed and nothing was drawn. Qd6 (76cp) and Qa5 (352cp) WERE
 * badged only because their captions contain "is an inaccuracy" and "is a
 * major blunder" for the text parse to catch.
 */
import { BADGE_TIERS, resolveBadgeTier, tierFromCaption, badgesForCard, moveListTier } from "./moveBadge";

const opp = (over) => ({ is_user_move: false, ...over });

describe("the reported card", () => {
  test("Bg4 at 53cp is badged instead of silent", () => {
    expect(
      resolveBadgeTier(opp({ severity: "opp_inaccuracy", cp_loss: 53, narrative: "Bg4. Lines up the knight on f3 in front of the queen." }))
    ).toBe("inaccuracy");
  });

  test("every opponent tier maps onto a tier the board can draw", () => {
    for (const [backend, expected] of [
      ["opp_inaccuracy", "inaccuracy"],
      ["opp_mistake", "mistake"],
      ["opp_blunder", "blunder"],
    ]) {
      const tier = resolveBadgeTier(opp({ severity: backend, cp_loss: 150 }));
      expect(tier).toBe(expected);
      expect(BADGE_TIERS.has(tier)).toBe(true);
    }
  });

  test("a tier the board has no icon for is treated as no badge, never passed through", () => {
    expect(resolveBadgeTier(opp({ severity: "opp_serious", cp_loss: 0 }))).not.toBe("serious");
  });
});

describe("the move that ends the game", () => {
  // Nc7#: the server grades it "good", the best grade it has.
  test("says checkmate, whoever played it and whatever its grade", () => {
    expect(resolveBadgeTier({ is_user_move: true, move_san: "Nc7#", severity: "good", severity_practical: "good" })).toBe("checkmate");
    expect(resolveBadgeTier(opp({ move_san: "Qxf7#", severity: "context", cp_loss: 0 }))).toBe("checkmate");
    expect(BADGE_TIERS.has("checkmate")).toBe(true);
  });

  test("a check is not a checkmate", () => {
    expect(resolveBadgeTier({ is_user_move: true, move_san: "Nc7+", severity: "good" })).toBe("good");
  });
});

describe("a serious mistake is badged", () => {
  // Ne4: won before, only a draw after it. The server grades it "serious".
  test("on our card and on theirs", () => {
    expect(resolveBadgeTier({ is_user_move: true, severity: "serious", severity_practical: "blunder" })).toBe("mistake");
    expect(resolveBadgeTier(opp({ severity: "opp_serious", cp_loss: 300 }))).toBe("mistake");
  });
});

describe("an opponent move that was fine still says so", () => {
  test("a near-best move reads as best", () => {
    expect(resolveBadgeTier(opp({ severity: "context", cp_loss: 2 }))).toBe("best");
  });

  test("a small drift reads as good", () => {
    expect(resolveBadgeTier(opp({ severity: "context", cp_loss: 20 }))).toBe("good");
  });
});

describe("the caption keeps the last word", () => {
  test("the severity word R12 used wins over the tier", () => {
    expect(
      resolveBadgeTier(opp({ caption_severity_word: "blunder", severity: "opp_inaccuracy", cp_loss: 53 }))
    ).toBe("blunder");
  });

  test("legacy documents are read from their text", () => {
    expect(tierFromCaption({ narrative: "Opponent's Qa5 is a major blunder." })).toBe("blunder");
    expect(tierFromCaption({ narrative: "Opponent's Qd6 is an inaccuracy." })).toBe("inaccuracy");
    expect(tierFromCaption({ narrative: "Bg4. Lines up the knight." })).toBeNull();
  });
});

describe("your own moves are unchanged", () => {
  test("a user move with no severity draws nothing", () => {
    expect(resolveBadgeTier({ is_user_move: true, severity: "context", cp_loss: 300 })).toBeNull();
  });

  test("a user move keeps its own tier", () => {
    expect(resolveBadgeTier({ is_user_move: true, severity: "blunder", cp_loss: 523 })).toBe("blunder");
  });

  test("no move at all draws nothing", () => {
    expect(resolveBadgeTier(null)).toBeNull();
  });
});

describe("the badge does not contradict the caption", () => {
  // Mohit 2026-10-17, move 12 d4 of 8d05d6b9: the board said Mistake above a
  // card reading "d4 is fine - you're still winning." at +7.4.
  // severity='mistake', severity_practical='good', is_mistake=false, and the
  // engine's own row said evaluation='good'. Three fields said fine; the
  // badge read the fourth.
  test("a mistake the caption calls fine is badged good", () => {
    expect(resolveBadgeTier({
      severity: "mistake",
      severity_practical: "good",
      is_user_move: true,
    })).toBe("good");
  });

  test("a blunder badge never survives on a forced best move", () => {
    // "You were in check with only 2 legal moves, and Kh1 is the best of
    // them." -- badged Blunder before this.
    expect(resolveBadgeTier({
      severity: "blunder",
      severity_practical: "good",
      is_user_move: true,
    })).toBe("good");
  });

  test("but a caption that DOES say inaccuracy keeps its badge", () => {
    // "Opponent's Rxd2 is an inaccuracy. Play g5." -- here the badge and the
    // words already agree, and softening would re-open the gap the other way.
    expect(resolveBadgeTier({
      severity: "inaccuracy",
      severity_practical: "good",
      caption_severity_word: "inaccuracy",
      is_user_move: false,
    })).toBe("inaccuracy");
  });

  test("nothing is hardened: a gentler severity is left alone", () => {
    expect(resolveBadgeTier({
      severity: "good",
      severity_practical: "inaccuracy",
      is_user_move: true,
    })).toBe("good");
  });

  test("a real mistake still badges as one", () => {
    expect(resolveBadgeTier({
      severity: "mistake",
      severity_practical: "mistake",
      is_user_move: true,
    })).toBe("mistake");
  });

  test("no practical tier at all changes nothing", () => {
    expect(resolveBadgeTier({
      severity: "mistake",
      is_user_move: true,
    })).toBe("mistake");
  });
});

describe("badgesForCard", () => {
  const king = { kind: "topic", topic_key: "king_safety", label: "King safety" };
  const time = { kind: "time", topic_key: "time_management", label: "Moved fast" };
  const card = (card_reason) => ({ is_user_move: true, card_reason });

  test("a tag about something the note does not say is dropped", () => {
    expect(badgesForCard(card({ topics: ["piece_safety"] }), [king, time])).toEqual([time]);
  });
  test("a tag that matches the note stays", () => {
    expect(badgesForCard(card({ topics: ["king_safety"] }), [king])).toEqual([king]);
  });
  test("the right topic with the wrong tactic is dropped", () => {
    const fork = { kind: "topic", topic_key: "missed_tactic", subtype_key: "missed_fork", label: "Tactical" };
    const reason = { topics: ["missed_tactic"], hide_tags: ["missed_fork"] };
    expect(badgesForCard(card(reason), [fork, time])).toEqual([time]);
    expect(badgesForCard(card({ topics: ["missed_tactic"], hide_tags: [] }), [fork])).toEqual([fork]);
  });
  test("a proved reason brings its own tag", () => {
    const badge = { label: "Missed chance", subtype_short: "attack first" };
    expect(badgesForCard(card({ topics: [], badge }), [king])).toEqual([{ kind: "topic", ...badge }]);
  });
  test("an older card keeps its tags, and the opponent's card has none", () => {
    expect(badgesForCard(card(undefined), [king])).toEqual([king]);
    expect(badgesForCard({ is_user_move: false }, [king])).toEqual([]);
  });
});


describe("badgeDetail", () => {
  const { badgeDetail } = require("./moveBadge");
  test("a card's own reason keeps its second half", () => {
    expect(badgeDetail({ label: "Missed chance", subtype_short: "attack first" })).toBe("attack first");
  });
  test("analysis tags and clock times are not shown", () => {
    expect(badgeDetail({ kind: "topic", label: "Tactic", subtype_short: "seq. miscalc", subtype_key: "tactical_seq_loss" })).toBe("");
    expect(badgeDetail({ kind: "topic", label: "Tactic", subtype_short: "missed tactic", subtype_key: "missed_generic_tactic" })).toBe("");
    expect(badgeDetail({ kind: "time", label: "Low on time", subtype_short: "4.0s", subtype_key: "time_pressure_blunder" })).toBe("");
  });
  test("nothing repeats the label", () => {
    expect(badgeDetail({ label: "Endgame", subtype_short: "endgame" })).toBe("");
  });
});

describe("the move list shows the card's grade (tester, R141)", () => {
  const { moveListTier } = require("./moveBadge");
  test("20.hxg4: graded mistake, practical good -> no mark, like the Good badge", () => {
    const m = { is_user_move: true, move_san: "hxg4", severity: "mistake",
      severity_canonical: "mistake", severity_practical: "good",
      narrative: "hxg4 keeps you winning, but it was not the best move. Bf7+ was better." };
    expect(resolveBadgeTier(m)).toBe("good");
    expect(moveListTier(m)).toBe(null);
  });
  test("21.b4: the caption's word is inaccuracy -> ?! not ?", () => {
    const m = { is_user_move: true, move_san: "b4", severity: "mistake",
      severity_practical: "inaccuracy", caption_severity_word: "inaccuracy",
      narrative: "You played b4; Qe2 was the stronger move here." };
    expect(moveListTier(m)).toBe("inaccuracy");
  });
  test("a serious move still reads as a mistake", () => {
    expect(moveListTier({ is_user_move: true, move_san: "Qd2", severity: "serious" })).toBe("mistake");
  });
});

describe("a mate in one that was passed up", () => {
  const { moveListTier } = require("./moveBadge");
  // 6k1/5ppp/8/8/8/8/8/R5K1 w: Ra8 is mate, Kf1 is not.
  const passed = { is_user_move: true, move_san: "Kf1", best_move_san: "Ra8#",
    severity: "good", severity_practical: "good", is_best_move: true };
  test("is never Good or Best, for either side, nor marked ! in the list", () => {
    expect(resolveBadgeTier(passed)).toBe("miss");
    expect(resolveBadgeTier({ ...passed, is_user_move: false, severity: "context", cp_loss: 0 })).toBe("miss");
    expect(moveListTier(passed)).toBe(null);
  });
  test("keeps a worse grade, and a softened one is not green either", () => {
    expect(resolveBadgeTier({ ...passed, severity: "blunder", severity_practical: "blunder" })).toBe("blunder");
    expect(resolveBadgeTier({ ...passed, severity: "blunder" })).toBe("miss");
  });
  test("playing the mate is checkmate, and a longer mate is graded as before", () => {
    expect(resolveBadgeTier({ ...passed, move_san: "Ra8#" })).toBe("checkmate");
    expect(resolveBadgeTier({ ...passed, best_move_san: "Ra7" })).toBe("good");
  });
});

// Mohit 2026-12-21: a card whose words name a stronger move says "Okay".
// Hand-built cards; the shape is G-S12-35 29.Qd4 (practical tier good).
describe("a good move whose card names a stronger one says Okay", () => {
  const card = (over) => ({
    is_user_move: true, move_san: "Qd4", best_move_san: "Bxd5", severity: "inaccuracy",
    severity_practical: "good", caption: "Qd4 lets them play Qe7. Bxd5 was better.", ...over,
  });
  it("names the better move: Okay", () => {
    expect(resolveBadgeTier(card())).toBe("okay");
  });
  it("does not name it: still Good", () => {
    expect(resolveBadgeTier(card({ caption: "Qd4 keeps the centre." }))).toBe("good");
  });
  it("the move played was the best one: still Good", () => {
    expect(resolveBadgeTier(card({ best_move_san: "Qd4+", caption: "Qd4 is the best move." }))).toBe("good");
  });
  it("a square is not a move: Bd5 is not named by 'd5'", () => {
    expect(resolveBadgeTier(card({ best_move_san: "Bd5", caption: "Qd4 hits d5 and Nbd5 follows." }))).toBe("good");
  });
  it("a passed-up mate stays a Miss", () => {
    expect(resolveBadgeTier(card({ best_move_san: "Qh7#", caption: "Qh7 was checkmate at once." }))).toBe("miss");
  });
  it("worse grades are untouched", () => {
    expect(resolveBadgeTier(card({ severity_practical: "inaccuracy" }))).toBe("inaccuracy");
  });
  it("the move list has no mark for Okay", () => {
    expect(moveListTier(card())).toBe(null);
  });
});
