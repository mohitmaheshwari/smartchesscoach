"""Negatives and adversarial cases for gap:king_safety:allowed_mate_exact.

Why this script exists
----------------------
On 2026-12-04 the replay harness was fixed (see
tests/test_replay_harness_matches_serving_path.py) and `allowed_mate` went from
27 reviewed fires to 52 -- the 25 recovered were 25 of 25 white-player games,
hidden by a colour argument passed as None. That clears three of the five
Caption-grade conditions in docs/detector_quality_threshold_lock_2026_08_27.md:

    reviewed semantic precision >= 95%      52/52 = 100.0%     PASS
    Wilson 95% lower bound >= 85%           93.1%              PASS
    at least 50 reviewed fires              52                 PASS
    at least 20 true negative cases         -- this script
    zero critical false claims, adversarial -- this script

The two remaining conditions are the ones this builds. The lock permits
board-adjudicated negatives (`simple_hang` and `discovered_attack` were both
promoted that way) as a supplement to the human precision figure, never as a
substitute for it, and this packet is labelled accordingly.

What makes them adjudicable without an engine
---------------------------------------------
Every clause of the detector's claim is a board fact:

  1. the stored evaluation after the move is a mate score against the player;
  2. it was NOT one before the move; and
  3. replaying `pv_after_played` from `fen_after` reaches a real
     `board.is_checkmate()` inside 7 plies.

So a correct abstention can be proven rather than asserted. The strongest
negative stratum here does not even use clause 1: it replays the engine's OWN
best move's line and asks whether THAT also gets mated. If it does, the mate
was not caused by the move the player chose, and "you allowed mate" would be
false however bad the move was. That is the 66.5% `already_lost` population
the detector's docstring exists to refuse, re-proved from the board instead of
from an evaluation sentinel.

Usage
-----
    CHESSGURU_RO_URI=... python scripts/build_allowed_mate_caption_promotion_packet.py

Reads `game_analyses` and `games`. Writes the packet JSON. No prod writes.
The connection string is read from the environment and never stored.
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

import chess
from pymongo import MongoClient

from services.allowed_mate_detector import (
    MATE_SENTINEL_CP,
    MAX_PLIES_TO_MATE,
    _plies_to_mate,
    _user_pov,
    detect_allowed_mate,
    render_claim,
)

OUT = BACKEND_DIR / "data" / "detector_gold" / "allowed_mate_caption_promotion_v1.json"

#: The lock's Caption-grade minimum. Quotas are per stratum so a single easy
#: population cannot carry the whole negative set.
NEGATIVE_BAR = 20
#: Above the bar on purpose. 20 exactly means one disputed case fails the
#: packet, and two of the three strata filling means the third is unexamined.
QUOTA_PER_STRATUM = 15
#: The `already_lost` stratum needs `pv_after_best`, which is present on only
#: 59 of 3,477 already-mate-score user moves (1.7%, measured 2026-12-04). So
#: the scan has to run long for that one even though the other two fill almost
#: at once, and the loop must not stop just because they have.
SCAN_LIMIT = 14000


# --------------------------------------------------------------- adversarial
#
# Hand-built near-threshold cases. Each one is a position where a fire would
# be a CRITICAL false claim -- telling a player they walked into a mate that
# the board does not contain, or that was not theirs to avoid. Every case
# asserts abstention except the two controls, which must fire: a packet of
# nothing but abstentions is also passed by a detector that never speaks.
#
# The two mate-in-one lines are the shortest legal ones there are:
#   white mated : 1. f3 e5 2. g4 Qh4#
#   black mated : 1. e4 g5 2. d4 f5 3. Qh5#
_WHITE_MATED = {
    "fen_before": "rnbqkbnr/pppp1ppp/8/4p3/8/5P2/PPPPP1PP/RNBQKBNR w KQkq - 0 2",
    "fen_after": "rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2",
    "move": "g4", "move_uci": "g2g4", "move_number": 2,
    "eval_before": 20, "eval_after": -9000, "pv_after_played": ["Qh4#"],
}
_BLACK_MATED = {
    "fen_before": "rnbqkbnr/pppppp1p/8/6p1/3PP3/8/PPP2PPP/RNBQKBNR b KQkq d3 0 2",
    "fen_after": "rnbqkbnr/ppppp2p/8/5pp1/3PP3/8/PPP2PPP/RNBQKBNR w KQkq f6 0 3",
    "move": "f5", "move_uci": "f7f5", "move_number": 3,
    "eval_before": -20, "eval_after": 9000, "pv_after_played": ["Qh5#"],
}


def _case(name: str, colour: str, must_fire: bool, why: str,
          base: Optional[Dict[str, Any]] = None, **patch) -> Dict[str, Any]:
    """One case. `colour` is what the detector is TOLD; `base` is the position.

    Those are deliberately separable: the bug this packet exists to guard
    against was the detector being told the wrong colour for a real position,
    so a case must be able to pair a white-mated board with "black". The first
    draft of this helper derived the board FROM the colour, which made that
    exact case impossible to express -- it silently became the black control
    and then failed for the right reason with the wrong explanation.
    """
    if base is None:
        base = _WHITE_MATED if colour == "white" else _BLACK_MATED
    move = dict(base)
    move.update(patch)
    return {"case": name, "user_color": colour, "must_fire": must_fire,
            "why_critical": why, "move": move}


def adversarial_cases() -> List[Dict[str, Any]]:
    cases: List[Dict[str, Any]] = [
        # --- the controls. If these stop firing the packet is vacuous.
        _case("control_white_mated_in_one", "white", True,
              "A real mate in one must still be named, or the packet proves "
              "only that a silent detector is safe."),
        _case("control_black_mated_in_one", "black", True,
              "Same control for the other side; _user_pov flips on colour and "
              "a white-only fix would pass the white control alone."),

        # --- the sign class. This is the one that actually bit: a colour
        # argument of None negated every white player's evaluation.
        _case("sign_white_game_read_with_the_wrong_colour", "black", False,
              "The WHITE-mated position judged as if the player were black. "
              "Firing here means the detector would tell the WINNER that they "
              "walked into mate -- the worst false claim it can make, and the "
              "shape of the 2026-12-04 harness bug.",
              base=_WHITE_MATED),
        _case("sign_opponent_is_the_one_mated", "white", False,
              "The player delivered mate; the stored eval favours them. "
              "Firing would congratulate a player by accusing them.",
              eval_before=20, eval_after=9000),

        # --- clause 2: the mate was already forced before the move.
        _case("already_lost_before_the_move", "white", False,
              "Two thirds of evaluation-sentinel candidates are already in the "
              "net. 'You allowed mate' is false when mate was forced before "
              "they touched a piece.",
              eval_before=-9000),
        _case("already_lost_exactly_at_the_sentinel", "white", False,
              "Boundary: eval_before == -3000 must count as already lost. An "
              "exclusive comparison here would claim the whole boundary class.",
              eval_before=-MATE_SENTINEL_CP),

        # --- clause 3: the line must actually reach checkmate.
        _case("line_ends_in_stalemate_not_mate", "white", False,
              "Stalemate is a draw. Calling it mate inverts the result the "
              "player is being taught about.",
              fen_after="7k/5Q2/6K1/8/8/8/8/8 b - - 0 1",
              pv_after_played=[], eval_after=-9000),
        # "Qh4" IS the mate here -- python-chess does not need the "#" to
        # report checkmate, so the first draft of this case was not truncated
        # at all and failed correctly. A line that genuinely stops short needs
        # a legal reply that does NOT mate.
        _case("line_is_truncated_before_mate", "white", False,
              "PVs run 4-6 moves, so 24.3% of genuine cases cannot be proven "
              "from storage. Those must stay UNKNOWN, not become claims.",
              pv_after_played=["Nc6"]),
        _case("line_has_an_illegal_move", "white", False,
              "A stored line that will not parse proves nothing. Firing on it "
              "would mean the proof step can be skipped.",
              pv_after_played=["Qh9#"]),
        _case("line_is_empty", "white", False,
              "No line, no proof.",
              pv_after_played=[]),

        # --- the ceiling.
        _case("mate_is_too_long_to_coach", "white", False,
              "'You allowed mate in fourteen' is true and not a lesson; the "
              "detector caps at 7 plies.",
              fen_after="8/8/8/8/8/5k2/6q1/7K w - - 0 1",
              pv_after_played=[], eval_after=-9000),

        # --- missing data must not default to a claim.
        _case("evaluation_after_is_missing", "white", False,
              "An absent evaluation must abstain, not be read as zero or as "
              "a mate score.",
              eval_after=None),
        _case("evaluation_after_just_short_of_the_sentinel", "white", False,
              "Boundary: -2999 is a material assessment, not a mate score.",
              eval_after=-(MATE_SENTINEL_CP - 1)),
    ]
    return cases


def _build_long_mate_line() -> Optional[List[str]]:
    """A legal forced sequence longer than the 7-ply ceiling, for the cap case.

    Built rather than hand-typed so it is certainly legal: walk a won K+Q
    endgame and take the line past the ceiling without reaching mate inside it.
    """
    board = chess.Board("8/8/8/8/8/5k2/6q1/7K w - - 0 1")
    line: List[str] = []
    for _ in range(MAX_PLIES_TO_MATE + 3):
        legal = list(board.legal_moves)
        if not legal:
            break
        # Prefer a non-mating move so the line runs long.
        chosen = None
        for mv in legal:
            probe = board.copy(stack=False)
            probe.push(mv)
            if not probe.is_checkmate() and not probe.is_stalemate():
                chosen = mv
                break
        if chosen is None:
            break
        line.append(board.san(chosen))
        board.push(chosen)
    return line or None


def run_adversarial() -> Dict[str, Any]:
    results = []
    critical_failures = 0
    long_line = _build_long_mate_line()
    for case in adversarial_cases():
        move = dict(case["move"])
        if case["case"] == "mate_is_too_long_to_coach" and long_line:
            move["pv_after_played"] = long_line
        if case["case"] == "line_ends_in_stalemate_not_mate":
            # A real stalemate: black to move, no legal move, not in check.
            move["fen_after"] = "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"
            move["pv_after_played"] = []
        fired = detect_allowed_mate(move, case["user_color"])
        ok = bool(fired) == bool(case["must_fire"])
        if not ok:
            critical_failures += 1
        results.append({
            "case": case["case"],
            "user_color": case["user_color"],
            "must_fire": case["must_fire"],
            "fired": bool(fired),
            "pass": ok,
            "why_critical": case["why_critical"],
            "claim_if_fired": render_claim(fired) if fired else None,
        })
    return {
        "cases": results,
        "total": len(results),
        "passed": sum(1 for r in results if r["pass"]),
        "critical_false_claims": critical_failures,
    }


# ------------------------------------------------------------------ negatives
def _best_line_also_mates(move: Dict[str, Any], colour: str) -> Optional[bool]:
    """Would the ENGINE'S own move have been mated too?

    True means the mate was not the player's to avoid, so abstaining is
    correct no matter how bad the move was. None means unknown, which is not
    evidence either way and is never counted as a negative.
    """
    fen_before = str(move.get("fen_before") or "")
    best = move.get("best_move")
    line = list(move.get("pv_after_best") or [])
    if not fen_before or not best or not line:
        return None
    try:
        board = chess.Board(fen_before)
    except Exception:
        return None
    # pv_after_best may or may not include the best move itself; try both.
    for include_best in (False, True):
        probe = board.copy(stack=False)
        seq = list(line)
        if include_best:
            try:
                probe.push(probe.parse_san(str(best)))
            except Exception:
                try:
                    probe.push(chess.Move.from_uci(str(best)))
                except Exception:
                    continue
        ok = True
        for san in seq:
            try:
                probe.push(probe.parse_san(str(san)))
            except Exception:
                ok = False
                break
            if probe.is_checkmate():
                # Mated with the engine's own move -> not caused by the player.
                return probe.turn == (chess.WHITE if colour == "white" else chess.BLACK)
        if ok:
            return False
    return None


def collect_negatives(db) -> Dict[str, Any]:
    """Correct abstentions from the corpus, board-adjudicated, stratified."""
    colours = {}
    for game in db["games"].find({}, {"_id": 0, "game_id": 1, "user_color": 1}):
        colours[game.get("game_id")] = game.get("user_color") or "white"

    strata: Dict[str, List[Dict[str, Any]]] = {
        "already_lost_best_move_also_mated": [],
        "mate_score_but_line_does_not_reach_mate": [],
        "costly_blunder_with_no_mate_anywhere_in_the_line": [],
    }
    scanned = 0
    cursor = db["game_analyses"].find(
        {"stockfish_analysis.move_evaluations.0": {"$exists": True}},
        {"_id": 0, "game_id": 1, "stockfish_analysis.move_evaluations": 1},
    )
    for analysis in cursor:
        scanned += 1
        if scanned > SCAN_LIMIT:
            break
        if all(len(v) >= QUOTA_PER_STRATUM for v in strata.values()):
            break
        gid = analysis.get("game_id")
        colour = colours.get(gid, "white")
        for move in (analysis.get("stockfish_analysis") or {}).get(
                "move_evaluations") or []:
            if move.get("is_opponent_move"):
                continue
            if detect_allowed_mate(move, colour) is not None:
                continue  # it fires here; not a negative
            after = _user_pov(move.get("eval_after"), colour)
            before = _user_pov(move.get("eval_before"), colour)
            line = list(move.get("pv_after_played") or [])
            row = {
                "game_id": gid, "move_number": move.get("move_number"),
                "user_color": colour, "played_san": move.get("move"),
                "fen_before": move.get("fen_before"),
                "fen_after": move.get("fen_after"),
                "eval_before": move.get("eval_before"),
                "eval_after": move.get("eval_after"),
                "cp_loss": move.get("cp_loss"),
                "pv_after_played": line[:8],
                "detector": "abstained",
            }

            # Stratum 1: mate was already forced -- proved on the board by
            # replaying the engine's own best line.
            if (after is not None and after <= -MATE_SENTINEL_CP
                    and before is not None and before <= -MATE_SENTINEL_CP):
                if len(strata["already_lost_best_move_also_mated"]) < QUOTA_PER_STRATUM:
                    verdict = _best_line_also_mates(move, colour)
                    if verdict is True:
                        row["adjudication"] = (
                            "The engine's own best move is also mated in the "
                            "stored line, so the mate was not caused by the "
                            "move played. Claiming it would be false.")
                        row["adjudicated_by"] = "board_replay_of_pv_after_best"
                        strata["already_lost_best_move_also_mated"].append(row)
                continue

            # Stratum 2: mate score, but the stored line does not prove mate.
            if after is not None and after <= -MATE_SENTINEL_CP:
                if len(strata["mate_score_but_line_does_not_reach_mate"]) < QUOTA_PER_STRATUM:
                    if line and _plies_to_mate(str(move.get("fen_after") or ""), line) is None:
                        row["adjudication"] = (
                            "The evaluation says mate but replaying the stored "
                            "continuation on a board never reaches checkmate, "
                            "so the claim is UNPROVEN here. Abstaining leaves "
                            "it unknown rather than denying it.")
                        row["adjudicated_by"] = "board_replay_of_pv_after_played"
                        strata["mate_score_but_line_does_not_reach_mate"].append(row)
                continue

            # Stratum 3: a genuinely costly move with no mate in sight. The
            # near-negative that matters: bad enough to be coached about,
            # and not a mate.
            cp = move.get("cp_loss")
            if (isinstance(cp, (int, float)) and not isinstance(cp, bool)
                    and cp >= 300 and line):
                if len(strata["costly_blunder_with_no_mate_anywhere_in_the_line"]) < QUOTA_PER_STRATUM:
                    if _plies_to_mate(str(move.get("fen_after") or ""), line) is None:
                        row["adjudication"] = (
                            "A %dcp blunder whose entire stored line contains "
                            "no checkmate for either side. The detector must "
                            "stay silent on bad moves that are not mates."
                            % int(cp))
                        row["adjudicated_by"] = "board_replay_of_pv_after_played"
                        strata["costly_blunder_with_no_mate_anywhere_in_the_line"].append(row)
                continue

    total = sum(len(v) for v in strata.values())
    return {
        "analyses_scanned": scanned,
        "strata": {k: {"n": len(v), "cases": v} for k, v in strata.items()},
        "total": total,
        "bar": NEGATIVE_BAR,
        "pass": total >= NEGATIVE_BAR,
        "strata_notes": {
            "already_lost_best_move_also_mated": (
                "EMPTY, and not for want of scanning -- 0 found across every "
                "analysis scanned. This stratum wanted to BOARD-PROVE that "
                "abstaining on an already-lost position is right, by replaying "
                "the engine's own best line and showing it is mated too. The "
                "proof needs `pv_after_best`, which is stored on 59 of 3,477 "
                "already-mate-score user moves (1.7%, measured 2026-12-04), "
                "and the surviving few are then cut short by the same 4-6 move "
                "PV truncation the detector's own docstring names. So the "
                "largest false-claim class the detector refuses -- 66.5% of "
                "evaluation-sentinel candidates -- is covered here only by the "
                "SYNTHETIC adversarial cases `already_lost_before_the_move` "
                "and `already_lost_exactly_at_the_sentinel`, never by a corpus "
                "negative. "
                "That refusal therefore rests on the stored evaluation "
                "sentinel, which the 2026-08-27 lock rejects as detector "
                "truth. It is tolerable ONLY because the sentinel is used to "
                "stay SILENT: a wrong sentinel here costs recall, and cannot "
                "produce a false claim. It would not be tolerable in the "
                "firing direction, and it must not be cited as evidence that "
                "the already-lost split is accurate."
            ),
        },
    }


def main() -> int:
    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        print("CHESSGURU_RO_URI is not set. The connection string is never "
              "stored in the repo; export it for this run only.")
        return 2

    print("adversarial packet ...")
    adversarial = run_adversarial()
    for row in adversarial["cases"]:
        flag = "ok  " if row["pass"] else "FAIL"
        print("  %s %-44s must_fire=%-5s fired=%s"
              % (flag, row["case"], row["must_fire"], row["fired"]))
    print("  %d/%d pass, critical false claims: %d"
          % (adversarial["passed"], adversarial["total"],
             adversarial["critical_false_claims"]))

    print("\nnegatives from the corpus ...")
    db = MongoClient(uri, serverSelectionTimeoutMS=30000)[
        os.environ.get("CG_DB", "chess_coach")]
    negatives = collect_negatives(db)
    for name, block in negatives["strata"].items():
        print("  %-52s %d" % (name, block["n"]))
    print("  total %d  bar %d  %s"
          % (negatives["total"], NEGATIVE_BAR,
             "PASS" if negatives["pass"] else "SHORT"))

    packet = {
        "quality_id": "gap:king_safety:allowed_mate_exact",
        "detector_queue_id": "allowed_mate",
        "built_at": "2026-12-04",
        "threshold_lock": "docs/detector_quality_threshold_lock_2026_08_27.md",
        "surface_sought": "caption",
        "what_this_packet_is_not": (
            "Board adjudication, not human semantic gold. It supplements the "
            "52-fire reviewed precision figure and does not substitute for "
            "it, exactly as the simple_hang and discovered_attack packets do."
        ),
        "reviewed_precision_source": (
            "scripts/replay_detector_rulings.py allowed_mate, run against prod "
            "2026-12-04 after the harness fix: 52 reviewed fires on claims the "
            "code still makes, 52 true, 0 false, 0 unsure, Wilson 95% lower "
            "bound 93.1%."
        ),
        "adversarial": adversarial,
        "negatives": negatives,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(packet, indent=2, default=str), encoding="utf-8")
    print("\nwrote %s" % OUT)

    ready = (adversarial["critical_false_claims"] == 0 and negatives["pass"])
    print("\nCaption conditions 4 and 5: %s" % ("PASS" if ready else "NOT MET"))
    print("This script changes no grade. detector_quality.py is edited by hand.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
