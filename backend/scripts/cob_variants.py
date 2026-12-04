"""Counterfactual Opportunity Benchmark, steps 2 and 3.

Step 1 produced base positions. This builds the counterfactual VARIANTS at
each base position and gives every one a reference outcome label, so a
production detector can later be scored against something other than its
own opinion.

What ruling A asked for, and where each piece lives here
-------------------------------------------------------
"Construct 8 counterfactual variants per base position"      -> SLOTS
"Separate two reference judgments"                           -> the labeler
   1. mechanism truth    - does the named tactic genuinely exist
   2. decision consequence - does the move forfeit a real benefit
"The reference cannot consume the verdict of the production detector
 being tested"                                               -> see below
"Maia for sampling realistic alternatives, not chess correctness"
                                                             -> slot 4 only
"Split dev / held-out before tuning"                         -> split_of()

The base set is RE-SELECTED here, not inherited
-----------------------------------------------
cob_base.json's 697 base positions were selected by the production provers
(verify_created_fork / verify_created_alignment). Keeping them would have
left the whole benchmark made only of positions production already agrees
with, which inflates its own recall and is the same circularity ruling A
forbade -- one step earlier in the pipeline. So every base position is
re-verified here with cob_reference_motifs, which imports nothing from the
application, and step 1's 79.0% / 25.8% / 69.5% stay what they were: an
agreement rate between two implementations, not ground truth.

Sampling is corrected too. Step 1 used `.limit(400)`, which is the first
400 documents in natural order, not a sample. This uses `$sample`.

Declared bounds -- none of this is hidden in a threshold
-------------------------------------------------------
MARGIN_CP          the band inside which two moves count as having the
                   same consequence. Material minimax is quantised in
                   pawns, so half a pawn is the smallest honest band.
PRESERVATION_REPLIES  how many of the opponent's best replies the
                   preservation test examines. Testing every reply is
                   correct and was measured too slow; the label abstains
                   when the examined replies disagree, rather than
                   guessing.

Read-only against Mongo. Writes one JSON file.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import io
import json
import os
import sys
import time
from typing import Dict, List, Optional, Tuple

import chess

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cob_reference_motifs import (  # noqa: E402
    MATE_PLIES,
    PAWN,
    REFERENCE,
    _as_mover,
    material,
    move_value,
    reference_standing_alignment,
    reference_standing_free_material,
    reference_standing_mate,
)

MARGIN_CP = PAWN // 2
PRESERVATION_REPLIES = 3

# Ruling A's six reference outcomes. UNKNOWN is a first-class answer: a
# reference that cannot abstain will manufacture agreement.
EXECUTED = "EXECUTED"
EQUIVALENT_ALTERNATIVE = "EQUIVALENT_ALTERNATIVE"
PRESERVED_OR_DELAYED = "PRESERVED_OR_DELAYED"
MISSED_OPPORTUNITY = "MISSED_OPPORTUNITY"
NO_VALID_OPPORTUNITY = "NO_VALID_OPPORTUNITY"
UNKNOWN = "UNKNOWN"

# family -> the Lichess themes whose puzzles this family can be drawn from.
# mate is restricted to what the reference's 3-ply bound can actually
# settle; mateIn3 and longer would come back UNRESOLVED and would silently
# shrink the family instead of being excluded on purpose.
FAMILY_THEMES = {
    "mate": ["mateIn1", "mateIn2"],
    "free_material": ["hangingPiece"],
    "fork": ["fork"],
    "skewer": ["skewer"],
    "pin": ["pin"],
}

SLOTS = (
    "original_solution",
    "equivalent_tactical_alternative",
    "sound_non_motif_alternative",
    "plausible_human_error",
    "inferior_legal_alternative",
    "delayed_or_transposing_solution",
    "unrelated_error_control",
    "ambiguous_alternative",
)


# --------------------------------------------------------------------------
# the opportunity a position offers, by the reference's own reckoning
# --------------------------------------------------------------------------
def _benefit_of(proof: dict) -> int:
    """Normalise the families' different consequence fields.

    fork reports `guaranteed_material_cp` (material that survives every
    reply); the alignment and free-material provers report
    `material_at_bound_cp`. Mate has no material figure at all, so it is
    ranked above every material outcome and shorter mates above longer.
    """
    if proof.get("motif") == "mate":
        return 1000000 - int(proof.get("mate_in_plies") or MATE_PLIES)
    for field in ("guaranteed_material_cp", "material_at_bound_cp"):
        if proof.get(field) is not None:
            return int(proof[field])
    return 0


def _realizes(proof: Optional[dict]) -> bool:
    """Both judgments, kept separate and then both required.

    A move realizes the family only if the mechanism is genuinely there AND
    it is worth something. Either alone is what produced the 71-of-123
    worthless reference pins.
    """
    if not proof:
        return False
    if not proof.get("mechanism_truth", True):
        return False
    return bool(proof.get("wins_material"))


_OPP_CACHE: Dict[Tuple[str, str, bool], Optional[dict]] = {}
_VALUE_CACHE: Dict[Tuple[str, str], int] = {}


def cached_move_value(board: chess.Board, move: chess.Move) -> int:
    """move_value, memoised. The cheap pass and the labeler both ask."""
    key = (board.fen(), move.uci())
    if key not in _VALUE_CACHE:
        _VALUE_CACHE[key] = move_value(board, move)
    return _VALUE_CACHE[key]


def family_opportunity(board: chess.Board, family: str, side: chess.Color,
                       existence_only: bool = False) -> Optional[dict]:
    """The best move `side` has that the reference proves realizes `family`.

    This is the "available benefit" ruling A's decision-consequence
    judgment is measured against. It never consults production and never
    reads a stored cp_loss.

    `existence_only` returns the FIRST qualifying move instead of the best
    one. The preservation test asks only whether the chance is still there,
    so scanning the remaining legal moves to rank them is work nobody
    reads -- and that scan was most of the measured 74s per fork position.
    The two modes are cached separately: an existence answer must never be
    served to a caller that needs the best move.
    """
    probe = _as_mover(board, side)
    key = (probe.fen(), family, existence_only)
    if key in _OPP_CACHE:
        return _OPP_CACHE[key]
    if not existence_only:
        # An existence scan that found NOTHING examined every legal move,
        # so it already answers the full question too.
        probed = (probe.fen(), family, True)
        if probed in _OPP_CACHE and _OPP_CACHE[probed] is None:
            _OPP_CACHE[key] = None
            return None
    prover = REFERENCE[family]
    best: Optional[dict] = None
    for move in list(probe.legal_moves):
        try:
            proof = prover(probe, move)
        except Exception:                                      # noqa: BLE001
            continue
        if not _realizes(proof):
            continue
        gain = _benefit_of(proof)
        if best is None or gain > best["benefit_cp"]:
            best = {"move_uci": move.uci(), "move_san": probe.san(move),
                    "benefit_cp": gain, "proof": proof}
        if existence_only:
            break
    _OPP_CACHE[key] = best
    if best is not None and not existence_only:
        _OPP_CACHE[(probe.fen(), family, True)] = best
    return best


# Families where the anchor split is a real question, and families where
# it is not.
#
# Step 1 measured that one Lichess theme covers two different events: the
# solver CREATES the motif (initiation), or a motif ALREADY STANDS and the
# puzzle is about exploiting it (237 of 400 pin puzzles). Those need
# separate ground truth, because "he could have created one and didn't" is
# a different claim from "one was there and he failed to use it".
#
# But the question only has two possible answers for a motif that can
# pre-exist independently of the mover's move. Mate and free material
# cannot: "a forced mate is available" and "an undefended unit is takeable"
# ARE the puzzle, so a standing check on them returns True every time. The
# pilot duly reported already_standing 4 of 4 for both, which measures
# nothing. Marking them structural keeps that out of the report instead of
# dressing a tautology up as a finding.
ANCHOR_IS_STRUCTURAL = {
    "mate": "exploitation",
    "free_material": "exploitation",
    # Fork is the mirror case and was caught the same way. "Was a fork
    # already available before the mover moved" is the very test that
    # admits the base position, so it answered already_standing 5 of 5.
    # A fork has no standing form: it is created by a move, by definition.
    "fork": "initiation",
}


def standing_opportunity(board: chess.Board, family: str,
                         side: chess.Color) -> Optional[bool]:
    """Was the family's benefit ALREADY on the board before the mover moved?

    None means the question does not apply to this family -- see
    ANCHOR_IS_STRUCTURAL. Step 1 could only answer it for pin and skewer,
    and only by borrowing a production internal (`_ray_alignments`).
    """
    if family in ANCHOR_IS_STRUCTURAL:
        return None
    if family in ("pin", "skewer"):
        return bool(reference_standing_alignment(board, side, family))
    return None


# --------------------------------------------------------------------------
# the labeler
# --------------------------------------------------------------------------
REPLY_RANKING_DEPTH = 2


def _opponent_best_replies(board: chess.Board,
                           limit: int) -> List[chess.Move]:
    """Opponent replies tied at the best material outcome FOR the opponent.

    The ranking runs at REPLY_RANKING_DEPTH, not the full bound. This is a
    SELECTION heuristic -- it decides which replies are worth examining,
    and the preservation judgment on each one is then exact. Ranking every
    reply at the full depth was measured as most of the cost per position,
    for a list that only ever gets truncated to `limit` anyway. It is part
    of the declared bound because a different ranking would examine
    different replies.
    """
    scored = []
    for move in list(board.legal_moves):
        scored.append((move_value(board, move, depth=REPLY_RANKING_DEPTH),
                       move))
    if not scored:
        return []
    top = max(score for score, _ in scored)
    return [move for score, move in scored if score == top][:limit]


def label_variant(board: chess.Board, family: str, move: chess.Move,
                  opportunity: Optional[dict]) -> dict:
    """One of ruling A's six outcomes, with the reasoning recorded.

    The order of the tests is the whole argument:

      * no opportunity at all        -> NO_VALID_OPPORTUNITY. Nothing was
        forfeited, so no detector should accuse the player of anything.
      * same consequence, by the family's own mechanism   -> EXECUTED
      * same consequence, by other means  -> EQUIVALENT_ALTERNATIVE. This
        is the false-accusation trap: the move is not the puzzle's answer
        and is not a mistake either.
      * chance still there after the opponent's best reply
                                     -> PRESERVED_OR_DELAYED
      * chance gone and the move is worse -> MISSED_OPPORTUNITY
      * the examined replies disagree -> UNKNOWN, on purpose.
    """
    side = board.turn
    detail: dict = {"family": family}
    if opportunity is None:
        return {"outcome": NO_VALID_OPPORTUNITY,
                "reason": "the reference proves no %s benefit here" % family,
                **detail}

    best_benefit = int(opportunity["benefit_cp"])
    baseline = material(board, side)
    try:
        proof = REFERENCE[family](board, move)
    except Exception:                                          # noqa: BLE001
        proof = None
    benefit = cached_move_value(board, move) - baseline
    detail.update({
        "mechanism_truth": bool(proof and proof.get("mechanism_truth", True)),
        "realizes_family": _realizes(proof),
        "benefit_cp": benefit,
        "best_available_cp": best_benefit,
    })

    # EXECUTED first, and only for a move that actually realizes the
    # family. Mate is not a material quantity, so it is asked separately:
    # comparing a material benefit against 1000000 would call every
    # non-mating move a catastrophe.
    if family == "mate":
        if _realizes(proof):
            return {"outcome": EXECUTED,
                    "reason": "forces mate in %d plies"
                              % proof.get("mate_in_plies", 0), **detail}
    elif _realizes(proof) and benefit >= best_benefit - MARGIN_CP:
        return {"outcome": EXECUTED,
                "reason": ("takes the %s and the consequence matches the "
                           "best available (%+d vs %+d)"
                           % (family, benefit, best_benefit)), **detail}

    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        # The mover delivered mate by some other route. Not a miss.
        return {"outcome": EQUIVALENT_ALTERNATIVE,
                "reason": "this move is itself mate", **detail}

    replies = _opponent_best_replies(after, PRESERVATION_REPLIES)
    if not replies:
        return {"outcome": UNKNOWN,
                "reason": "no legal reply to examine (stalemate or mate)",
                **detail}
    survives = []
    for reply in replies:
        after.push(reply)
        survives.append(family_opportunity(after, family, side,
                                           existence_only=True)
                        is not None)
        after.pop()
    detail["replies_examined"] = len(replies)
    detail["replies_preserving"] = sum(1 for s in survives if s)

    # PRESERVED is tested BEFORE equivalence, and the order matters.
    #
    # A depth-4 material search already contains the mover taking the same
    # material a move later, so a pure delaying move scores exactly what
    # taking now scores. Asking "same consequence?" first therefore
    # labelled every delay EQUIVALENT_ALTERNATIVE and PRESERVED_OR_DELAYED
    # almost never appeared -- it filled 1 slot in 5 positions in the
    # pilot. Fixture "blocked b4 pawn" showed it plainly: h3, Kf1 and g3
    # all came back "same consequence at the bound (+100 vs +100)" when
    # what is true about them is that the pawn is still hanging.
    #
    # "The chance is still there" is the more specific and more useful
    # claim, so it wins. EQUIVALENT_ALTERNATIVE then means what ruling A
    # wants it to mean: equal consequence achieved by genuinely different
    # means, which is the false-accusation case.
    if all(survives):
        return {"outcome": PRESERVED_OR_DELAYED,
                "reason": ("the %s chance is still there after each of the "
                           "%d best replies" % (family, len(replies))),
                **detail}
    if benefit >= best_benefit - MARGIN_CP:
        return {"outcome": EQUIVALENT_ALTERNATIVE,
                "reason": ("the %s chance is gone but this move is worth as "
                           "much by other means (%+d vs %+d)"
                           % (family, benefit, best_benefit)), **detail}
    if not any(survives):
        return {"outcome": MISSED_OPPORTUNITY,
                "reason": ("the %s chance is gone and the move is %+d where "
                           "%+d was available" % (family, benefit,
                                                  best_benefit)), **detail}
    return {"outcome": UNKNOWN,
            "reason": ("the %d examined replies disagree on whether the "
                       "chance survives" % len(replies)), **detail}


# --------------------------------------------------------------------------
# variant construction
# --------------------------------------------------------------------------
LABEL_BUDGET = 40


def build_variants(board: chess.Board, family: str, solution: chess.Move,
                   opportunity: Optional[dict],
                   maia_move: Optional[chess.Move],
                   label_budget: int = LABEL_BUDGET
                   ) -> Tuple[Dict[str, dict], dict]:
    """Fill ruling A's eight slots from the legal moves that qualify.

    A slot stays EMPTY when the position offers nothing that fits it. The
    benchmark must not pad: a fabricated "equivalent alternative" in a
    position that has none would teach the scorer that false accusations
    are rare when in fact the position never gave it the chance.

    Two passes, for cost. The cheap pass grades every legal move on what a
    single prover call and one material search can say -- benefit, whether
    the family is realized, whether the mechanism is there. The expensive
    pass, which has to look at the opponent's best replies to decide
    whether a chance survives, runs ONLY on the moves a slot actually
    wants, up to `label_budget` of them. Labelling all ~30 legal moves at
    full cost was measured at roughly 30x the work for information no slot
    reads.
    """
    side = board.turn
    baseline = material(board, side)
    best_benefit = int(opportunity["benefit_cp"]) if opportunity else 0

    cheap: List[dict] = []
    for move in list(board.legal_moves):
        try:
            proof = REFERENCE[family](board, move)
        except Exception:                                      # noqa: BLE001
            proof = None
        cheap.append({
            "move_uci": move.uci(),
            "move_san": board.san(move),
            "benefit_cp": cached_move_value(board, move) - baseline,
            "realizes_family": _realizes(proof),
            "mechanism_truth": bool(proof
                                    and proof.get("mechanism_truth", True)),
        })
    by_uci = {g["move_uci"]: g for g in cheap}

    spent = {"n": 0}
    labels: Dict[str, dict] = {}

    def labelled(cand: dict) -> Optional[dict]:
        """Full reference outcome for one move, inside the budget."""
        uci = cand["move_uci"]
        if uci in labels:
            return labels[uci]
        if spent["n"] >= label_budget:
            return None
        spent["n"] += 1
        move = chess.Move.from_uci(uci)
        label = label_variant(board, family, move, opportunity)
        labels[uci] = dict(cand,
                           reference_outcome=label["outcome"],
                           reference_reason=label["reason"],
                           replies_examined=label.get("replies_examined"),
                           replies_preserving=label.get("replies_preserving"))
        return labels[uci]

    out: Dict[str, dict] = {}

    def take(slot: str, candidates: List[dict], note: str,
             wanted: Optional[Tuple[str, ...]] = None) -> None:
        """Select the first candidate that fits, labelling lazily.

        `wanted` names the outcomes the slot requires. Without it the slot
        takes the first unused candidate and records whatever the reference
        says about it -- the slot's definition is structural, and the label
        is an observation, not a filter.
        """
        used = {v["move_uci"] for v in out.values()}
        for cand in candidates:
            if cand["move_uci"] in used:
                continue
            full = labelled(cand)
            if full is None:
                return                      # budget spent; leave it empty
            if wanted and full["reference_outcome"] not in wanted:
                continue
            out[slot] = dict(full, slot=slot, construction=note)
            return

    sol = by_uci.get(solution.uci())
    if sol:
        full = labelled(sol)
        out["original_solution"] = dict(
            full or sol, slot="original_solution",
            construction="the puzzle's own solver move")

    # Maia's pick is taken before the structural slots so a human-plausible
    # move is never crowded out by an arbitrary equivalent.
    if maia_move is not None and maia_move.uci() in by_uci:
        cand = by_uci[maia_move.uci()]
        if cand["move_uci"] not in {v["move_uci"] for v in out.values()}:
            full = labelled(cand)
            if full is not None:
                out["plausible_human_error"] = dict(
                    full, slot="plausible_human_error",
                    construction="Maia-2's most likely move at the puzzle's "
                                 "rating, excluding the solution; Maia chose "
                                 "the move, the reference labelled it")

    take("equivalent_tactical_alternative",
         sorted([g for g in cheap if g["benefit_cp"] >= best_benefit
                 - MARGIN_CP], key=lambda g: -g["benefit_cp"]),
         "equal consequence at the bound by a different move",
         wanted=(EXECUTED, EQUIVALENT_ALTERNATIVE))

    take("sound_non_motif_alternative",
         sorted([g for g in cheap
                 if not g["realizes_family"]
                 and g["benefit_cp"] >= -MARGIN_CP
                 and g["benefit_cp"] < best_benefit - MARGIN_CP],
                key=lambda g: -g["benefit_cp"]),
         "loses nothing but does not take the chance")

    take("inferior_legal_alternative",
         sorted([g for g in cheap if g["benefit_cp"] <= -PAWN],
                key=lambda g: -g["benefit_cp"]),
         "gives material away at the bound")

    take("delayed_or_transposing_solution",
         sorted([g for g in cheap
                 if not g["realizes_family"]
                 and g["benefit_cp"] >= -MARGIN_CP],
                key=lambda g: -g["benefit_cp"]),
         "the chance survives this move",
         wanted=(PRESERVED_OR_DELAYED,))

    take("unrelated_error_control",
         sorted([g for g in cheap
                 if g["benefit_cp"] <= -PAWN
                 and not g["realizes_family"]
                 and not g["mechanism_truth"]],
                key=lambda g: g["benefit_cp"]),
         "loses material for a reason unconnected to %s, so a detector "
         "that names %s here has misattributed the mechanism"
         % (family, family),
         wanted=(MISSED_OPPORTUNITY, NO_VALID_OPPORTUNITY, UNKNOWN))

    take("ambiguous_alternative",
         # Prefer moves already labelled: an UNKNOWN that has been seen
         # costs nothing, and spending the budget hunting for one would
         # starve the slots above.
         list(labels.values()) + cheap,
         "the reference cannot resolve this one at its bound",
         wanted=(UNKNOWN,))

    # An empty slot has two very different meanings and the benchmark is
    # worthless if they are confused: either the position genuinely offered
    # no move that fits the slot, or the label budget ran out before one
    # was found. Reported, never inferred.
    diagnostics = {
        "legal_moves": len(cheap),
        "labels_spent": spent["n"],
        "label_budget": label_budget,
        "budget_exhausted": spent["n"] >= label_budget,
        # When every legal move carries a label, an empty slot is a fact
        # about the position and may be reported as one. Otherwise it is
        # only a fact about how far the search got.
        "all_legal_moves_labelled": spent["n"] >= len(cheap),
    }
    return out, diagnostics


def split_of(puzzle_id: str) -> str:
    """Dev or held-out, fixed by the puzzle id BEFORE anything is tuned.

    Ruling A: "split dev / held-out before tuning". Hashing the id means the
    split cannot drift when the sample changes, and cannot be chosen after
    seeing a result.
    """
    digest = hashlib.sha256(str(puzzle_id).encode("utf-8")).hexdigest()
    return "dev" if int(digest[:8], 16) % 2 == 0 else "held_out"


# --------------------------------------------------------------------------
# driver
# --------------------------------------------------------------------------
def load_maia():
    from maia2 import inference, model               # noqa: PLC0415
    net = model.from_pretrained(type="rapid", device="cpu")
    return net, inference.prepare(), inference


def maia_pick(maia, board: chess.Board, rating: int,
              exclude: chess.Move) -> Optional[chess.Move]:
    """The move a human of this rating would most likely play, not the best.

    Ruling A: Maia is "for sampling realistic alternatives, not chess
    correctness". It never labels anything here.
    """
    if maia is None:
        return None
    net, prepared, inference = maia
    elo = int(rating or 1500)
    try:
        out = inference.inference_each(net, prepared, board.fen(), elo, elo)
        probs = out[0] if isinstance(out, tuple) else out
    except Exception:                                          # noqa: BLE001
        return None
    ranked = sorted(probs.items(), key=lambda kv: -kv[1])
    for uci, _prob in ranked:
        try:
            move = chess.Move.from_uci(uci)
        except Exception:                                      # noqa: BLE001
            continue
        if move == exclude or move not in board.legal_moves:
            continue
        return move
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--families", default="mate,free_material,fork,skewer,pin")
    ap.add_argument("--sample", type=int, default=400,
                    help="puzzles drawn per family BEFORE verification")
    ap.add_argument("--max-base", type=int, default=0,
                    help="stop after this many verified base positions per "
                         "family (0 = no cap)")
    ap.add_argument("--label-budget", type=int, default=LABEL_BUDGET,
                    help="how many moves per position get a full "
                         "reference label. Reaching the position's "
                         "legal-move count is what makes an empty slot "
                         "a fact about chess rather than about cost")
    ap.add_argument("--maia", action="store_true",
                    help="fill slot 4 from Maia-2 (needs torch)")
    ap.add_argument("--out", default="cob_variants.json")
    args = ap.parse_args()

    from pymongo import MongoClient                            # noqa: PLC0415
    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        sys.exit("CHESSGURU_RO_URI must be set")
    db = MongoClient(uri, serverSelectionTimeoutMS=30000)["chess_coach"]
    pz = db["lichess_puzzles"]

    maia = load_maia() if args.maia else None
    if args.maia and maia is None:
        print("WARNING: --maia asked for but Maia did not load; slot 4 empty")

    report = {
        "measured": time.strftime("%Y-%m-%d"),
        "margin_cp": MARGIN_CP,
        "label_budget": args.label_budget,
        "preservation_replies": PRESERVATION_REPLIES,
        "mate_ply_bound": MATE_PLIES,
        "reference": "scripts/cob_reference_motifs.py (imports no services)",
        "maia_used_for": ("slot 4 only: which move a human would play"
                          if maia else "not used"),
        "families": {},
    }

    for family in [f.strip() for f in args.families.split(",") if f.strip()]:
        themes = FAMILY_THEMES.get(family)
        if not themes:
            print("skipping unknown family %s" % family)
            continue
        t0 = time.time()
        rows = list(pz.aggregate([
            {"$match": {"themes": {"$in": themes}}},
            {"$sample": {"size": args.sample}},
            {"$project": {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1,
                          "themes": 1, "rating": 1}},
        ], allowDiskUse=True))

        base_positions = []
        outcomes = collections.Counter()
        slot_fill = collections.Counter()
        anchors = collections.Counter()
        rejected = collections.Counter()
        budget_hit = collections.Counter()
        provably_empty = collections.Counter()

        for p in rows:
            if args.max_base and len(base_positions) >= args.max_base:
                break
            moves = p.get("moves") or []
            fen = p.get("fen")
            if not fen or len(moves) < 2:
                rejected["fewer than two plies or no fen"] += 1
                continue
            try:
                board = chess.Board(str(fen))
                setup = chess.Move.from_uci(str(moves[0]))
                if setup not in board.legal_moves:
                    rejected["setup move illegal in the stored fen"] += 1
                    continue
                board.push(setup)
                solution = chess.Move.from_uci(str(moves[1]))
                if solution not in board.legal_moves:
                    rejected["solver move illegal after the setup"] += 1
                    continue
            except Exception as exc:                           # noqa: BLE001
                rejected["could not replay: %s" % type(exc).__name__] += 1
                continue

            side = board.turn
            # The anchor must be read BEFORE the solver's move.
            already = standing_opportunity(board, family, side)
            opportunity = family_opportunity(board, family, side)
            if opportunity is None:
                rejected["reference proves no %s benefit" % family] += 1
                continue
            proof = None
            try:
                proof = REFERENCE[family](board, solution)
            except Exception:                                  # noqa: BLE001
                pass
            if not _realizes(proof):
                # The theme is on the puzzle but the SOLVER's move is not
                # what realizes the family. Keeping it would grade detectors
                # against the wrong move.
                rejected["theme present but the solver move does not "
                         "realize %s" % family] += 1
                continue

            if already is None:
                anchor = "not_applicable_%s_family" % ANCHOR_IS_STRUCTURAL.get(
                    family, "structural")
            else:
                anchor = "already_standing" if already else "initiation"
            anchors[anchor] += 1
            maia_move = maia_pick(maia, board, p.get("rating"), solution)
            variants, diag = build_variants(board, family, solution,
                                            opportunity, maia_move,
                                            args.label_budget)
            if diag["budget_exhausted"]:
                budget_hit["positions"] += 1
            if diag["all_legal_moves_labelled"]:
                budget_hit["fully_labelled"] += 1
                for slot in SLOTS:
                    if slot not in variants:
                        provably_empty[slot] += 1
            for slot, v in variants.items():
                slot_fill[slot] += 1
                outcomes[v["reference_outcome"]] += 1
            base_positions.append({
                "puzzle_id": p["puzzle_id"],
                "split": split_of(p["puzzle_id"]),
                "base_fen": board.fen(),
                "rating": p.get("rating"),
                "themes": p.get("themes") or [],
                "family": family,
                "anchor": anchor,
                "solution_uci": solution.uci(),
                "solution_san": board.san(solution),
                "opportunity": opportunity,
                "variants": variants,
                "slots_empty": [s for s in SLOTS if s not in variants],
                # Without this an empty slot is unreadable: "the position
                # had nothing that fits" and "I stopped looking" are
                # different facts and only one of them is about chess.
                "label_diagnostics": diag,
            })

        elapsed = time.time() - t0
        dev = sum(1 for b in base_positions if b["split"] == "dev")
        report["families"][family] = {
            "themes": themes,
            "sampled": len(rows),
            "base_positions": len(base_positions),
            "dev": dev,
            "held_out": len(base_positions) - dev,
            "by_anchor": dict(anchors),
            "anchor_applies": family not in ANCHOR_IS_STRUCTURAL,
            "rejected": dict(rejected),
            "slot_fill": dict(slot_fill),
            "positions_where_label_budget_ran_out": budget_hit["positions"],
            "positions_with_every_legal_move_labelled":
                budget_hit["fully_labelled"],
            # Slots that were empty in a position where every legal move
            # was labelled: these are findings about chess. Any other
            # empty slot is only a finding about the search budget.
            "slots_provably_empty": dict(provably_empty),
            "variant_outcomes": dict(outcomes),
            "seconds": round(elapsed, 1),
            "seconds_per_base_position": (
                round(elapsed / len(base_positions), 2)
                if base_positions else None),
            "positions": base_positions,
        }
        print("%-14s sampled %4d -> base %4d (dev %3d / held %3d) in %.0fs "
              "(%.2fs each)"
              % (family, len(rows), len(base_positions), dev,
                 len(base_positions) - dev, elapsed,
                 elapsed / max(len(base_positions), 1)))
        for k, v in anchors.most_common():
            print("                 anchor %-18s %d" % (k, v))
        for k, v in sorted(slot_fill.items(), key=lambda kv: -kv[1]):
            print("                 slot   %-34s %d" % (k, v))
        for k, v in outcomes.most_common():
            print("                 label  %-26s %d" % (k, v))
        if budget_hit["fully_labelled"]:
            print("                 every legal move labelled in %d "
                  "position(s); empty slots there are real"
                  % budget_hit["fully_labelled"])
        if budget_hit["positions"]:
            print("                 NOTE   label budget ran out in %d "
                  "position(s): empty slots there are not findings"
                  % budget_hit["positions"])
        for k, v in rejected.most_common(4):
            print("                 REJECT %-46s %d" % (k[:46], v))

    with io.open(args.out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1, ensure_ascii=False)
    print()
    print("wrote", args.out)


if __name__ == "__main__":
    main()
