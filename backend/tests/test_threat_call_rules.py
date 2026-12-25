"""The threat call is made only when it is fair (services/threat_check.py).

Blind review, 25 Dec (COACHING_INTELLIGENCE/q6_rulings.json + q6_gr_blind.json):
on the 10 hardest boards the two raters called the stored "you missed their
threat" / "you answered their threat" unfair 7 times. Four rules, one test
each, plus the two gaps the review named: what "pass" means in check, and what
"answers" means when two things are attacked.

Positions are hand-built. The engine numbers in `threat_check` are written by
hand too: these tests are about the rules, not the search. The rule tests fail
on release-174 (a2272cd9b), where the board fact alone made the call.
"""
import os
import shutil
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.move_observation_deriver import derive_observations_for_game  # noqa: E402

# 1.d4 e5 2.Nf3 Bb4+ : a plain check, nothing else attacked.
CHECK_BEFORE = "rnbqkbnr/pppp1ppp/8/4p3/3P4/5N2/PPP1PPPP/RNBQKB1R b KQkq - 1 2"
# 1.e4 e5 2.Nf3 Nf6 : the e4 pawn is attacked.
PETROV_BEFORE = "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2"
# ...Qe5+ checks the king and hits the loose knight on g3. Kf2 answers both.
CHECK_ATTACK_BEFORE = "4k3/8/8/q7/8/6N1/8/4K3 b - - 0 1"
# ...Nc2 forks the rooks on a1 and e3. No move saves both, and White has no
# check to gain a move with (a check that does, like Re8+ with the e-file and
# eighth rank open, really saves both: all_safe counts it).
FORK_BEFORE = "7k/6pp/8/p3p3/1n6/4R3/8/R6K b - - 0 1"


def _tc(best=30, answer=30, other=-150, passed=-150, answers=(), in_check=False, plain=False):
    if plain:
        return {"v": 1, "depth": 14, "in_check": True, "plain_check": True}
    return {"v": 1, "depth": 14, "in_check": in_check, "plain_check": False,
            "best_cp": best, "answer_cp": answer, "other_cp": other,
            "pass_cp": None if in_check else passed, "answers": list(answers)}


def _obs(before, opp_uci, user_uci, evaluation, cp_loss, tc=None, number=3):
    board = chess.Board(before)
    opp_san = board.san(chess.Move.from_uci(opp_uci))
    board.push_uci(opp_uci)
    user = {"move_number": number, "move": board.san(chess.Move.from_uci(user_uci)),
            "move_uci": user_uci, "fen_before": board.fen(),
            "evaluation": evaluation, "cp_loss": cp_loss}
    if tc is not None:
        user["threat_check"] = tc
    rows = derive_observations_for_game(
        {"move_evaluations": [user],
         "opponent_move_evaluations": [{
             "move_number": number - 1, "move": opp_san, "move_uci": opp_uci,
             "fen_before": before, "evaluation": "good", "cp_loss": 0}]},
        game_id="g-threat-rules", user_id="u-threat-rules", user_color="white",
    )
    return rows[0]


def _call(obs):
    return ("handled" if obs["responded_to_threat"] else
            "missed" if obs["ignored_opponent_threat"] else None)


# ---- rule 1 ----------------------------------------------------------------
def test_a_plain_check_is_not_a_chance():
    # Any legal move gets out of a check: "you answered their threat" would
    # praise nothing (S03 g15 m53 in the review).
    obs = _obs(CHECK_BEFORE, "f8b4", "c2c3", "best", 0, _tc(plain=True))
    assert obs["opponent_previous"]["created_threat"] is True
    assert _call(obs) is None


# ---- rule 2 ----------------------------------------------------------------
def test_a_threat_that_costs_little_to_ignore_is_not_a_chance():
    # Ignoring it costs 0.6 of a pawn (best 40, pass -20): not a real threat.
    small = _tc(best=40, answer=30, passed=-20, answers=["b1c3", "d2d3"])
    assert _call(_obs(PETROV_BEFORE, "g8f6", "a2a3", "inaccuracy", 60, small)) is None
    assert _call(_obs(PETROV_BEFORE, "g8f6", "b1c3", "good", 10, small)) is None


def test_a_real_threat_is_still_called():
    real = _tc(best=40, answer=30, passed=-200, answers=["b1c3", "d2d3"])
    assert _call(_obs(PETROV_BEFORE, "g8f6", "a2a3", "inaccuracy", 60, real)) == "missed"
    assert _call(_obs(PETROV_BEFORE, "g8f6", "b1c3", "good", 10, real)) == "handled"


# ---- rule 3 ----------------------------------------------------------------
def test_missed_needs_an_answer_near_the_best_move():
    # The best answer is a whole pawn worse than the best move: answering was
    # not the right plan, so "you missed their threat" points at the wrong thing.
    far = _tc(best=40, answer=-60, passed=-200, answers=["b1c3"])
    assert _call(_obs(PETROV_BEFORE, "g8f6", "a2a3", "mistake", 120, far)) is None


# ---- rule 4 ----------------------------------------------------------------
def test_answered_needs_a_move_that_did_not_lose_a_pawn_elsewhere():
    # The knight-saving move that lost six pawns (S01 g33 m17): no praise.
    real = _tc(best=40, answer=30, passed=-200, answers=["b1c3", "d2d3"])
    assert _call(_obs(PETROV_BEFORE, "g8f6", "b1c3", "mistake", 150, real)) is None


