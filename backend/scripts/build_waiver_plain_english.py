"""Turn the 302 technical waiver reasons into plain English.

Mohit, 2026-12-02: "build a page on what detectors are waived with very
simple reason... in very very simple understandable english language."

Every reason in data/detector_waivers.json starts with a blocker written
for an engineer -- "move_activity_class: nothing stored says whether a
move is active or passive". This maps each blocker to one sentence a
non-engineer can read, and to the person who can actually unblock it,
because that is the question the page exists to answer.

Nothing here invents a reason. A blocker with no mapping is passed
through verbatim and counted, so a new waiver cannot quietly acquire a
friendly sentence that is not true of it.

NO NUMBERS IN THE PLAIN SENTENCE, ENFORCED. On 2026-12-03 this script
was showing Mohit "We never saved how much time was left on the clock.
Not one of 26,735 imported games has it" on eight rows. An audit against
prod the same day found a per-move clock in 98.0 per cent of games and a
field literally called `rushed_critical` on 13,199 of them. The false
part was not in the waiver file -- it was a figure I typed into the
table below, where no audit could reach it. So a plain sentence may now
only REPHRASE; every number stays in the row's own `technical` reason,
which comes from the audited source, and `_assert_no_numbers` refuses to
build the page if a sentence carries a digit.

    python scripts/build_waiver_plain_english.py --out ../waivers_plain.json
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import sys
from typing import Any, Dict, List, Tuple

_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(_BACKEND, "data", "detector_waivers.json")

# Who can move it. These four are the whole answer to "why is it waived".
BY_CODE = "code"            # we have the data; the code is not written
BY_DECISION = "decision"    # nobody has agreed what it means
BY_DATA = "data"            # the data was never saved
BY_PLAYER = "player"        # only the player can tell us
BY_SETUP = "setup"          # built, not installed or not checked
BY_LOADER = "loader"        # the data IS stored; nothing reads it yet
BY_ASSESSMENT = "assessment"  # the quiz exists and never reached players
BY_WIRING = "wiring"        # the engine can answer; nothing asks it
BY_MODEL = "model"          # needs a trustworthy model of human difficulty
BY_TIME = "time"            # nothing missing; needs months of outcomes

# (prefix of the technical reason) -> (plain sentence, who)
# Longest prefix wins, so the specific lines may sit after the general.
RULES: List[Tuple[str, str, str]] = [
    ("board-provable; algorithm not yet written",
     "The game already shows this. Nobody has written the code for it "
     "yet.", BY_CODE),

    ("needs an operational definition",
     "We have not agreed what this means precisely enough to count it. "
     "Two coaches would mark the same game differently.", BY_DECISION),

    # --- the 2026-12-03 reconciliation ------------------------------
    # These replace the sentence above on seventy-one rows. It had said
    # nobody had defined them, while a written specification for every
    # one of them was sitting in the repository. What actually blocks
    # them is named here instead.

    ("AS: the assessment engine exists",
     "There is a short exercise that would show this, and it was never "
     "put in front of players. Almost nobody has ever answered one, so "
     "we cannot say whether they would.", BY_ASSESSMENT),

    ("Q: candidates are stored",
     "This needs to know how good his other choices were, not just his "
     "move. The engine can already work that out. The part that "
     "analyses games never asks it, so the answer was never saved.",
     BY_WIRING),

    ("DIFF: a human move probability is stored",
     "This needs to know how hard the move was for a player of his "
     "strength, before seeing what he played. We do not have a model of "
     "that we trust yet.", BY_MODEL),

    ("DIFF/RISK: a human move probability is stored",
     "This needs to know how hard the move was, and how risky each safe "
     "choice was, before seeing what he played. We have neither in a "
     "form we trust.", BY_MODEL),

    ("RISK: needs a calibrated prospective risk distribution",
     "This needs to know how risky each sound choice was before he "
     "chose. Judging risk by what went wrong afterwards would make "
     "every bad result look reckless.", BY_MODEL),

    ("TB: no Syzygy files are installed",
     "Needs the endgame answer book, which gives the exact result of a "
     "position with few pieces. It is not installed on the server.",
     BY_SETUP),

    ("no dependency is missing; the row cannot report anything until",
     "Nothing is missing. It needs the same players followed over "
     "months before it can honestly say anything.", BY_TIME),

    ("needs the tablebase oracle wired in",
     "Needs the endgame answer book, which gives the exact result of a "
     "position with few pieces. It is installed on Mohit's PC and not "
     "yet on the server.", BY_SETUP),

    ("needs a product surface or data capture that does not exist",
     "There is no screen in the app where this would ever be shown, and "
     "nothing in the app records it.", BY_DECISION),

    ("needs the player to report something",
     "Only the player can tell us this. His games do not show what he "
     "was thinking, so it has to be asked.", BY_PLAYER),

    ("code exists and is unvalidated",
     "The code is written, but it has never been checked against real "
     "games, so we do not know if it is right.", BY_SETUP),

    ("is_critical is OUTCOME-DERIVED",
     "The only label we have cheats. It is set by what happened after "
     "the move, so it cannot be used to spot the move coming.", BY_DATA),

    # --- audited against prod 2026-12-03: these say what IS there ----
    ("the clock IS stored",
     "His clock is saved for almost every game. The part of the code "
     "that loads games for this check skips it.", BY_LOADER),
    ("the opponent's clock IS stored",
     "Both clocks are saved in the game record. The part of the code "
     "that loads games for this check skips them.", BY_LOADER),
    ("the increment is recoverable",
     "The added time per move is written in the game record but never "
     "read out of it.", BY_LOADER),
    ("the dated rating series is derivable",
     "Every game already carries his rating and its date, so his rating "
     "over time can be built. Nothing builds it.", BY_LOADER),
    ("sittings are derivable",
     "Every game carries the time it was played, so his sittings can be "
     "worked out from the gaps. Nothing works them out.", BY_LOADER),
    ("a tournament flag is recoverable",
     "Some games name a tournament in the game record. The import does "
     "not pull it out into a field we can filter on.", BY_LOADER),

    ("move_activity_class",
     "Nothing we store says whether a move was an attacking move or a "
     "passive one. The shortcut we tried for it was measured wrong on "
     "our own games.", BY_CODE),
    ("pawn_structure_class",
     "Nothing we store names the kind of pawn structure on the board.",
     BY_CODE),
    ("structure_symmetry_class",
     "Nothing we store says whether both sides have a mirror-image "
     "structure or different ones.", BY_CODE),
    ("unsound_attack_class",
     "Nothing we store says whether an attack was justified by the "
     "position or just hopeful.", BY_CODE),
    ("threat_was_ignorable",
     "Nothing we store says whether a threat could safely be ignored.",
     BY_CODE),
    ("queens_on_board",
     "A simple fact we do not store yet: whether the queens are still "
     "on.", BY_CODE),
    ("castling_sides",
     "A simple fact we do not store yet: which side each king castled "
     "to.", BY_CODE),
    ("material_balance",
     "A simple fact we do not store yet: who was up material at that "
     "moment.", BY_CODE),
    ("is_recapture",
     "A simple fact we do not store yet: whether a move was taking "
     "back a piece that had just been taken.", BY_CODE),

    ("pre_move_difficulty",
     "Needs a measure of how hard a position was BEFORE seeing the "
     "move. Judging difficulty from the mistake is circular.", BY_CODE),

    ("needs an EDGE band",
     "Needs the game split into stretches where it was close, which the "
     "code that finds those stretches does not do yet.", BY_CODE),
    ("needs a multi-bucket curve",
     "Needs the answer as a curve across several groups, not a "
     "two-group comparison.", BY_CODE),

    ("rated/casual metadata is not stored",
     "The games we import never say whether they were rated or casual, "
     "and the game record does not either.", BY_DATA),
    ("needs a rated/casual flag",
     "The games we import never say whether they were rated or casual.", BY_DATA),
    ("needs each opening's prior exposure count",
     "Needs a count of how many times he had met each opening before, "
     "in order. We do not build that.", BY_CODE),

    # --- the rest of the missing position labels -------------------
    ("attack_initiation_class",
     "Nothing we store says who started the attack.", BY_CODE),
    ("pawn_break_class",
     "Nothing we store marks a pawn break, so we cannot tell a good "
     "one from a bad one.", BY_CODE),
    ("tension_release_class",
     "Nothing we store says whether a move released the tension or "
     "kept it.", BY_CODE),
    ("unsound_complication_class",
     "Nothing we store says whether he made the position messy on "
     "purpose or by accident.", BY_CODE),
    ("plan_continuity_class",
     "Nothing we store says whether consecutive moves followed one "
     "plan or jumped between plans.", BY_CODE),
    ("risk_class",
     "Nothing we store rates how risky a move was.", BY_CODE),
    ("king_threat_prover",
     "There is no code that can prove a king was genuinely in danger, "
     "so any claim about king safety would be a guess.", BY_CODE),
    ("maneuver_repetition",
     "The move list contains this, but the part that loads games "
     "throws away what it needs.", BY_CODE),

    # --- games in order, which we have but do not assemble ---------
    ("needs per-opening history ordered in time",
     "Needs his games in the order he played them, grouped by opening. "
     "We have the games; we do not line them up like that.", BY_CODE),
    ("needs the ordered game sequence",
     "Needs his games in the order he played them. We have them; we do "
     "not line them up.", BY_CODE),
    ("needs per-game quality as a series",
     "Needs how well he played game by game, as a line over time. We "
     "measure each game but never join them up.", BY_CODE),
    ("needs per-skill series by time control",
     "Needs each skill tracked over time and split by game length. We "
     "do not build that.", BY_CODE),
    ("same session boundaries",
     "Needs games grouped into sittings. Nothing decides where one "
     "sitting ends and the next begins.", BY_CODE),
    ("needs episodes plus material_balance",
     "Needs the game cut into stretches, plus who was up material in "
     "each. Neither is built.", BY_CODE),
    ("needs episodes plus an initiative measure",
     "Needs the game cut into stretches, plus a measure of who was "
     "pressing. Neither is built.", BY_CODE),
    ("needs the opponent's rows",
     "Needs the opponent's moves too, and the part that loads games "
     "throws those away.", BY_CODE),

    # --- things the imported games simply never said ---------------
    ("event standings and stated goals are not captured",
     "Needs what was at stake: the standings and what he was playing "
     "for. We never capture that.", BY_DATA),
    ("needs draw offers",
     "Needs draw offers. The game records do not contain them.", BY_DATA),
    ("needs results against reliable opponent ratings",
     "Needs trustworthy opponent ratings, and the ones we hold are not "
     "reliable enough to compare against.", BY_DATA),

    # --- not enough other players yet ------------------------------
    ("needs a peer benchmark across players",
     "Needs other players to compare him against, and too few of them "
     "have enough analysed games yet.", BY_DATA),
    ("needs the same peer benchmark",
     "Needs other players to compare him against, and we do not have "
     "enough of them yet.", BY_DATA),
    ("waits on CG-22-06",
     "Waiting on another detector that needs more players first.",
     BY_CODE),
    ("waits on validated per-weakness opportunity rates",
     "Waiting on a count of how often he GETS the chance, per "
     "weakness, which is not validated yet.", BY_CODE),
    ("waits on CG-22-08",
     "Waiting on the chance-count work above.", BY_CODE),
    ("waits on CG-22-03",
     "Waiting on another detector in the same family.", BY_CODE),
    # Grouped under time, not decision: nobody owes an answer here. The
    # row is waiting for outcomes to accumulate so the assumptions can be
    # checked, and staying quiet until then is what it is supposed to do.
    ("abstains by default",
     "Deliberately says nothing until the assumptions behind it are "
     "supported. Staying quiet is the correct behaviour here, not a "
     "gap.", BY_TIME),
]

def _assert_no_numbers() -> None:
    """No plain sentence may carry a digit. See the module docstring.

    A number in a rephrasing is a fact nobody audited, because it lives
    here and not in the waiver file the audit script reads. Numbers
    belong in `technical`, which is quoted from the source.
    """
    bad = [(prefix, sentence) for prefix, sentence, _who in RULES
           if any(ch.isdigit() for ch in sentence)]
    if bad:
        lines = "\n".join("  %-40s %s" % (p[:40], s) for p, s in bad)
        raise SystemExit(
            "a plain sentence carries a number, which no audit can reach:\n"
            + lines)


WHO_LABEL = {
    BY_ASSESSMENT: "The exercise exists. It never reached players.",
    BY_WIRING: "The engine can answer it. Nothing asks it.",
    BY_MODEL: "Needs a model of how hard a move is for a human.",
    BY_TIME: "Nothing is missing. It needs months of play.",
    BY_LOADER: "The data is already saved. Nothing reads it yet.",
    BY_CODE: "We have the data. The code is not written.",
    BY_DECISION: "Needs a decision from you about what it means.",
    BY_DATA: "The data was never saved. No code can recover it.",
    BY_PLAYER: "Only the player can tell us.",
    BY_SETUP: "Built already. Needs installing or checking.",
}


def plain(reason: str) -> Tuple[str, str]:
    best: Tuple[int, str, str] = (-1, "", "")
    for prefix, sentence, who in RULES:
        if reason.startswith(prefix) and len(prefix) > best[0]:
            best = (len(prefix), sentence, who)
    if best[0] < 0:
        return ("", "")
    return (best[1], best[2])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    _assert_no_numbers()

    with open(SRC, "r", encoding="utf-8") as fh:
        src = json.load(fh)
    rows: List[Dict[str, Any]] = []
    unmapped: List[str] = []
    for w in src["waivers"]:
        sentence, who = plain(w.get("reason") or "")
        if not sentence:
            unmapped.append("%s | %s" % (w["id"], (w.get("reason") or "")[:70]))
            sentence = w.get("reason") or "No reason recorded."
            who = "unmapped"
        rows.append({
            "id": w["id"],
            "name": w.get("name") or "",
            "category": w.get("category") or "",
            "who": who,
            "why": sentence,
            # kept so the page can show the engineer's wording on demand
            "technical": w.get("reason") or "",
        })

    rows.sort(key=lambda r: (r["who"], r["category"], r["id"]))
    out = {
        "generated": src.get("generated"),
        "total_catalogue": 523,
        "registered": 523 - len(rows),
        "waived": len(rows),
        "who_label": WHO_LABEL,
        "rows": rows,
    }
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
        fh.write("\n")

    print("waived rows: %d" % len(rows))
    for k, v in collections.Counter(r["who"] for r in rows).most_common():
        print("  %-10s %3d  %s" % (k, v, WHO_LABEL.get(k, "")))
    print("unmapped: %d" % len(unmapped))
    for u in unmapped[:25]:
        print("    " + u)
    print("wrote %s (%d bytes)" % (args.out, os.path.getsize(args.out)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
