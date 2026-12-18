"""Canonical authorization for detector output.

Detector implementations and catalogs remain in their existing canonical
registries. This module stores only the right to influence a player-facing
surface. Unknown IDs deliberately fail closed to SHADOW.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import os
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

class QualityGrade(str, Enum):
    PLAN = "plan"
    CAPTION = "caption"
    SHADOW = "shadow"
    DISABLED = "disabled"


class QualitySurface(str, Enum):
    PLAN = "plan"
    CAPTION = "caption"
    MASTERY = "mastery"
    PROMPT = "prompt"
    DIAGNOSTIC = "diagnostic"


@dataclass(frozen=True)
class Authorization:
    grade: QualityGrade
    evidence_ref: str
    rationale: str
    limitations: Tuple[str, ...] = ()


_UNKNOWN = Authorization(
    grade=QualityGrade.SHADOW,
    evidence_ref="docs/detector_quality_threshold_lock_2026_08_27.md",
    rationale="No reviewed promotion packet; unknown IDs fail closed.",
    limitations=("Independent semantic precision and recall are not established.",),
)


_EXACT_ENDGAME_CURRICULUM = Authorization(
    grade=QualityGrade.SHADOW,
    evidence_ref=(
        "backend/data/corpus_snapshots/"
        "curriculum_endgame_tablebase_2026-08-29.json"
    ),
    rationale=(
        "The detector is derived from one exact publishable endgame lesson "
        "position, requires the already-stored best move, and reuses the "
        "independent tablebase or pinned-engine curriculum verifier."
    ),
    limitations=(
        "Exact canonical position only; it does not generalize the technique.",
        "Blind application review is still required before mastery promotion.",
    ),
)


# Promotions are intentionally sparse. Adding a detector to its canonical
# registry does not grant it product authority. Promotion is a separate,
# evidence-reviewed edit here.
_AUTHORIZATIONS: Mapping[str, Authorization] = {
    "review:board_transformation_causal_proof": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref=(
            "backend/data/corpus_snapshots/"
            "hidden_opportunities_phase3a2_board_transformation_validation_v1_2026-09-03.json"
        ),
        rationale=(
            "Exact multi-step board transformations retain every stored-line "
            "move and require a positive material payoff after legal horizon "
            "exchange resolution."
        ),
        limitations=(
            "Architecture packet only; blind holdout promotion is incomplete.",
            "Internal Shadow diagnostics only; no player-facing authority.",
        ),
    ),
    "review:endgame_geometry_causal_proof": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref=(
            "backend/data/corpus_snapshots/"
            "hidden_opportunities_phase3a2_endgame_geometry_validation_v2_2026-09-03.json"
        ),
        rationale=(
            "Exact endgame and promotion resources are reconstructed from "
            "both legal stored branches without asserting an unproved WDL."
        ),
        limitations=(
            "Architecture packet only; blind holdout promotion is incomplete.",
            "No named endgame technique without its canonical exact proof.",
            "Internal Shadow diagnostics only; no player-facing authority.",
        ),
    ),
    "review:forcing_tempo_causal_proof": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref=(
            "backend/data/corpus_snapshots/"
            "hidden_opportunities_phase3a2_forcing_tempo_validation_v2_2026-09-03.json"
        ),
        rationale=(
            "Exact forcing-tempo chains are reconstructed from both stored "
            "branches, but the family has not cleared independent Caption "
            "promotion evidence."
        ),
    ),
    "review:target_line_causal_proof": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref=(
            "backend/data/corpus_snapshots/"
            "hidden_opportunities_phase3a7_target_line_validation_v6_2026-09-04.json"
        ),
        rationale=(
            "Both stored branches are legally replayed with persistent piece "
            "identity, and the candidate must contain an exact setup, "
            "constraint and positive whole-sequence target payoff absent or "
            "weaker in the played line. The payoff must remain at least a "
            "minor piece after four legal capture/check/evasion settlement plies."
        ),
        limitations=(
            "Architecture packet only; blind holdout promotion is incomplete.",
            "Internal Shadow diagnostics only; no caption, prompt, plan or mastery authority.",
            "Generic target/line facts do not authorize a named tactical motif.",
        ),
    ),
    "review:exact_endgame_result_change": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref=(
            "docs/exact_endgame_result_caption_evidence_2026_09_01.md"
        ),
        rationale=(
            "The caption names only an exact win/draw/loss transition from a "
            "pinned local Fathom/Syzygy probe whose buckets partition every "
            "legal move. The renderer accepts no model or detector inference."
        ),
        limitations=(
            "Single-position Caption authority only; no technique name or recurrence.",
            "CursedWin and BlessedLoss abstain from simple result language.",
            "Plan, mastery, prescription and psychological claims remain unauthorized.",
        ),
    ),
    "review:verified_single_game_cause": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref=(
            "docs/verified_single_game_cause_caption_promotion_2026_09_01.md"
        ),
        rationale=(
            "Caption text is limited to one fully reconstructed board cause: "
            "legal exchange truth or two complete legal stored continuations. "
            "The ten-game reviewed packet and expanded structural/adversarial "
            "gates contain zero critical false claims."
        ),
        limitations=(
            "Single-move Caption authority only; no recurrence or learner diagnosis.",
            "It may not name an opening, trap, tactic motif, or endgame technique.",
            "Plan, mastery, prescription, and persistent prompts remain unauthorized.",
        ),
    ),
    "gap:piece_safety:trapped_piece_exact": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="backend/tests/test_trapped_piece_puzzle_proof.py",
        rationale=(
            "The canonical causal candidate is independently checked with a "
            "legal target-capture minimax across every escape, while the stored "
            "best move must avoid that exact trapped state."
        ),
        limitations=(
            "Only attacked non-pawn pieces with no escape below the material floor are named.",
            "Requires a different stored best move and at least 100cp consequence.",
        ),
    ),
    # The four named tactical motifs. Registered rather than promoted: they
    # fire well (missed_pin 1,278 across 50 users, missed_fork 759/49,
    # missed_skewer 529/43, missed_discovered_attack 399/43) and together they
    # cover 2,965 observations, but none has been through the caption check
    # that caught five principles saying things the board did not support on
    # 2026-09-24. Named individually rather than under missed_generic_tactic,
    # which carries more volume (4,413) and would give a user a focus called
    # "generic tactic" -- the repetition problem wearing a different hat.
    # Promote each one only when its sentence has been verified per-FEN.
    "gap:missed_tactic:missed_pin": Authorization(
        # PROMOTED 2026-09-29, after the detector was GATED rather than argued
        # with. It now emits missed_pin only where
        # verify_created_alignment(kind="pin") backs it.
        #
        # CORRECTED 2026-10-22: "100% by construction" was only as true as the
        # prover, and the prover accepted pins the front piece could simply
        # take. Game 56b6c294: "bishop on c3 pins b2 to a1", answered by bxc3.
        # 388 of 1,457 stored fires rested on it. The prover now refuses a
        # line the front piece can break by capturing and winning material
        # (front_can_break_alignment), and
        # scripts/backfill_false_pin_subtype.py relabels the stored rows.
        # A gate is exactly as precise as the thing it gates on.
        #
        # Gating rather than measuring was the right move because the numbers
        # disagreed and could not be reconciled. Over all 1,471 stored fires:
        # an independent geometric check written from scratch said 100%, the
        # prover said 93.0%, and this entry recorded 81.1% three days earlier.
        # The first was measuring a weaker claim -- it counted any pin present
        # after the move, including one revealed by the moved piece stepping
        # aside, where the caption names the pinning piece. The 81.1% was never
        # reproduced. The gate makes all three irrelevant.
        #
        # Reach, which is why this one was worth the effort at all: 1,471 fires
        # across 54 of 57 users, on 7.4% of games -- more than missed_skewer
        # (5.1%) or missed_fork (4.6%), both of which have been Plan-grade
        # since 2026-09-26 while this stayed invisible.
        grade=QualityGrade.PLAN,
        evidence_ref=(
            "gated on aligned_tactic_puzzle_proof.verify_created_alignment; "
            "reach and reconciliation measured 2026-09-29 over 1,471 fires"
        ),
        rationale=(
            "1,471 observations across 54 users, on 7.4% of games. Names the "
            "motif a 600-1500 player can look for instead of 'generic tactic', "
            "and the renderer for it was already written and dispatched -- only "
            "the authorization was missing."
        ),
        limitations=(
            "The gate drops about 7% of former fires: real pins created by a "
            "piece other than the one moved. Those are not lost to the player, "
            "they fall through to missed_generic_tactic, so coverage is "
            "unchanged and only the specificity of the name is given up. "
            "Stored observations keep the ungated label until they are "
            "re-derived; until then the precision guarantee covers newly "
            "analysed games only.",
        ),
    ),
    "gap:missed_tactic:missed_fork": Authorization(
        # PROMOTED 2026-09-26. Unlocks missed_tactic, the third plannable
        # topic. 100% precision against verify_created_fork over 12,476 moves
        # where the player did not play the engine's move -- 364 of 364 labels
        # backed by the independent prover that carries the Lichess
        # validation.
        grade=QualityGrade.PLAN,
        evidence_ref="verified 2026-09-24 against fork_puzzle_proof over 700 games",
        rationale=(
            "759 observations across 49 users, and the only one of these four "
            "with its claim checked. Scored against verify_created_fork -- the "
            "independent geometry plus stored-line payoff path, already "
            "validated on Lichess fork puzzles -- on 12,476 moves where the "
            "player did NOT play the engine's move: "
            "precision 364 of 364 (100.0%), recall 364 of 559 (65.1%). "
            "It never claims a fork the geometry does not back. "
            "The 195 it misses are not dropped: _detect_tactic_on_move is an "
            "if/elif chain and they come back as missed_discovered_attack or "
            "missed_generic_tactic, which for a knight capture that gives "
            "check AND uncovers a line are both true descriptions. That is a "
            "labelling precedence question, not lost coverage."
        ),
        limitations=(
            "Recall 65.1%: a third of real missed forks are labelled as "
            "another motif, so this id undercounts fork weakness per user.",
            "Verified against another detector, not against a human. The "
            "oracle's own Lichess validation is inherited, not re-run here.",
        ),
    ),
    "gap:missed_tactic:missed_mate": Authorization(
        # Mohit 2026-10-05, on a card badged "missed skewer" where the engine's
        # move was Rc8#: "It is missed mate not missed skewer."
        #
        # This is not promoted on a precision estimate, because it does not
        # need one. The label is `is_checkmate()` on the board after pushing
        # the engine's own move -- a fact, not an inference. There is no prover
        # to disagree with, no sample to extrapolate from, and nothing that can
        # drift as the corpus grows.
        #
        # Measured over all 18,513 stored analyses: 4,563 fires, 4,563
        # board-verified mates, 0 false labels. Those 4,563 were previously
        # being filed under the geometry labels -- a mate that happens to line
        # two pieces up was read as a skewer -- or carried no subtype at all
        # (3,829 of them).
        grade=QualityGrade.PLAN,
        evidence_ref="board-verified over 18,513 analyses 2026-10-05",
        rationale=(
            "4,563 fires, 4,563 board-verified mates, 0 false labels. "
            "Precision is 100% by construction: the check is is_checkmate() "
            "after the engine's own move, not a geometric inference."
        ),
        limitations=(
            "Says a mate was available, not how to find one -- the caption "
            "still owes the player the pattern.",
            "Long forced mates are included; 'you missed mate in 14' is true "
            "and not a lesson.",
        ),
    ),
    "gap:missed_tactic:missed_skewer": Authorization(
        # PROMOTED 2026-09-26, alongside missed_fork. Measured against
        # verify_created_alignment(kind="skewer") over 17,298 moves where the
        # player did not play the engine's move: precision 95.4%, recall 80.8%
        # -- 34 of 733 labels are not backed by the independent prover.
        grade=QualityGrade.PLAN,
        evidence_ref="verified 2026-09-26 against aligned_tactic_puzzle_proof",
        rationale="558 observations across 43 users; precision 95.4%.",
        limitations=(
            "Caption claim has not been checked against the board.",
            "Volume alone is not a promotion case.",
        ),
    ),
    # ---- the opportunity side (services/tactic_opportunity.py, v22) ------
    # These two are the first detectors in the product that record the chance
    # as well as the miss. Every other gap row is a numerator: 79,277
    # missed_pattern rows say what went wrong and nothing says how often the
    # same chance came and was handled. A rate needs both.
    #
    # SHADOW is the honest grade today and it is NOT a holding pen: the
    # DIAGNOSTIC surface admits anything not Disabled, so these power the
    # per-player rates, the peer-rate bars and the drill decision from the
    # moment they are derived. What Shadow withholds is the right to put a
    # sentence in front of a player, and neither has the reviewed semantic
    # packet the 2026-08-27 lock requires for that.
    "gap:missed_tactic:mate_in_one": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref=(
            "board-exhaustive + engine-witnessed; measured 2026-11-28 over "
            "600 games / 200 chances"
        ),
        rationale=(
            "The chance side is exact and needs no prover: every legal move is "
            "pushed and board.is_checkmate() is read, so the denominator is "
            "exhaustive by construction. The coachable side additionally "
            "requires that the player did not play the engine's own best move, "
            "that the engine labels his move an error, and that it cost at "
            "least 100cp. On the measured sample every surviving fire was "
            "engine-labelled a blunder."
        ),
        limitations=(
            "No independently reviewed semantic packet, which Caption grade "
            "requires; the claim is board-and-engine true, not review-read.",
            "Long forced mates are not included -- this is mate in ONE only.",
            "cp_loss saturates in already-winning positions, so a skipped mate "
            "in a won game is correctly a chance but is withheld as a claim.",
        ),
    ),
    "gap:missed_tactic:free_material": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref=(
            "free_piece_puzzle_proof (99.6% on Lichess) + engine witness; "
            "measured 2026-11-28 over 600 games / 1,895 chances"
        ),
        rationale=(
            "Asks the Lichess-validated free-piece prover about every legal "
            "capture rather than about one move, which turns a prover into a "
            "denominator at 0.89 ms a move and no engine time. 1,895 chances "
            "across 600 games; the board-level miss rate is a human 32.6% and "
            "spreads 18.9-46.7% across users, so it separates players."
        ),
        limitations=(
            "THE BOARD FACT IS NOT THE COACHING CLAIM. Ungated, 39.9% of 671 "
            "fires were on the engine's own best move -- true geometry, false "
            "coaching. `fires` is therefore the denominator's numerator only; "
            "`coachable` is the gated verdict and the one a surface may read.",
            "The prover's 99.6% was measured on Lichess puzzles, a different "
            "distribution from our corpus; it is not a reviewed precision "
            "figure for these fires.",
            "Recall against independently selected free-material opportunities "
            "on our own corpus is unmeasured, so Plan grade is not arguable.",
            "Pin and discovered attack are absent from the denominator. "
            "Fork is in it as fork_opportunity and skewer as "
            "skewer_opportunity; pin stays out on 28.5% creation recall "
            "and a payoff that is deferred past three plies.",
        ),
    ),
    "gap:missed_tactic:fork_opportunity": Authorization(
        # The opportunity DENOMINATOR for forks, not a second label.
        # gap:missed_tactic:missed_fork is Plan grade and says "he missed a
        # fork"; it has never been able to say how often the fork chance came
        # at all, which is what turns 759 observations into a rate.
        #
        # What unblocked it: every fork payoff prover in this codebase walks
        # the material along the engine's stored line, which exists on 30.9%
        # of moves. services/tactic_payoff.py proves the payoff exhaustively
        # instead -- the move, EVERY legal reply, then the best follow-up
        # capture by static exchange -- so the opponent picks the defence and
        # the number returned is a floor rather than a hope. No engine at all.
        grade=QualityGrade.SHADOW,
        evidence_ref=(
            "measured 2026-11-28 with teaching_out/fork_boardonly_validate.py "
            "against Lichess fork-labelled puzzles"
        ),
        rationale=(
            "First measured RECALL for the fork family, against independently "
            "selected positives: 4,423,645 Lichess puzzles, each "
            "engine-verified with a unique solution and solve-tested by "
            "humans. On the fork-labelled set the solution move is among what "
            "shape_detectors offers 71.3% of the time, and the exhaustive "
            "payoff confirms 61.3% of all labelled forks at the 200cp bar -- "
            "86% of every geometry hit. The stored-line prover it replaces "
            "converted none of 120. Recall is swept, not picked: 62.7% at "
            "100cp, 61.3% at 200, 57.3% at 300, 32.7% at 500."
        ),
        limitations=(
            "PRECISION IS NOT MEASURED AND THIS IS NOT A PRECISION CLAIM. "
            "The only check available was against Lichess's own theme "
            "labels, which the 2026-08-27 lock rejects as "
            "implementation-against-implementation. On 450 random puzzles we "
            "proved the solution a fork 82 times and Lichess agreed 38 "
            "(46.3%) -- but Lichess names one theme per puzzle, so most of "
            "that gap is a naming difference, not an error. It bounds "
            "nothing. A reviewed packet is what this id needs.",
            "The payoff sees three plies, so a fork paid for by a sacrifice "
            "reads as material-losing: 41 of 882 geometry hits (4.6%) came "
            "back with a negative floor, and a delay theme (sacrifice, "
            "attraction, deflection, clearance, interference) is 12.8x "
            "enriched among them -- 51% against 4% of the rest. About half "
            "the negatives are therefore delayed payoffs the horizon cannot "
            "see; the other half is unexplained and unread.",
            "Geometry caps the denominator at 71.3%: 28.7% of Lichess forks "
            "are not offered by shape_detectors at all, so the chance count "
            "undercounts by about a third. Being a shared undercount it "
            "biases every player alike, which a RATE survives and an absolute "
            "count does not.",
            "Forks already standing on the board are excluded -- those events "
            "carry no executing_move -- so this counts creating a fork, never "
            "maintaining one.",
            "The v5 substantive-shape rule (two attacked material men, or "
            "one plus check) was applied to fork and withdrew NOTHING: 0 "
            "of 349 proved fork moves on 8,000 ordinary played positions, "
            "and 784 of 784 Lichess-verified fork solutions kept, 65.3% "
            "recall unchanged. The 114 one-material-man cases all come "
            "with check, which is a fork -- the check has to be answered, "
            "so the man cannot also be saved. Stored fork rows from "
            "f862a2d8 are therefore unchanged in meaning; the rule is a "
            "guard here, not a correction, unlike for skewer.",
            "Per-band peer rates were measured 2026-11-28 and are in "
            "player_behaviour_reading.PEER_RATES, at a 30-GAME window "
            "rather than the 20 the other axes use: fork chances arrive "
            "about 0.9 a game, so 20 games judges only 26 of 59 players "
            "while 30 judges 48 of 55. The entry is inert while this id "
            "is shadow.",
        ),
    ),
    "gap:missed_tactic:skewer_opportunity": Authorization(
        # The opportunity DENOMINATOR for skewers. Like fork_opportunity this
        # is not a second label: gap:missed_tactic:missed_skewer says "he
        # missed one", this counts how often the chance came at all.
        #
        # What unblocked it was NOT a new sieve. The creating-side test
        # already existed -- verify_created_alignment in
        # aligned_tactic_puzzle_proof, written for puzzle admission. It diffs
        # ray alignments before and after a move, keeps only alignments whose
        # attacker is the piece that moved, and discards any line the front
        # man can break by capturing the attacker. What was missing was the
        # loop: that function verifies ONE move and a denominator needs every
        # legal move. tactic_opportunity.skewer_candidates is that loop, and
        # the payoff comes from tactic_payoff's exhaustive three plies, so no
        # engine line is involved anywhere.
        grade=QualityGrade.SHADOW,
        evidence_ref=(
            "measured 2026-11-28 with "
            "teaching_out/pinskewer_creating_side_validate.py against 1,200 "
            "Lichess skewer-labelled puzzles"
        ),
        rationale=(
            "First measured RECALL for the skewer family, against "
            "independently selected positives: Lichess puzzles, each "
            "engine-verified with a unique solution and solve-tested by "
            "humans. On 1,200 skewer-labelled puzzles the solution is among "
            "the moves the enumerator proves create a skewer 64.9% of the "
            "time, and the exhaustive payoff confirms 54.8% of all labelled "
            "skewers at the 200cp bar -- 84.3% of every creation hit. The "
            "board-only detector it replaces fires on 72 of the same 1,200 "
            "and offers an executing move on 0. Recall is swept, not picked: "
            "58.3% at 100cp, 54.8% at 200, 53.0% at 300, 39.8% at 500. Only "
            "3.3% of created skewers return a negative floor, against 4.6% "
            "for fork, because a skewer's payoff is immediate by "
            "construction -- the valuable man moves and the one behind him "
            "falls, inside the three plies searched."
        ),
        limitations=(
            "PRECISION IS NOT MEASURED AND THIS IS NOT A PRECISION CLAIM, "
            "for the same reason as fork_opportunity: the only available "
            "check is against Lichess's own theme labels, which the "
            "2026-08-27 lock rejects as "
            "implementation-against-implementation. A reviewed packet is "
            "what this id needs before any grade above shadow.",
            "Creation caps the denominator at 64.9%. Of the 421 "
            "skewer-labelled solutions the enumerator does not offer, 407 "
            "are a different idea entirely and 14 pile onto an alignment "
            "that already stood on the board. verify_created_alignment "
            "requires the new alignment's attacker to BE the piece that "
            "moved, so a skewer opened by moving a blocker out of the way is "
            "invisible to it. The undercount is shared by every player, "
            "which a rate survives and a count does not.",
            "The payoff sees three plies. A skewer paid for by a sacrifice "
            "reads as material-losing, the same horizon limit fork carries, "
            "though it bites far less often here: 26 of 779 created hits "
            "(3.3%) came back negative.",
            "Skewers already standing on the board are excluded, so this "
            "counts creating one and never maintaining one.",
            "FIXED 2026-11-28, same day, before any row was stored at "
            "scale. v4 proved the shape and proved the 200cp and never "
            "linked them: measured on 8,000 ordinary played positions, "
            "142 of 245 proved skewers (58.0%) had a PAWN as the rear "
            "man -- the man a skewer is supposed to win -- so the move "
            "was a good capture that happened to leave a pawn on a ray, "
            "and 'a skewer was there to play' was false about it. v5 "
            "requires the rear man to be a real piece before the payoff "
            "is asked about. Price on Lichess-verified positives: 54.8% "
            "-> 54.2% recall, 651 of 657 solutions kept, because only 6 "
            "real skewer solutions have a pawn behind. A puzzle is "
            "selected to contain a tactic so its shapes are substantive "
            "by construction; an ordinary position's are not, which is "
            "why the rule is nearly free on recall and does all its work "
            "on precision.",
            "The rule is NOT a claim that the payoff is attributable to "
            "the skewer. A strict 'the capture must land on the rear "
            "square' test was tried and rejected as a measure: it calls "
            "Rg3+ in 8/2r5/6q1/8/8/2PR1R2/1PK3k1/8 w - - 8 53 false, "
            "when Kxg3 is illegal, black's only capture Qxg3 loses the "
            "queen to the recapture, and the forked queen IS the "
            "mechanism -- collected on g3 rather than g6. A target won "
            "anywhere but its own square is invisible to it, so its "
            "59.6% is an upper bound on the false-claim rate and never "
            "the rate. Attribution stays unmeasured.",
            "PIN IS DELIBERATELY ABSENT and the measurement is why. The same "
            "composition on 1,200 Lichess pin puzzles reaches 28.5% creation "
            "recall and proves only 50.9% of what it finds, because a pin is "
            "punished later by a second attacker rather than inside a "
            "material floor. The positive set is also not clean: 55.8% of "
            "those puzzles are won by a move that neither creates a pin nor "
            "piles onto one, so the theme covers positions where a pin is "
            "furniture, not the idea. Pin needs a payoff notion that is not "
            "material-in-three-plies, not a wider sieve.",
            "No per-band peer rate for skewer yet, so no drill may be judged "
            "on it. PEER_RATES carries free_material and fork_opportunity.",
        ),
    ),
    "gap:missed_tactic:missed_discovered_attack": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="fire volume measured 2026-09-24; caption unverified",
        rationale="399 observations across 43 users.",
        limitations=(
            "Caption claim has not been checked against the board.",
            "Volume alone is not a promotion case.",
        ),
    ),
    "gap:king_safety:ignored_king_attack": Authorization(
        # PROMOTED 2026-09-26 on Mohit's explicit instruction ("i want to
        # promote all"), with the packet at
        # docs/ignored_king_attack_promotion_packet_2026_09_24.md as its case.
        # This makes king_safety the SECOND plannable topic in the product.
        # Kept below, for the record, the reasoning from when it was held: The measurements below are
        # strong enough to argue for PLAN -- this would be the first
        # non-piece_safety topic any user could be given, and 53 of 86 users
        # currently share one focus because there is exactly one PLAN id. But
        # the caption-surface lock requires a reviewed promotion packet for
        # anything reaching that surface, and this project's rule is that no
        # model approves its own claims. Promoting it here would mean editing
        # the allowlist that exists to stop exactly that.
        #
        # The packet is written and waiting at
        # docs/ignored_king_attack_promotion_packet_2026_09_24.md. Grade moves
        # when Mohit signs it, not before.  <- he has now signed it.
        grade=QualityGrade.PLAN,
        evidence_ref="docs/ignored_king_attack_promotion_packet_2026_09_24.md",
        rationale=(
            "The first non-piece_safety topic anyone can be given. Until now "
            "topic_can_be_planned returned True for exactly one pattern, so 53 "
            "of 86 users held the same focus -- not because their games looked "
            "alike but because there was one authorized id. king_safety is the "
            "largest gap in the corpus (5,794 mistakes of 100cp or worse "
            "against piece_safety's 5,660) and ignored_king_attack is its "
            "highest-volume detector: 4,028 observations across 57 users, "
            "which is every user in move_observations and more reach than the "
            "single PLAN id it joins. "
            "Both halves of what the user is told are now true of the board. "
            "'Opponent had pieces near your king': 0 of 768 fires sit below "
            "the 3-square threshold, against a 49.9% base rate over 27,618 "
            "positions, so the test discriminates rather than passing "
            "everything. 'And you didn't defend': measured and then enforced. "
            "Before the gate, 18.3% of fires were moves that REDUCED the "
            "pressure on their own king, one of them by eight squares, and "
            "the player was told they ignored the attack. Now 0%."
        ),
        limitations=(
            "Pressure is counted as squares within 2 of the king attacked by "
            "the opponent, which is a proxy for danger, not danger itself. A "
            "single well-placed piece can be worse than three loose ones.",
            "board.attackers() is pseudo-legal, so a pinned attacker still "
            "counts. That is arguably right for king safety -- a pinned piece "
            "still controls the squares the king wants -- but it is a choice, "
            "not a measurement.",
            "The detector gates on cp_loss >= 150, so its agreement with the "
            "engine is circular. Do not cite that as evidence of quality; the "
            "case rests on the two board claims above.",
            "Says the attack was ignored, never why it was missed.",
        ),
    ),
    "gap:king_safety:allowed_mate_exact": Authorization(
        # PROMOTED 2026-12-04. "Shadow until the reviewed packet exists" was
        # the old entry's own condition, and the packet existed: 55 rulings
        # were made on 2026-09-18/19/20 and nobody came back to count them.
        #
        # The reason nobody could is that the counting tool was broken.
        # scripts/replay_detector_rulings.py is the gate -- it reports how many
        # rulings are on claims the code STILL makes -- and it reconstructed
        # the producer's inputs by hand, passing `colour=None`.
        # allowed_mate_detector._user_pov flips the evaluation sign on colour
        # and `str(None)` does not start with "w", so every WHITE player's
        # mate score was negated into safety, the producer abstained, and the
        # gate reported the ruling as a claim since withdrawn.
        #
        # Measured 2026-12-04, before and after the fix:
        #
        #     reviewed fires   27 -> 52        (bar 50)
        #     true 52 | false 0 | unsure 0
        #     precision                 52/52 = 100.0%   (bar 95)
        #     Wilson 95% lower bound           93.1%     (bar 85)
        #
        # The 25 recovered rulings were 25 of 25 white-player games, and the
        # 27 that already counted were 27 of 27 black. That is the whole
        # mechanism, not an estimate.
        #
        # Reviewer is verified rather than inherited: every ruling carries
        # `ruled_by` set to Mohit's own account, read from
        # detector_claim_rulings on 2026-12-04. There is no second rater.
        grade=QualityGrade.CAPTION,
        evidence_ref=(
            "backend/data/detector_gold/allowed_mate_caption_promotion_v1.json"
            " + docs/allowed_mate_evidence_2026_09_18.md"
        ),
        rationale=(
            "Meets all five Caption-grade values in the 2026-08-27 lock. "
            "Precision is HUMAN semantic review, not agreement between two "
            "implementations: 52 reviewed fires on claims the code still "
            "makes, 52 true, 0 false, Wilson 95% lower bound 93.1%. "
            "30 board-adjudicated negatives (bar 20) and 13 of 13 adversarial "
            "cases with zero critical false claims. "
            "The claim itself is the most checkable kind this product makes: "
            "the stored continuation is replayed from the position after the "
            "played move and an actual board.is_checkmate() is required, so "
            "every fire carries its own proof."
        ),
        limitations=(
            "Caption surface only. Plan-grade needs 200 reviewed fires and "
            ">=60% semantic recall on independently selected opportunities; "
            "recall is not measured at all here.",
            "THE ALREADY-LOST REFUSAL IS NOT BOARD-PROVEN. Refusing positions "
            "already mated before the move is the detector's most important "
            "abstention -- 66.5% of evaluation-sentinel candidates -- and it "
            "rests on the stored evaluation sentinel, which the lock rejects "
            "as detector truth. The intended corpus negative for it found 0 "
            "cases: the board proof needs pv_after_best, stored on 59 of "
            "3,477 already-mate-score user moves (1.7%). It is tolerable only "
            "because the sentinel is used to stay SILENT, so a wrong one "
            "costs recall and cannot produce a false claim. Do not cite it as "
            "evidence that the already-lost split is accurate.",
            "Stored PVs run 4-6 moves, so 24.3% of genuine cases cannot be "
            "proven from storage and are left unknown rather than denied.",
            "Precise and partial by construction -- the caption-grade trade, "
            "not the plan-grade one; recall needs the engine extension pass.",
            "Says nothing about why the player missed it, only that the "
            "position after their move is a forced mate.",
            "Precision rests on 52 decided fires by ONE reviewer (Mohit, "
            "verified from `ruled_by`). Inter-rater agreement is unmeasured.",
            "Negatives and adversarial cases are board-adjudicated, not human "
            "semantic gold. They supplement the 52-fire figure and do not "
            "substitute for it.",
        ),
    ),
    "gap:opening_knowledge:left_book_for_a_worse_move": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/opening_left_book_evidence_2026_09_18.md",
        rationale=(
            "Three stored facts, each checkable against any opening database: "
            "the move is the recorded first departure from book, it cost at "
            "least 100cp, and the book continuation is also the stored engine "
            "best move. Shadow until the reviewed packet exists."
        ),
        limitations=(
            "Leaving book is not itself a mistake: 62.6% of stored deviations "
            "cost under 30cp, so the cp floor carries the claim.",
            "The book move is the engine's best in only 36.6% of costly "
            "deviations; the other 63% are deliberately not named.",
            "The book is shallow -- median in_book_through_user_move is 0 and "
            "the maximum observed is 6, so late departures are invisible.",
            "About 181 fires corpus-wide: enough for Caption review, short of "
            "the 200 reviewed fires Plan-grade requires.",
        ),
    ),
    "gap:time_management:chronic_timeout": Authorization(
        grade=QualityGrade.PLAN,
        evidence_ref="docs/behavioural_focus_scope.md",
        rationale=(
            "Three stored facts, none of them inferred. A timeout LOSS is the "
            "game's own result plus its termination; a time-pressure blunder "
            "is the PGN clock under thirty seconds plus the engine's verdict; "
            "a long think that still went wrong is the clock over ninety "
            "seconds plus the same verdict. Measured 2026-09-26: 1,258 timeout "
            "losses across 47 users, and 16 users lose on time in more than "
            "one game in ten."
        ),
        limitations=(
            "Losing on time, at a rate of more than one game in ten. The game-level half of this topic and the one that needs no clock data.",
            "Moving fast is deliberately NOT part of this. Across 42 players "
            "with enough data, mistakes are LESS rushed than ordinary moves "
            "(13.2% against 23.5%) and not one player makes their mistakes "
            "faster than their usual pace, so `snap_decision` is excluded from "
            "both the score and the outcome measure.",
            "969 of 2,227 games ending on the clock were WON on time, 44%. "
            "The measure counts losses only.",
            "PGN clocks are present on 78.4% of moves, so the two per-move "
            "halves are blind on the rest. Timeout losses are unaffected.",
        ),
    ),
    "gap:time_management:time_pressure_blunder": Authorization(
        grade=QualityGrade.PLAN,
        evidence_ref="docs/behavioural_focus_scope.md",
        rationale=(
            "Three stored facts, none of them inferred. A timeout LOSS is the "
            "game's own result plus its termination; a time-pressure blunder "
            "is the PGN clock under thirty seconds plus the engine's verdict; "
            "a long think that still went wrong is the clock over ninety "
            "seconds plus the same verdict. Measured 2026-09-26: 1,258 timeout "
            "losses across 47 users, and 16 users lose on time in more than "
            "one game in ten."
        ),
        limitations=(
            "A blunder played with under thirty seconds left.",
            "Moving fast is deliberately NOT part of this. Across 42 players "
            "with enough data, mistakes are LESS rushed than ordinary moves "
            "(13.2% against 23.5%) and not one player makes their mistakes "
            "faster than their usual pace, so `snap_decision` is excluded from "
            "both the score and the outcome measure.",
            "969 of 2,227 games ending on the clock were WON on time, 44%. "
            "The measure counts losses only.",
            "PGN clocks are present on 78.4% of moves, so the two per-move "
            "halves are blind on the rest. Timeout losses are unaffected.",
        ),
    ),
    "gap:time_management:slow_paralysis": Authorization(
        grade=QualityGrade.PLAN,
        evidence_ref="docs/behavioural_focus_scope.md",
        rationale=(
            "Three stored facts, none of them inferred. A timeout LOSS is the "
            "game's own result plus its termination; a time-pressure blunder "
            "is the PGN clock under thirty seconds plus the engine's verdict; "
            "a long think that still went wrong is the clock over ninety "
            "seconds plus the same verdict. Measured 2026-09-26: 1,258 timeout "
            "losses across 47 users, and 16 users lose on time in more than "
            "one game in ten."
        ),
        limitations=(
            "A think over ninety seconds that still went wrong. It could not fire at all until 2026-09-26 -- it required `not was_critical`, which is unreachable for a mistake -- so counts before the re-derive understate it.",
            "Moving fast is deliberately NOT part of this. Across 42 players "
            "with enough data, mistakes are LESS rushed than ordinary moves "
            "(13.2% against 23.5%) and not one player makes their mistakes "
            "faster than their usual pace, so `snap_decision` is excluded from "
            "both the score and the outcome measure.",
            "969 of 2,227 games ending on the clock were WON on time, 44%. "
            "The measure counts losses only.",
            "PGN clocks are present on 78.4% of moves, so the two per-move "
            "halves are blind on the rest. Timeout losses are unaffected.",
        ),
    ),
    "gap:opening_knowledge:retreated_a_developed_piece": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref=(
            "docs/opening_knowledge_promotion_finding_2026_09_26.md"
        ),
        rationale=(
            "Replaces tempo_wasted_by_repeat, whose label was both vacuous "
            "and false. Vacuous: a knight or bishop off its home square has "
            "already moved, so 'you moved the same piece twice' held for 557 "
            "of 557 fires and was never computed. False: in 240 of 557 the "
            "engine's own best move moves that same piece, so moving it again "
            "was not the error. Negative control over 4,000 opening mistakes "
            "puts that at 13.9%, so 43.1% is specific to retreats. Two gates "
            "now carry the claim -- the engine wants a different piece, and "
            "nothing legally attacks this one -- and 154 of 557 survive."
        ),
        limitations=(
            "Plan grade was MEASURED AND REJECTED, not merely withheld. Of "
            "the 33 users holding a surviving fire, 0 would see "
            "opening_knowledge outscore an already-plannable topic; the "
            "closest is 19 fires against 337. Promoting this id would change "
            "no user's focus, so it would buy the appearance of a fourth "
            "plannable topic and nothing else.",
            "154 fires corpus-wide, median 3 per user, against the 200 "
            "reviewed fires Plan-grade asks for.",
            "It says a piece came back, not what the player should have "
            "played instead; the engine's move is deliberately not named.",
            "Only knights and bishops, only through move 10, only "
            "non-captures costing 100cp or more.",
        ),
    ),
    "tactic:discovered_attack_with_stored_payoff": Authorization(
        # REVERTED to shadow 2026-09-19, hours after promotion, at Mohit's
        # agreement. The packet said 52 reviewed / 0 wrong. One more hour of
        # human review produced a FALSE claim -- a "discovered attack" whose
        # stored line stopped one ply before the opponent recaptured the
        # queen, recommending a move that loses 100cp. The payoff bug is
        # fixed and all 49 true fires survive, but two facts stand: the
        # evidence was overstated twice in one day, and the count is 49
        # against a bar of 50. Fails closed until 50 clean rulings exist on
        # the FIXED code. The caption wiring reads this grade, so nothing
        # renders while it says shadow.
        #
        # PROMOTED 2026-11-19 on exactly that stated condition, not on a new
        # judgement call. Seven further rulings landed on 2026-09-21, two days
        # after the revert, and nobody went back to re-check the gate -- so the
        # id sat at shadow for two months while already over its bar.
        #
        # Every one of the 64 stored rulings was replayed through the CURRENT
        # serving code (scripts/replay_detector_rulings.py, 2026-11-19), which
        # is the same rule that stopped 49 being rounded up to 50:
        #
        #     reviewed fires on claims the code still makes : 53   (bar 50)
        #       true 52 | false 0 | unsure 1
        #     rulings on claims since withdrawn             :  8   (not counted)
        #     analyses no longer in the corpus              :  3   (not counted)
        #     precision on decided fires   52/52 = 100.0%
        #     Wilson 95% lower bound              93.1%   (bar 85)
        #
        # The single FALSE ruling from 2026-09-19 is on a claim the payoff
        # verifier now withdraws, so it cannot recur. The one surviving
        # `unsure` is a wording question, not a truth question: the reviewer
        # noted the threat is the rook behind the bishop, not the bishop. It
        # is counted in the 53 and excluded from the precision denominator.
        #
        # Negatives and the adversarial packet are unchanged from the original
        # packet and are restated below. Dropping this back to shadow is a
        # one-word revert that silences the caption with no other code change.
        grade=QualityGrade.CAPTION,
        evidence_ref="docs/discovered_attack_caption_promotion_2026_09_19.md",
        rationale=(
            "Meets every Caption-grade value in the 2026-08-27 threshold lock, "
            "and meets the precision one with HUMAN semantic review rather "
            "than a second implementation: fires judged one position at a "
            "time by Mohit in /admin/detector-review -- 49 of them on claims "
            "the code still makes, 49 true, 0 wrong, 100% precision, 95% "
            "Wilson lower bound 92.7% (bar 85). 30 true "
            "negatives drawn in corpus order from 2,537 engine-flagged "
            "mistakes (bar 20), and 0 critical false claims across an "
            "adversarial packet built from the four cases the reviewer could "
            "not call. Caption-grade sets no recall floor because a caption "
            "detector may safely stay silent. This is the first detector in "
            "the product promoted on human review rather than on agreement "
            "between two implementations -- the shortcut that put simple_hang "
            "at a false 96.9%."
        ),
        limitations=(
            "Only discovered attacks with the exact stored material payoff are named.",
            "Quiet discoveries and truncated continuations remain generic.",
            "Caption surface only. Plan-grade still needs 200 reviewed fires "
            "and >=60% semantic recall, which is not measured at all here.",
            "The precision sample is skewed HARD, not random: the queue serves "
            "least-certain first. That can only depress a measured precision, "
            "never inflate it.",
            "Negatives and adversarial cases are board-adjudicated, not human "
            "semantic gold. They supplement the human figure and do not "
            "substitute for it.",
            "Reviewed fires are 53 against the locked bar of 50, counted "
            "2026-11-19 by replaying all 64 stored rulings through the "
            "serving code: 8 are on claims the payoff verifier now rejects "
            "and 3 on analyses no longer in the corpus, and neither group is "
            "counted. The 2026-09-19 shortfall of 49 is closed by the 7 "
            "rulings made on 2026-09-21. The count is recorded rather than "
            "rounded, because rounding it up is what put simple_hang at a "
            "false 96.9%.",
            "Precision rests on 52 decided fires, all by one reviewer "
            "(Mohit). There is no second independent rater, so inter-rater "
            "agreement is unmeasured.",
            "Wired 2026-09-19 as caption_pipeline detector #15, rendering "
            "through R12_blunder why_user_missed_discovered_attack, gated on "
            "this grade so dropping it to shadow silences the caption with no "
            "code change. Also still reaches users via verified_puzzle_builder.",
        ),
    ),
    "tactic:back_rank_mate_exact": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="backend/tests/test_back_rank_mate_puzzle_proof.py",
        rationale=(
            "The canonical candidate is independently checked on the terminal "
            "board: a rook or queen delivers checkmate along the defender's "
            "home rank while the mated king remains on that rank."
        ),
        limitations=(
            "Only immediate exact mates receive the back-rank name.",
            "Other stored forced mates retain the broader forced-mate concept.",
        ),
    ),
    "tactic:remove_defender_with_stored_payoff": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="backend/tests/test_removal_defender_puzzle_proof.py",
        rationale=(
            "The canonical sole-guard candidate is independently checked before "
            "and after the stored best capture, and the legal stored line must "
            "then capture the exact newly exposed target for net material."
        ),
        limitations=(
            "Only literal sole-defender removal with a stored payoff is named.",
            "Overload, deflection and decoy require separate proof families.",
        ),
    ),
    "tactic:aligned_with_stored_payoff": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref=(
            "backend/data/detector_gold/"
            "aligned_payoff_caption_promotion_v1.json"
        ),
        rationale=(
            "Independent legal replay confirmed 25/25 pin fires and 25/25 "
            "skewer fires, with an 86.68% Wilson lower bound for each subtype, "
            "plus 50/50 stratified near-negative abstentions. All 436 stored "
            "candidates had exact geometry, payoff and stored-fact agreement."
        ),
        limitations=(
            "Only alignments whose exact payoff appears in the stored line are named.",
            "Requires a different played move and at least 100cp stored loss.",
            "Caption only; no persistent prompt, plan, recurrence or mastery claim.",
        ),
    ),
    "tactic:fork_with_stored_payoff": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref=(
            "backend/data/detector_gold/"
            "fork_payoff_caption_promotion_v1.json"
        ),
        rationale=(
            "Independent legal replay confirmed 50/50 distinct-source fires "
            "and 25/25 stratified near-negative abstentions, with a 92.87% "
            "Wilson precision lower bound. All 709 stored candidates across "
            "both puzzle pools had exact geometry, payoff and stored-fact agreement."
        ),
        limitations=(
            "Only forks whose payoff appears in the stored continuation are named.",
            "Requires a different played move and at least 100cp stored loss.",
            "Caption only; no persistent prompt, plan, recurrence or mastery claim.",
        ),
    ),
    "tactic:free_piece_exact": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref=(
            "backend/data/detector_gold/"
            "free_piece_exact_caption_promotion_v1.json"
        ),
        rationale=(
            "Independent legal replay confirmed 50/50 distinct-source fires "
            "and 20/20 stratified near-negative abstentions, with a 92.87% "
            "Wilson precision lower bound. The full 1,607-candidate population "
            "had zero semantic or stored-fact mismatches."
        ),
        limitations=(
            "Only immediate unrecapturable best-move captures are named.",
            "Requires a different played move and at least 100cp stored loss.",
            "Caption only; no persistent prompt, plan, recurrence or mastery claim.",
        ),
    ),
    "tactic:forced_mate_exact": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref=(
            "backend/data/detector_gold/"
            "forced_mate_exact_caption_promotion_v1.json"
        ),
        rationale=(
            "Independent legal replay confirmed 25/25 mate-in-one and 25/25 "
            "longer-line distinct-source claims plus 50/50 stratified "
            "abstentions. Every candidate independently reproducible from its "
            "stored puzzle document matched; rows not reproducible from that "
            "document were excluded from the authorization packet."
        ),
        limitations=(
            "Only the exact stored best move is accepted.",
            "A mate marker without a complete legal replay remains unverified.",
            "A re-admission must recover any non-persisted consequence from the "
            "source game analysis and pass the independent zero-violation gate.",
            "Longer lines describe the verified stored continuation; they do "
            "not claim every defence loses or display a mate distance.",
            "Caption only; no prompt, plan, recurrence or mastery claim.",
        ),
    ),
    "curriculum:opening_exact_decision": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/curriculum_truth_and_delivery_scope.md",
        rationale=(
            "The claim is limited to an exact legal prefix in one publishable "
            "canonical opening line, with the stored best move matching the "
            "authored move and a greater-than-50cp stored consequence."
        ),
        limitations=(
            "Exact move order only; no transposition or similar-position claim.",
            "One match is lesson evidence, not a general opening-mastery claim.",
        ),
    ),
    "curriculum:opening_exact_position": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="backend/tests/test_canonical_curriculum_puzzle_proof.py",
        rationale=(
            "The complete four-field position and stored best move match one "
            "unique publishable canonical opening decision; an independent "
            "legal replay reaches the same position."
        ),
        limitations=(
            "Exact position only; no similar-position or strategic-plan inference.",
            "One match is lesson evidence, not general opening mastery.",
        ),
    ),
    "curriculum:opening_plan_exact_decision": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="backend/data/traps.json",
        rationale=(
            "The complete legal history and stored best move identify one "
            "publishable authored opening-plan decision."
        ),
        limitations=(
            "Exact canonical line only; no analogous-plan inference.",
            "Blind per-plan application review is pending.",
        ),
    ),
    "curriculum:opening_plan_exact_position": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="backend/data/traps.json",
        rationale=(
            "The complete four-field position and stored best move identify "
            "one publishable authored opening-plan decision."
        ),
        limitations=(
            "Exact canonical position only; no analogous-plan inference.",
            "Blind per-plan application review is pending.",
        ),
    ),
    "curriculum:trap_exact_decision": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/curriculum_truth_and_delivery_scope.md",
        rationale=(
            "The claim is limited to an exact validated defense or final trap "
            "decision, independently replayed, with the stored best move agreeing "
            "and a greater-than-50cp stored consequence."
        ),
        limitations=(
            "Does not generalize the trap name across transpositions.",
            "Arbitrary safe_moves metadata is not accepted as proof.",
        ),
    ),
    "curriculum:trap_exact_position": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="backend/tests/test_canonical_curriculum_puzzle_proof.py",
        rationale=(
            "The complete four-field position and stored best move match one "
            "unique validated trap decision; an independent legal replay reaches "
            "the same danger or execution position."
        ),
        limitations=(
            "Exact position only; no visually similar trap claim.",
            "Arbitrary safe_moves metadata is not accepted as proof.",
        ),
    ),
    "curriculum:endgame_exact_position": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref=(
            "backend/data/corpus_snapshots/"
            "curriculum_endgame_tablebase_2026-08-29.json"
        ),
        rationale=(
            "The exact validated FEN and canonical answer are independently "
            "backed by committed Syzygy WDL preservation or pinned Stockfish "
            "evidence for positions outside tablebase coverage."
        ),
        limitations=(
            "Exact canonical positions only; no approximate-geometry claim.",
            "One solve is evidence, not a general endgame-mastery claim.",
        ),
    ),
    "gap:piece_safety:destination_safety_exact": Authorization(
        grade=QualityGrade.PLAN,
        evidence_ref=(
            "docs/destination_safety_exact_plan_promotion_2026_09_01.md"
        ),
        rationale=(
            "The claim is limited to one exact board fact: after the player's "
            "move, exhaustive legal exchange analysis says the moved piece is "
            "lost on its destination, stored Stockfish consequence is at least "
            "150cp, and the stored first reply captures that exact piece. The "
            "sealed full-corpus audit passed 200/200 reviewed fires, 82.5% "
            "recall over 200 independently rebuilt opportunities, 60/60 true "
            "negatives, and 60/60 adversarial cases."
        ),
        limitations=(
            "Only knights, bishops, rooks, and queens moved onto a legally capturable destination.",
            "Promotion-capture exchanges are measured but remain silent pending a separate reviewed packet.",
            "It does not infer carelessness, time pressure, blindness, or lack of knowledge.",
            "It does not name a broader tactical motif or claim every piece-safety mistake is covered.",
        ),
    ),
    "gap:piece_safety:tactical_seq_loss": Authorization(
        # PROMOTED to Caption 2026-10-02. The only real calculation signal in
        # the product: `calculation_depth` is the leftovers bucket -- "a mistake
        # over 100cp that nothing else explained", with "One move deeper was
        # needed" as a hardcoded string -- and was rightly switched off in July.
        #
        # This one makes a narrow, checkable claim: the player entered a FORCING
        # line, a capture or a check, and it cost 150+ centipawns. Promise check
        # over 2,497 fires: 100% are forcing and over the bar (93.7% captures,
        # 6.3% checks). Control on small_slip, the quiet-move bucket: 0.0%. The
        # two are completely disjoint, so the label separates forcing mistakes
        # from quiet ones rather than restating cp_loss.
        #
        # Caption grade, not Plan. It is a piece_safety subtype and promoting it
        # to Plan would change the dominant subtype for the 26 users whose focus
        # is destination_safety_exact. That is a separate decision with its own
        # measurement; this one only lets the move be explained in review.
        grade=QualityGrade.CAPTION,
        evidence_ref="promise check + small_slip control, 2026-10-01, 2,497 fires",
        rationale=(
            "3,702 observations across 56 users on 18.8% of games. Names what a "
            "600-1500 player can act on -- you started a capture or check and "
            "did not see the end of it -- instead of a cp number."
        ),
        limitations=(
            "The claim is about the SHAPE of the move, not about calculation "
            "itself: it is verified that the move was forcing and lost, not "
            "that the player miscalculated. Whether they calculated at all "
            "cannot be established from a game record, which is what "
            "docs/calculation_test_scope.md exists to measure instead.",
        ),
    ),
    "gap:piece_safety:simple_hang": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref="docs/simple_hang_caption_promotion_2026_08_31.md",
        rationale=(
            "Meets every Caption-grade value in the 2026-08-27 threshold lock: "
            "96.9% reviewed semantic precision over 260 fires (Wilson lower "
            "bound ~94.0%, bar 85%), 40 independently adjudicated "
            "non-opportunity cases (bar 20), and zero critical false claims "
            "across a 40-case near-threshold adversarial packet. Caption-grade "
            "sets no recall floor because a caption detector may safely stay "
            "silent, so the 61.61% taxonomy recall that correctly blocks "
            "Plan-grade does not bar the caption surface."
        ),
        limitations=(
            "Authorization applies only to the current-schema simple_hang subtype.",
            "Caption surface only. Plan-grade still requires the sealed blind "
            "packet, independent semantic review, and the >=60% recall floor "
            "that 16.09% D_live miss recall does not meet.",
            "Non-opportunity and adversarial cases are board/SEE-adjudicated "
            "facts, not human semantic gold; they supplement, and do not "
            "replace, the reviewed 260-fire precision corpus.",
        ),
    ),

    # Measured candidates remain explicit Shadow entries so the quality report
    # carries their real evidence and limitations instead of making them look
    # identical to never-reviewed detectors.
    "shape:free_piece": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/detector_exchange_truth_lock_2026_08_27.md",
        rationale=(
            "Strict post-capture recapture truth passed 200/200 rerated fires "
            "and 20/20 near-negative controls."
        ),
        limitations=(
            "No blinded independent semantic review packet.",
            "No Plan-grade opportunity/recall denominator.",
        ),
    ),
    "principle:TAC_HANGING_PIECE": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/detector_exchange_truth_lock_2026_08_27.md",
        rationale=(
            "Board-mutating legal exchange truth removed 3,571 unsafe stored "
            "claims and passed the fresh deterministic rerating packet."
        ),
        limitations=(
            "No blinded causal-language review.",
            "Recall against independently selected hanging-piece opportunities is unknown.",
        ),
    ),
    "brain:hanging_piece_detector": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/hanging_piece_detector_implementation_2026_08_28.md",
        rationale=(
            "Chess Brain now adapts canonical board-mutating legal-exchange "
            "truth with a measured material floor, engine consequence and a "
            "strict played-versus-best issue-set counterfactual."
        ),
        limitations=(
            "The residual candidates have not received blinded semantic review.",
            "No independent Chess Brain hanging-piece opportunity denominator exists.",
        ),
    ),
    "principle:TAC_FORK_PATTERN": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/detector_quality_threshold_lock_2026_08_27.md",
        rationale=(
            "Full-solution Lichess fork coverage reached 99.7%; a 28/28 "
            "move-attribution sample used the moving piece."
        ),
        limitations=(
            "Specificity is not established because theme absence is not negative truth.",
            "Independent semantic attribution sample is below the Caption-grade minimum.",
        ),
    ),
    "shape:pin": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/detector_tactical_attribution_2026_08_27.md",
        rationale=(
            "Before/after causal filtering is implemented and absolute-pin "
            "king ordering is corrected."
        ),
        limitations=(
            "Fresh independent semantic precision is not yet measured.",
            "Recall and hard-negative performance are unknown.",
        ),
    ),
    "shape:skewer": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/detector_tactical_attribution_2026_08_27.md",
        rationale=(
            "Before/after causal filtering is implemented and pin/skewer "
            "value ordering now treats the king as the highest alignment piece."
        ),
        limitations=(
            "Fresh independent semantic precision is not yet measured.",
            "The defended-front-piece adversarial packet is incomplete.",
        ),
    ),
    "concept:opening_play": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref=(
            "backend/data/corpus_snapshots/current_detector_fires_2026-08-30.json"
        ),
        rationale=(
            "The detector proves exact canonical in-book play and now requires "
            "at least two player decisions."
        ),
        limitations=(
            "A blind per-opening application review has not yet passed.",
            "Off-book moves remain ungraded rather than being called mistakes.",
        ),
    ),
    "concept:opening_sound_deviation": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/verified_puzzle_detector_data_lock_2026_08_30.md",
        rationale=(
            "At an exact authored opening decision, the player chose a move "
            "outside the curriculum and that move exactly matched the already-"
            "stored Stockfish best move."
        ),
        limitations=(
            "This proves the deviation was sound in that position, not that the "
            "player mastered the authored opening line.",
            "Positive-only candidate; blind review pending.",
        ),
    ),
    "concept:opening_castling": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref="docs/detectors_speak_scope.md",
        rationale=(
            "Board-verifier adjudication: on 61 of 61 fires the move was "
            "castling by the player. Wilson lower bound 94.1%."
        ),
        limitations=(
            "Caption grade only; it may add a sentence, never set a plan.",
            "Correction half unmeasured; it speaks only behind a serve-time "
            "verification.",
        ),
    ),
    "concept:opening_center": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref="docs/detectors_speak_scope.md",
        rationale=(
            "Board-verifier adjudication: on 222 of 222 fires a pawn of the "
            "player's landed on d4, e4, d5 or e5. Wilson lower bound 98.3%."
        ),
        limitations=(
            "Caption grade only; it may add a sentence, never set a plan.",
            "The correction half held 31 of 37 at depth 18 and speaks only "
            "behind a serve-time verification.",
        ),
    ),
    "concept:opening_development_with_tempo": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref="docs/detectors_speak_scope.md",
        rationale=(
            "Board-verifier adjudication 2026-10-18: on 120 of 120 fires a "
            "knight or bishop left its home square and gave check or "
            "attacked a piece. Wilson lower bound 96.9%. An earlier pass "
            "reported 0 fires in 2,500 games; the predicate was missing, "
            "not the detector."
        ),
        limitations=(
            "Caption grade only; it may add a sentence, never set a plan.",
            "The correction half speaks only behind the serve-time check in "
            "services/caption_concept_corrections.py.",
        ),
    ),
    "concept:opening_plan_play": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="backend/data/traps.json",
        rationale=(
            "The played move and stored best move agree at one exact legal "
            "position from one publishable canonical opening-plan line."
        ),
        limitations=(
            "Exact authored positions only; analogous plans are not inferred.",
            "Positive-only candidate; blind per-plan review pending.",
        ),
    ),
    "concept:trap_detection": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref=(
            "backend/data/corpus_snapshots/current_detector_fires_2026-08-30.json"
        ),
        rationale=(
            "Only publishable canonical trap continuations and exact authored "
            "victim defenses can produce a candidate."
        ),
        limitations=(
            "Broad production trap misses were unsafe in the locked replay.",
            "The repaired exact-defense candidate still needs blind review.",
        ),
    ),
    "knowledge:development": Authorization(
        # The coach plan's knowledge problem (scope amendment A, 2026-11-10).
        # Built on concept:coached_development's miss half, which alone held
        # 53/60 at depth 18 and so is Caption grade. What makes this Plan
        # grade is the gating around it, measured as a whole.
        grade=QualityGrade.PLAN,
        evidence_ref="docs/player_causes_findings_2026_11_10.md; /root/research/dev_precision.log",
        rationale=(
            "Three gates. (1) Cause precedence: a miss counts only when no "
            "piece-safety, king-safety or tactic label sits on the same row. "
            "(2) Per-child habit: development rate below 0.75 with 20+ "
            "chances over the last 80 games (lock A1; gated split-half r "
            "0.79, flags 5 of 55 players). (3) Every moment shown is re-checked "
            "on the board at build time: the best developing move must beat "
            "the played move by 50 cp, or it is not asked. Depth-18 "
            "adjudication of gate (1) alone, one miss per random game: "
            "60 of 60 held (Wilson lower bound 0.940, just under the 0.95 bar on "
            "its own; gate (3) closes it for every moment actually shown). 41 more "
            "sampled misses were owned by another label, so precedence matters."
        ),
        limitations=(
            "Knights and bishops leaving the back rank in the first 15 moves only.",
            "The 'not learned yet' reading is from game data; the child's own "
            "reflection answers replace it.",
        ),
    ),
    "concept:coached_development": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref="docs/detectors_speak_scope.md",
        rationale=(
            "Board-verifier adjudication, which the threshold lock permits "
            "and where it refuses a model by name: on 286 of 286 fires a "
            "knight or bishop of the player's had left its own home square, "
            "Wilson lower bound 98.7%. The verifier is independent of the "
            "detector -- it also found 685 positions where the concept was "
            "present and the detector stayed silent."
        ),
        limitations=(
            "Caption grade only; it may add a sentence, never set a plan.",
            "The correction half is not authorized on its own: against a "
            "fresh depth-18 look it held 53 of 60, under the 95% bar, so it "
            "speaks only behind a serve-time verification of the claim.",
        ),
    ),
    "concept:endgame_king_centralization": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref="docs/detectors_speak_scope.md",
        rationale=(
            "Board-verifier adjudication: the king steps towards the middle "
            "on 100% of fires, and on the 80 fires with 12 pieces or fewer "
            "remaining the claim held 80 of 80."
        ),
        limitations=(
            "Caption grade only; it may add a sentence, never set a plan.",
            "AUTHORIZED ONLY WITH THE PIECE-COUNT GATE. 42 of 122 fires occur "
            "with 13 to 21 pieces on the board, where walking the king to the "
            "middle is not endgame technique but a way to get mated. No "
            "wording fixes that; the gate lives in "
            "services/caption_concept_sentences.py and the detector must stay "
            "silent above the limit.",
        ),
    ),
    "concept:endgame_create_passed_pawn": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref="docs/detectors_speak_scope.md",
        rationale=(
            "Board-verifier adjudication 2026-10-18: on 129 of 129 fires a "
            "pawn of the player's ended the move with no enemy pawn on its "
            "file or either neighbour ahead of it, and did not have one "
            "before. Wilson lower bound 97.1%."
        ),
        limitations=(
            "Caption grade only; it may add a sentence, never set a plan.",
            "The correction half speaks only behind the serve-time check in "
            "services/caption_concept_corrections.py.",
        ),
    ),
    "concept:endgame_active_rook": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/verified_puzzle_detector_data_lock_2026_08_30.md",
        rationale=(
            "The stored best rook move changed an inactive rook into one on an "
            "open file or the seventh rank in the canonical endgame phase."
        ),
        limitations=("Positive application only; blind semantic review pending.",),
    ),
    "concept:endgame_stop_promotion": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/verified_puzzle_detector_data_lock_2026_08_30.md",
        rationale=(
            "The stored best move captured or physically blockaded an advanced "
            "enemy passed pawn."
        ),
        limitations=("Positive application only; blind semantic review pending.",),
    ),
    "concept:endgame_opposition": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref="docs/detectors_speak_scope.md",
        rationale=(
            "Board-verifier adjudication 2026-10-18: on 52 of 52 fires the "
            "king stepped to face the enemy king with one square between "
            "them and the opponent to move. Wilson lower bound 93.1%."
        ),
        limitations=(
            "Caption grade only; it may add a sentence, never set a plan.",
            "The correction half speaks only behind the serve-time check in "
            "services/caption_concept_corrections.py.",
        ),
    ),
    "concept:endgame_lucena": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref=(
            "backend/data/corpus_snapshots/current_detector_fires_2026-08-30.json"
        ),
        rationale="A narrow rook-and-pawn bridge geometry is detected.",
        limitations=("Production opportunity coverage is extremely sparse.",),
    ),
    "concept:endgame_philidor": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref=(
            "backend/data/corpus_snapshots/current_detector_fires_2026-08-30.json"
        ),
        rationale="A narrow defensive rook geometry is detected.",
        limitations=("Production opportunity coverage is extremely sparse.",),
    ),
    "concept:concept_knight_outpost": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref="docs/detectors_speak_scope.md",
        rationale=(
            "Board-verifier adjudication 2026-10-18: on 94 of 94 fires a "
            "knight landed where no enemy pawn can ever attack it and one "
            "of the player's own pawns defends it. Wilson lower bound "
            "96.1%."
        ),
        limitations=(
            "Caption grade only; it may add a sentence, never set a plan.",
            "The correction half speaks only behind the serve-time check in "
            "services/caption_concept_corrections.py.",
        ),
    ),
    "concept:concept_rook_open_file": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref="docs/detectors_speak_scope.md",
        rationale=(
            "Board-verifier adjudication: on 202 of 202 fires a rook of the "
            "player's reached a file carrying none of the player's own pawns. "
            "Wilson lower bound 98.1%. An earlier 57% reading was a fault in "
            "the sentence under test, not in the detector: it demanded a file "
            "with no pawns of EITHER colour, and of 121 fires 64% were fully "
            "open and 36% half-open, with not one friendly pawn on the file."
        ),
        limitations=(
            "Caption grade only; it may add a sentence, never set a plan.",
            "The sentence must say none of YOUR pawns, never no pawns.",
        ),
    ),
    "concept:concept_rook_seventh": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref="docs/detectors_speak_scope.md",
        rationale=(
            "Board-verifier adjudication 2026-10-18, which the threshold lock "
            "permits and where it refuses a model by name: on 399 of 399 "
            "fires a rook of the player's reached the rank their opponent's "
            "pawns start on. Wilson lower bound 99.0%. The verifier is "
            "independent -- it also found 1,187 positions where the concept "
            "was present and the detector stayed silent."
        ),
        limitations=(
            "Caption grade only; it may add a sentence, never set a plan.",
            "The correction half speaks only behind the serve-time check in "
            "services/caption_concept_corrections.py.",
        ),
    ),
    "concept:concept_central_pawn_break": Authorization(
        grade=QualityGrade.CAPTION,
        evidence_ref="docs/detectors_speak_scope.md",
        rationale=(
            "Board-verifier adjudication: on 177 of 177 fires the move was a "
            "pawn of the player's moving on the c-f files. Wilson lower bound "
            "97.9%."
        ),
        limitations=(
            "Caption grade only; it may add a sentence, never set a plan.",
            "AUTHORIZED ONLY WITH THE PAWN-CONTACT GATE. Only 55 of 177 fires "
            "have enemy pawns in contact, so the word break overclaims for "
            "the rest; the gate lives in "
            "services/caption_concept_sentences.py.",
            "KNOWN GAP: the gate asks whether enemy pawns meet the pawn after "
            "the move, and a capture removes the pawn it met, so dxe4 and its "
            "kind stay silent although a capture in the centre is the "
            "clearest break there is. Counting captures changes the measured "
            "population, so it needs its own evidence first.",
        ),
    ),
    "concept:concept_minority_attack": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/verified_puzzle_detector_data_lock_2026_08_30.md",
        rationale=(
            "The stored best move is recognized by the canonical middlegame "
            "pattern source as a minority-attack pawn push."
        ),
        limitations=("Positive-only candidate; blind positional review pending.",),
    ),
    "concept:concept_iqp": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/verified_puzzle_detector_data_lock_2026_08_30.md",
        rationale=(
            "The stored best move is recognized by the canonical middlegame "
            "pattern source as play specific to an isolated queen-pawn structure."
        ),
        limitations=("Positive-only candidate; blind positional review pending.",),
    ),
    "concept:concept_luft": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/verified_puzzle_detector_data_lock_2026_08_30.md",
        rationale=(
            "The stored best move is recognized by the canonical middlegame "
            "pattern source as creating an escape square for the king."
        ),
        limitations=("Positive-only candidate; blind positional review pending.",),
    ),
    "concept:concept_prophylactic_king_tuck": Authorization(
        grade=QualityGrade.SHADOW,
        evidence_ref="docs/verified_puzzle_detector_data_lock_2026_08_30.md",
        rationale=(
            "The stored best move is recognized by the canonical middlegame "
            "pattern source as a narrow preventive king tuck."
        ),
        limitations=(
            "This is not authorization for the broader prophylaxis concept.",
            "Positive-only candidate; blind positional review pending.",
        ),
    ),
    # Known unsafe claims do not need to execute in normal product paths.
    "concept:endgame_rule_of_square": Authorization(
        grade=QualityGrade.DISABLED,
        evidence_ref="docs/rule_of_square_consolidation_implementation_2026_08_27.md",
        rationale=(
            "Canonical legal-race truth is implemented and all consumers are "
            "adapters, but the production scan found only five eligible positions "
            "and all five belong to one game."
        ),
        limitations=(
            "Needs the locked review counts across independent games and source units "
            "before reconsideration.",
        ),
    ),
    "legacy_endgame:rule_of_square": Authorization(
        grade=QualityGrade.DISABLED,
        evidence_ref="docs/rule_of_square_consolidation_implementation_2026_08_27.md",
        rationale=(
            "The legacy surface is now a thin adapter over canonical legal-race "
            "truth; production evidence is still too sparse for authorization."
        ),
        limitations=(
            "Needs the locked review counts across independent games and source units "
            "before reconsideration.",
        ),
    ),
    "principle:END_RULE_OF_SQUARE": Authorization(
        grade=QualityGrade.DISABLED,
        evidence_ref="docs/rule_of_square_consolidation_implementation_2026_08_27.md",
        rationale=(
            "The caption predicate now consumes canonical legal-race truth, including "
            "immediate captures; production evidence is still too sparse for authorization."
        ),
        limitations=(
            "Needs the locked review counts across independent games and source units "
            "before reconsideration.",
        ),
    ),
    "brain:trapped_piece_detector": Authorization(
        grade=QualityGrade.DISABLED,
        evidence_ref="docs/trapped_piece_detector_implementation_2026_08_27.md",
        rationale=(
            "The turn-order defect is fixed and Chess Brain now adapts canonical "
            "move-causal trapped-piece truth, but independent semantic precision "
            "and recall are not established."
        ),
        limitations=(
            "No stable trapped-piece opportunity denominator.",
            "The seven post-gate production candidates still need blinded review.",
        ),
    ),
    "brain:king_safety_detector": Authorization(
        grade=QualityGrade.DISABLED,
        evidence_ref="docs/king_safety_detector_implementation_2026_08_28.md",
        rationale=(
            "Broad post-move geometry was replaced with canonical board-state facts, "
            "a best-move issue-set counterfactual, a consequence floor and an endgame "
            "gate; independent semantic precision and recall are not established."
        ),
        limitations=(
            "The 90 residual production candidates still need blinded review.",
            "No independent king-safety opportunity denominator exists.",
        ),
    ),
}


def gap_quality_id(pattern: str, subtype: Optional[str]) -> str:
    return f"gap:{pattern}:{subtype or '*'}"


def shape_quality_id(pattern_id: str) -> str:
    return f"shape:{pattern_id}"


def principle_quality_id(principle_id: str) -> str:
    return f"principle:{principle_id}"


def concept_quality_id(skill_id: str) -> str:
    return f"concept:{skill_id}"


def brain_quality_id(detector_id: str) -> str:
    return f"brain:{detector_id}"


def observation_concept_quality_id(concept_id: str) -> str:
    return f"observation_concept:{concept_id}"


# Authorizations earned by a recorded measurement rather than by a reviewed
# packet. services/detector_evidence.py registers these at import time, each
# carrying the label set, sample size, score and date that bought the grade.
# They are consulted AFTER the hand-written table, so a reviewed decision
# always beats an automatic promotion and can be used to demote one.
_MEASURED: Dict[str, Authorization] = {}


def register_measured_authorization(quality_id: str,
                                    authorization: Authorization) -> None:
    """Record a grade earned by measurement. Never overrides an explicit one."""
    if not isinstance(authorization, Authorization):
        raise TypeError("expected an Authorization")
    if not str(authorization.evidence_ref or "").strip():
        raise ValueError(
            "a measured authorization must name its evidence: %s" % quality_id)
    _MEASURED[str(quality_id)] = authorization


def measured_authorizations() -> Dict[str, Authorization]:
    return dict(_MEASURED)


def get_authorization(quality_id: str) -> Authorization:
    if str(quality_id).startswith("concept:endgame_curriculum__"):
        return _EXACT_ENDGAME_CURRICULUM
    explicit = _AUTHORIZATIONS.get(quality_id)
    if explicit is not None:
        return explicit
    return _MEASURED.get(quality_id, _UNKNOWN)


def explicit_authorizations() -> Dict[str, Authorization]:
    return dict(_AUTHORIZATIONS)


def grade_for(quality_id: str) -> QualityGrade:
    return get_authorization(quality_id).grade


# Detectors whose RUNTIME OUTPUT has never been verified against the contract
# their grade was awarded for.
#
# A grade reviews a DEFINITION. It cannot review code that has never run. The
# two came apart on 2026-11-30: all 48 concept detectors are driven by
# coach_memory.record_concept_applications_from_game, which no production path
# called -- its only mention in routes/coach_play.py is inside a comment.
# coach_memory held 0 documents with skill_grades. Eleven of those detectors
# were nonetheless at CAPTION grade, so simply wiring the recorder would have
# let eleven unverified detectors speak on the strength of a grade awarded to
# code that had never executed.
#
# An id leaves this set when, and only when, someone has read what it actually
# emits on real games against its canonical FIRE and MUST NOT FIRE clauses.
# While it is in the set it reaches NO surface, whatever its grade, including
# DIAGNOSTIC -- the point is that nothing downstream consumes it by accident.
RUNTIME_UNVALIDATED: frozenset = frozenset({
    # The 48 concept detectors, newly connected 2026-11-30. Graded long ago,
    # never run in production. See docs/detector_programme/.
    "concept:coached_development",
    "concept:concept_central_pawn_break",
    "concept:concept_iqp",
    "concept:concept_knight_outpost",
    "concept:concept_luft",
    "concept:concept_minority_attack",
    "concept:concept_prophylactic_king_tuck",
    "concept:concept_rook_open_file",
    "concept:concept_rook_seventh",
    "concept:defend_fried_liver",
    "concept:defend_scholars_mate",
    "concept:endgame_active_rook",
    "concept:endgame_create_passed_pawn",
    "concept:endgame_king_centralization",
    "concept:endgame_lucena",
    "concept:endgame_opposition",
    "concept:endgame_philidor",
    "concept:endgame_rule_of_square",
    "concept:endgame_stop_promotion",
    "concept:mate_kq_vs_k",
    "concept:mate_kr_vs_k",
    "concept:opening_castling",
    "concept:opening_center",
    "concept:opening_development_with_tempo",
    "concept:opening_plan_play",
    "concept:opening_play",
    "concept:opening_sound_deviation",
    "concept:trap_detection",
    # The chess_brain registry: registered, never dispatched, zero stored
    # output ever. Mohit 2026-11-30: do not activate tilt, impulse or
    # time-trouble for players until definition AND measurement are validated.
    "brain:hanging_piece_detector",
    "brain:king_safety_detector",
    "brain:trapped_piece_detector",
})


def runtime_validated(quality_id: str) -> bool:
    """Has this detector's actual output ever been checked?

    False does not mean the detector is wrong. It means nobody has looked at
    what it emits, so it may not reach a player yet.
    """
    return str(quality_id) not in RUNTIME_UNVALIDATED


def is_authorized(quality_id: str, surface: QualitySurface | str) -> bool:
    surface = QualitySurface(surface)
    grade = grade_for(quality_id)
    if not runtime_validated(quality_id):
        # Both halves are required. A reviewed definition plus unverified
        # output is not a detector anyone may act on.
        return False
    if surface == QualitySurface.DIAGNOSTIC:
        return grade != QualityGrade.DISABLED
    if surface == QualitySurface.CAPTION:
        return grade in (QualityGrade.CAPTION, QualityGrade.PLAN)
    # Plans, mastery claims and persistent coaching prompts need Plan-grade.
    return grade == QualityGrade.PLAN


def enforcement_enabled() -> bool:
    """Whether Shadow authorization is enforced on product output.

    Fail closed by default so Shadow output cannot silently influence players.
    Explicitly Disabled IDs remain blocked in either mode.
    """
    return os.environ.get(
        "DETECTOR_QUALITY_GATE_ENFORCED", "true"
    ).lower() == "true"


def mastery_strict_evidence_enabled() -> bool:
    """Whether strict per-event proof is required to move concept mastery.

    Deliberately NOT DETECTOR_QUALITY_GATE_ENFORCED. That flag defaults to
    true here and is set true in docker-compose, because it guards a
    different thing: whether Shadow-grade detectors may reach players. It is
    already on in production.

    Reusing it would mean this feature ships enabled, and the strict path
    currently admits nothing -- `proof.authority` exists on 0 of the 110,190
    stored pattern events -- so mastery would stop moving for every user the
    moment it deployed, silently, because the summary just reports zeros.

    This switch is off until a principle quality_id is actually promoted and
    games have been re-rendered so that proof exists.
    """
    return os.environ.get("MASTERY_STRICT_EVIDENCE", "false").lower() == "true"


def can_influence(quality_id: str, surface: QualitySurface | str) -> bool:
    grade = grade_for(quality_id)
    if grade == QualityGrade.DISABLED:
        return False
    if not enforcement_enabled():
        return True
    return is_authorized(quality_id, surface)


def authorized_gap_subtypes(pattern: str) -> Tuple[str, ...]:
    prefix = f"gap:{pattern}:"
    return tuple(
        quality_id[len(prefix):]
        for quality_id, auth in _AUTHORIZATIONS.items()
        if quality_id.startswith(prefix)
        and auth.grade == QualityGrade.PLAN
        and not quality_id.endswith(":*")
    )


def topic_can_be_planned(pattern: str) -> bool:
    """Whether a focus on this topic would survive the plan-surface gate.

    The picker asks this before choosing a topic. It used not to, and the
    two halves disagreed: the ranking would hand someone `threat_awareness`
    because that is what their games showed, the focus document was written,
    and then every plan-surface reader refused it because the detector behind
    it is only graded `shadow`.

    Nothing errored. The user simply had a focus nobody would act on, and the
    Home page -- which treats "no usable focus" as "I have not seen you play
    yet" -- told a player with 52 analysed games to go and play a game or two.
    Measured 2026-09-17: 11 accounts in that state, every one of them with
    analysed games.

    With enforcement off, everything is plannable and this is a no-op, which
    matches what `focus_document_is_authorized` does with an unstamped
    document.
    """
    if not enforcement_enabled():
        return True
    return bool(authorized_gap_subtypes(pattern))


def sanitize_plan_observation(observation: Mapping[str, Any]) -> Dict[str, Any]:
    """Return a plan-safe observation while retaining shadow diagnostics.

    Neutral engine facts remain available. Detector-derived gap/concept fields
    are copied into detector_quality_shadow when they lack Plan authority,
    then removed from the fields consumed by focus/strength aggregation.
    """
    safe = dict(observation)
    shadow: Dict[str, Any] = dict(safe.get("detector_quality_shadow") or {})

    from services.cognitive_gap_subtypes import king_label_is_backed

    if not king_label_is_backed(safe):
        # An old stored king label is not Plan evidence whatever its grade.
        # Dropped as re-deriving would drop it: the subtype only.
        shadow["unbacked_subtype"] = safe.get("subtype")
        safe["subtype"] = None
    pattern = safe.get("missed_pattern")
    subtype = safe.get("subtype")
    if pattern:
        quality_id = gap_quality_id(str(pattern), str(subtype) if subtype else None)
        if not can_influence(quality_id, QualitySurface.PLAN):
            shadow["gap"] = {
                "quality_id": quality_id,
                "missed_pattern": pattern,
                "subtype": subtype,
                "severity": safe.get("severity"),
                "grade": grade_for(quality_id).value,
            }
            safe["missed_pattern"] = None
            safe["subtype"] = None
            safe["severity"] = None

    pattern_id = safe.get("tactical_pattern_executed")
    if pattern_id:
        quality_id = shape_quality_id(str(pattern_id))
        if not can_influence(quality_id, QualitySurface.PLAN):
            shadow["tactical_pattern_executed"] = {
                "quality_id": quality_id,
                "pattern_id": pattern_id,
                "grade": grade_for(quality_id).value,
            }
            safe["tactical_pattern_executed"] = None

    concept_id = safe.get("concept_used")
    if concept_id:
        quality_id = observation_concept_quality_id(str(concept_id))
        if not can_influence(quality_id, QualitySurface.PLAN):
            shadow["concept_used"] = {
                "quality_id": quality_id,
                "concept_id": concept_id,
                "grade": grade_for(quality_id).value,
            }
            safe["concept_used"] = None

    if shadow:
        safe["detector_quality_shadow"] = shadow
    return safe


def quality_id_for_focus_document(focus: Mapping[str, Any]) -> Optional[str]:
    explicit = focus.get("detector_quality_id")
    if explicit:
        return str(explicit)
    # Compatibility for the already-built, versioned PIC focus document.
    if (
        focus.get("focus_kind") == "piece_safety/simple_hang"
        and focus.get("diagnosis_detector_id")
        == "move_observation.simple_hang.v16_plus"
    ):
        return gap_quality_id("piece_safety", "simple_hang")
    return None


def focus_document_is_authorized(focus: Mapping[str, Any]) -> bool:
    quality_id = quality_id_for_focus_document(focus)
    if not quality_id:
        return not enforcement_enabled()
    return can_influence(quality_id, QualitySurface.PLAN)


def filter_authorized_events(
    events: Iterable[Mapping[str, Any]],
    *,
    id_field: str,
    namespace: str,
    surface: QualitySurface | str,
) -> Tuple[list[Dict[str, Any]], list[Dict[str, Any]]]:
    """Split events into authorized and shadow lists without losing evidence."""
    allowed: list[Dict[str, Any]] = []
    shadow: list[Dict[str, Any]] = []
    for event in events:
        copied = dict(event)
        detector_id = copied.get(id_field)
        quality_id = f"{namespace}:{detector_id}" if detector_id else ""
        copied["detector_quality_id"] = quality_id or None
        copied["detector_quality_grade"] = grade_for(quality_id).value
        if quality_id and is_authorized(quality_id, surface):
            allowed.append(copied)
        else:
            shadow.append(copied)
    return allowed, shadow