# ---- gap a: in check, "pass" is the best move that leaves the attack -------
def test_in_check_the_cost_is_ignoring_the_attack_not_passing():
    # Kf2 gets out of check and guards g3. If the best move that only gets out
    # of check is just 0.4 pawn worse, the attack was not a real threat.
    small = _tc(best=0, answer=0, other=-40, in_check=True, answers=["e1f2"])
    assert _call(_obs(CHECK_ATTACK_BEFORE, "a5e5", "e1d1", "mistake", 300, small, number=2)) is None
    real = _tc(best=0, answer=0, other=-300, in_check=True, answers=["e1f2"])
    assert _call(_obs(CHECK_ATTACK_BEFORE, "a5e5", "e1d1", "mistake", 300, real, number=2)) == "missed"


# ---- gap b: two things attacked --------------------------------------------
def test_saving_one_rook_of_a_fork_is_not_answering_it():
    # Rf3 breaks the fork, so each KIND of threat is gone, but the a1 rook
    # still hangs. No move saves both: nothing is answered, nothing missed.
    fork = _tc(best=-400, answer=None, other=-400, passed=-900, answers=[])
    assert _call(_obs(FORK_BEFORE, "b4c2", "e3f3", "best", 0, fork, number=2)) is None
    assert _call(_obs(FORK_BEFORE, "b4c2", "h1g2", "mistake", 300, fork, number=2)) is None


def test_all_safe_wants_every_attacked_man_safe():
    from services.threat_check import all_safe

    board = chess.Board(FORK_BEFORE)
    board.push_uci("b4c2")
    prev = {"fen_before": FORK_BEFORE, "move_uci": "b4c2"}
    assert not any(all_safe(prev, board.fen(), m.uci()) for m in board.legal_moves)
    board = chess.Board(CHECK_ATTACK_BEFORE)
    board.push_uci("a5e5")
    prev = {"fen_before": CHECK_ATTACK_BEFORE, "move_uci": "a5e5"}
    assert all_safe(prev, board.fen(), "e1f2")
    assert not all_safe(prev, board.fen(), "e1d1")


# ---- no engine facts --------------------------------------------------------
def test_a_row_without_engine_facts_is_not_judged():
    # Unmeasured is never "missed" and never praised.
    assert _call(_obs(PETROV_BEFORE, "g8f6", "b1c3", "good", 10)) is None
    assert _call(_obs(PETROV_BEFORE, "g8f6", "a2a3", "inaccuracy", 60)) is None


# ---- the engine step ---------------------------------------------------------
def _engine_path():
    path = (os.environ.get("STOCKFISH_PATH") or os.environ.get("CHESSGURU_TEST_STOCKFISH")
            or shutil.which("stockfish"))
    return path if path and os.path.exists(path) else None


@pytest.mark.skipif(_engine_path() is None, reason="needs Stockfish (STOCKFISH_PATH or CHESSGURU_TEST_STOCKFISH)")
def test_annotate_game_stores_the_facts_the_rules_read():
    import chess.engine
    from services.threat_check import annotate_game

    # With a rook on h1 the game is level, so losing the knight shows.
    before = "4k3/8/8/q7/8/6N1/8/4K2R b - - 0 1"
    board = chess.Board(before)
    board.push_uci("a5e5")
    user = {"move_number": 2, "move": "Kd1", "move_uci": "e1d1", "fen_before": board.fen()}
    opp = {"move_number": 1, "move": "Qe5+", "move_uci": "a5e5", "fen_before": before}
    eng = chess.engine.SimpleEngine.popen_uci(_engine_path())
    try:
        assert annotate_game([user], [opp], "white", eng, depth=12) == 1
    finally:
        eng.quit()
    tc = user["threat_check"]
    assert tc["in_check"] is True and tc["plain_check"] is False
    assert "e1f2" in tc["answers"] and "e1d1" not in tc["answers"]
    # Kd1 loses the knight; Kf2 keeps it: ignoring the attack costs a lot.
    assert tc["answer_cp"] - tc["other_cp"] >= 200


@pytest.mark.skipif(_engine_path() is None, reason="needs Stockfish (STOCKFISH_PATH or CHESSGURU_TEST_STOCKFISH)")
def test_a_coach_game_gets_facts_and_threat_calls_again():
    # Coach games keep both sides in move_evaluations and have no opponent
    # list (tests/test_deriver_coach_shape_opponent_context.py). The going-
    # through adds the facts (routes/coach_play._promote_session_to_game), so
    # their threats are called again; without facts they would never be.
    import copy
    import json
    from pathlib import Path

    import chess.engine
    from services.threat_check import VERSION, annotate_game, needs_facts

    fixture = json.loads((Path(__file__).parent / "fixtures" / "coach_shape_opponent_context.json")
                         .read_text(encoding="utf-8"))
    colour = fixture["user_color"]
    rows = []
    for row in fixture["move_evaluations"] + fixture["opponent_move_evaluations"]:
        r = copy.deepcopy(row)
        r.pop("is_opponent_move", None)
        rows.append(r)
    rows.sort(key=lambda r: (r["move_number"], 0 if r["fen_before"].split()[1] == "w" else 1))
    assert needs_facts(rows, colour)
    eng = chess.engine.SimpleEngine.popen_uci(_engine_path())
    try:
        annotate_game(rows, [], colour, eng, depth=8)
    finally:
        eng.quit()
    assert not needs_facts(rows, colour)            # every student row is marked: resumable
    obs = derive_observations_for_game({"move_evaluations": rows}, game_id="coach_shape_fixture",
                                       user_id="u", user_color=colour)
    assert all(r["threat_check"]["v"] == VERSION for r in rows
               if r["fen_before"].split()[1] == colour[0])
    assert sum(1 for o in obs if o["responded_to_threat"] or o["ignored_opponent_threat"]) >= 1
