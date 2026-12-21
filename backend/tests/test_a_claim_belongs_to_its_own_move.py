"""A claim true somewhere must not be re-attached to a move it is false of.

Both false chess claims in the paid run on 110 real answers (21 Dec, 38
students) were this one fault, and both are reproduced here from the row the
run actually used. The checker asked "is this claim true?" and never "true of
the move this sentence is about?":

  #3   game 211df4c9, move 45 -- "Then your opponent can play Rb3+, a fork."
       Rb3+ IS legal there and does give check. It is the opponent's third
       move in the engine's line, not the reply: by then the knight has walked
       d4-c2-a3 and stopped guarding b3. Played at once, Nxb3 takes the rook.
  #102 game 4c0af196, move 11 -- "Ng4 was better ... while your opponent can
       still take the knight on h7 with Qxh7." True after the move he PLAYED,
       where a knight of his stands on h7. After Ng4 that square holds White's
       own knight and Qxh7 is not a legal move at all.

The second half of the file is the other side of the bar: the phrasings that
have to stay clean, or the fix buys a refusal rate instead of truth.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.coach_chat import facts_from_stored, violations_in  # noqa: E402

# The rows as the review stored them. Both FENs and both engine lines are the
# run's own; nothing here is invented except the wording under test.
RB3_AT_PLY_FIVE = {
    "fen_before": "8/2k5/8/1P6/pr1N1PP1/4K3/8/8 w - - 0 45",
    "move": "g5", "cp_loss": 60, "evaluation": "inaccuracy", "best_move": "Nc2",
    "candidates": [{"move_san": "g5", "eval_cp": -120},
                   {"move_san": "Nc2", "eval_cp": -60}],
    "pv_after_played": ["a3", "Nc2", "Rxb5", "Nxa3", "Rb3+", "Ke4", "Rxa3", "Kf5"],
    "pv_after_best": ["Rxb5", "Nd4", "Rb2"]}

QXH7_BELONGS_TO_THE_OTHER_MOVE = {
    "fen_before": "r1bqk1r1/pp3p1N/2n1pnpQ/2p5/8/8/PPP1PPPP/RN2KB1R b KQq - 0 11",
    "move": "Nxh7", "cp_loss": 180, "evaluation": "mistake", "best_move": "Ng4",
    "candidates": [{"move_san": "Nxh7", "eval_cp": -180},
                   {"move_san": "Ng4", "eval_cp": 0}],
    "pv_after_played": ["Qxh7", "Ke7", "Qh3"], "pv_after_best": []}


def _held(row, said):
    facts = facts_from_stored(row)
    assert facts is not None, "the fixture row has to build facts"
    return [v["check"] for v in violations_in(
        said, question="Why was this a mistake?", briefing="", facts=facts,
        read=None, pos=None, reveal=True)]


def test_the_two_false_claims_from_the_run_are_refused():
    assert "not_the_reply" in _held(
        RB3_AT_PLY_FIVE,
        "g5 was a mistake. Then your opponent can play Rb3+, a fork. "
        "Nc2 was the move."), "#3"
    assert "claim_on_another_board" in _held(
        QXH7_BELONGS_TO_THE_OTHER_MOVE,
        "Nxh7 costs you a pawn after Qxh7, Ke7, and Qh3. Ng4 was better: it "
        "also hits the pawn on h2, while your opponent can still take the "
        "knight on h7 with Qxh7."), "#102"


def test_the_same_claim_about_the_right_move_is_not_refused():
    """Each refusal above is about ATTACHMENT, not about the words.

    Same sentence, same board, moved to the move it is true of: nothing held.
    Without this, a check that refuses everything would pass the test above.
    """
    assert _held(RB3_AT_PLY_FIVE,
                 "g5 was a mistake. Then your opponent can play a3.") == []
    assert _held(QXH7_BELONGS_TO_THE_OTHER_MOVE,
                 "Nxh7 costs you a pawn: they take the knight on h7 with "
                 "Qxh7.") == []


def test_the_phrasings_a_coach_needs_stay_clean():
    """The cost of the fix, held to what it has to be."""
    # The better move's own reply, out of its own line.
    assert _held(RB3_AT_PLY_FIVE, "Nc2 was the move. Then they play Rxb5 and "
                                  "the knight comes back to d4.") == []
    # "Instead of g5" names the move he played, and the sentence is about the
    # other one. The subject is the first move it names that it is FOR.
    assert _held(RB3_AT_PLY_FIVE, "Instead of g5, Nc2 was the move. Then they "
                                  "play Rxb5.") == []
    # Deeper in the engine's own line, where the board really does get there.
    assert _held(RB3_AT_PLY_FIVE, "Further on, Rxa3 wins the knight back.") == []
    # A sentence that names no reply has nothing to be wrong about.
    assert _held(QXH7_BELONGS_TO_THE_OTHER_MOVE,
                 "Ng4 also hits the pawn on h2.") == []


if __name__ == "__main__":                                 # pragma: no cover
    test_the_two_false_claims_from_the_run_are_refused()
    test_the_same_claim_about_the_right_move_is_not_refused()
    test_the_phrasings_a_coach_needs_stay_clean()
    print("ok")
