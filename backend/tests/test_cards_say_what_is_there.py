"""Points 4, 14, 15 and 17 to 20 of five whole games read on 2026-12-10."""
import asyncio
import json
import sys
from pathlib import Path

import chess
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from services.card_reason import mate_on_the_card, they_missed_mate  # noqa: E402
from services.caption_pipeline import MoveInputs  # noqa: E402
from services.distilled_caption_service import _good_caption  # noqa: E402
from services.narrator_claim_verifier import verify_caption  # noqa: E402


def _good(fen, san, user=True, best=None):
    board = chess.Board(fen)
    return _good_caption(MoveInputs(
        fen_before=fen, played_san=san, mover_is_user=user, best_move_san=best, move_history_san=[],
        mover_is_white=board.turn, user_color="white" if board.turn == user else "black",
        full_move_number=board.fullmove_number, allow_fresh_engine_verification=False))


# 14: bc67635a 22...Qa5. The card said only that the better move attacks a pawn.
def test_a_move_that_lets_them_force_mate_says_so():
    said = mate_on_the_card(
        "Qb2 was better — it attacks the pawn on a2.", -712, -9870,
        fen_before="r1b3k1/pp1p3p/8/2Bp2pB/5p2/2qP4/P4PPP/2RQ1K1R b - - 1 22",
        played_san="Qa5", best_san="Qb2", pv_after_played=["Qb3", "d6", "Qxd5+"])
    assert said[0] == "Qa5 lets them force mate, and Qb3 starts it. Qb2 was better."


def test_a_lesson_about_the_move_itself_is_kept_over_a_long_mate():
    assert mate_on_the_card(
        "Qa5 allows a fork: their queen attacks two pieces at once.", -712, -9870,
        fen_before="r1b3k1/pp1p3p/8/2Bp2pB/5p2/2qP4/P4PPP/2RQ1K1R b - - 1 22",
        played_san="Qa5", best_san="Qb2", pv_after_played=["Qb3"]) is None


# 15: bc67635a 23.Bd4 and 39.Qg7+. Both cards were empty.
@pytest.mark.parametrize("fen, played, best, before, after", [
    ("r1b3k1/pp1p3p/8/q1Bp2pB/5p2/3P4/P4PPP/2RQ1K1R w - - 2 23", "Bd4", "Qb3", 9870, 726),
    ("7R/p2k4/1p5Q/1q1p1b2/8/2B2p2/4rP1P/2R3K1 w - - 6 39", "Qg7+", "Qf6", 9820, 741),
])
def test_their_missed_mate_is_never_an_empty_card(fen, played, best, before, after):
    said, arrows = they_missed_mate(best, fen_before=fen, played_san=played,
                                    before_cp=before, after_cp=after, loss=before - after)
    assert said.startswith(f"Your opponent missed a forced mate: {best} starts it.")
    assert arrows


@pytest.mark.parametrize("before, after, loss", [
    (-9870, 726, 0),        # the mate was the student's
    (9870, 9820, 50),       # still a mate
    (9870, 726, 0),         # the loss tells another story
    (None, 726, 9000),
])
def test_their_missed_mate_needs_the_scores_to_agree(before, after, loss):
    assert they_missed_mate(
        "Qb3", fen_before="r1b3k1/pp1p3p/8/q1Bp2pB/5p2/3P4/P4PPP/2RQ1K1R w - - 2 23",
        played_san="Bd4", before_cp=before, after_cp=after, loss=loss) is None


# 17
def test_the_only_legal_move_is_not_the_best_of_them():
    fen = "R5k1/3r1ppp/8/8/8/8/8/K7 b - - 0 1"
    said = _good(fen, "Rd8")[1]
    assert said == "You were in check, and Rd8 was your only legal move."
    # The sentence check read "only legal move" as a claim about the reply.
    assert not verify_caption(said, {"fen_before": fen, "move_san": "Rd8", "is_user_move": True})


def test_the_best_of_a_few_is_said_only_when_it_was():
    fen = "R5k1/3r1pp1/8/8/8/8/8/K7 b - - 0 1"
    assert _good(fen, "Kh7")[1] == "You were in check, with only two legal moves. You chose Kh7."
    assert _good(fen, "Kh7", best="Kh7")[1].endswith("Kh7 was the best of them.")


@pytest.mark.parametrize("san, how", [
    ("Kf1", "moves your king out of check"), ("Be2", "blocks the check"),
    ("Qxe5", "takes the piece that gave check")])
def test_how_a_check_was_answered(san, how):
    assert _good("6k1/8/8/4r3/3Q4/3B4/8/4K2R w - - 0 1", san)[1] == f"{san} {how}."


# 18: 442eac7e 3.Nxe5 told the student "The punisher will play Nxe4 next".
def _trap_card(moves, user_color):
    from services.caption_pipeline import update_trap_recognition_state
    user_moved = (len(moves) % 2 == 1) == (user_color == "white")
    record = update_trap_recognition_state(
        played_san_so_far=moves, move_san=moves[-1], is_user=user_moved,
        user_color=user_color, full_move_number=(len(moves) + 1) // 2, active_trap=None,
        active_trap_setup_completed_by_user=False, active_trap_step_cursor=0)[0]
    return record


def test_a_trap_warning_knows_whose_move_is_next():
    cfg = json.loads((ROOT / "data/captions/R_PROMOTED_trap_setup.json").read_text("utf8"))
    words = cfg["variants"]
    assert "punisher" not in "".join(words.values())
    picks = {v["variant"]: v.get("when", {}) for v in cfg["select_variant"]}
    assert picks["victim_next"]["this_move_by_user"] is False
    assert "Be careful with {trap_next_expected_move}" in words["victim_next"]
    petrov = _trap_card(["e4", "e5", "Nf3", "Nf6", "Nxe5"], "black")
    assert petrov["next_expected_move"] == "Nxe4" and not petrov["next_move_is_the_defense"]
    # 3...d5 is how the Fried Liver is met, so nobody is warned off it.
    liver = _trap_card(["e4", "e5", "Nf3", "Nc6", "Bc4", "Nf6", "Ng5"], "black")
    assert liver["next_expected_move"] == "d5" and liver["next_move_is_the_defense"]


# 20
@pytest.mark.parametrize("fen, san, said", [
    ("6k1/3r1ppp/8/8/8/8/8/R5K1 w - - 0 1", "Ra8+",
     "Ra8+ is check. You have only one legal move: Rd8."),
    ("8/8/8/8/8/1q6/8/k2K4 b - - 0 1", "Qb1+",
     "Qb1+ is check. You have to move your king to e2 or d2."),
    ("6k1/8/8/8/8/4q3/8/R5K1 b - - 0 1", "Qe1+",
     "Qe1+ is check. You can move your king or take the queen with your rook. "
     "Look at each one before you pick."),
    ("4r1k1/8/8/8/8/8/3N1PPP/R5K1 b - - 0 1", "Re1+",
     "Re1+ is check. You can block with your knight or take the rook with your rook. "
     "Look at each one before you pick."),
])
def test_their_check_names_the_real_ways_out(fen, san, said):
    assert _good(fen, san, user=False) == ("opp_check", said)


@pytest.mark.parametrize("line, ends", [
    (["Qa8+", "Ng8", "Qxg8#"], ": the line ends with Qxg8, checkmate"),
    (["Qa8+", "Ng8"], ""), ([], ""), (["not a move"], "")])
def test_a_forced_mate_says_how_it_ends(line, ends):
    from services.tactic_caption import _how_it_ends
    board = chess.Board("7k/4n1pp/8/8/2B5/8/6PP/Q5K1 w - - 0 1")
    assert _how_it_ends(board, line) == ends


# 4: a51c794e 16...Bxc5 said "Pins the pawn on f2" about the rook it took.
def test_a_capture_is_read_before_the_line_it_lands_on(monkeypatch):
    from services import caption_pipeline
    from services.game_decryption_v5_service import generate_game_decryption_v5
    from tests.test_card_reason import _NoRows
    monkeypatch.setattr(caption_pipeline, "_DISTILLED_CAPTIONS_ENABLED", True)
    cards = asyncio.run(generate_game_decryption_v5(
        "1. g4 d5 2. Bg2 Bxg4 3. Nf3 Bxf3 4. exf3 *", "white", [], "u1", _NoRows(),
        game_id="g1", opponent_move_evaluations=[], persist_learning_side_effects=False,
        allow_llm_polish=False))
    card = next(c for c in cards if c["move_san"] == "Bxf3")
    assert card["caption"].startswith("Bxf3 takes your knight, but your pawn and your bishop")
