"""The four product bugs the S11 day-2/day-3 board check found.

Source: chessguru_tasks FOUNDATION/m9/9G/S11_claims_check.md, rows 1, 2, 4
and 11. Every one of them is a case of the page SAYING something the board
does not support, so each test fixes the claim to a real position and fails
if the claim comes back.

Run:
    python -m pytest backend/tests/test_s11_claims_fixes.py -q
"""
from __future__ import annotations

import os
import sys

import chess
import chess.engine

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import coach_plan_service as cp  # noqa: E402
from services import daily_plan as dp  # noqa: E402
from services.game_coach_review import _opening_chooser, compose_story  # noqa: E402

FORK = "gap:missed_tactic:missed_fork"
KING = "gap:king_safety:ignored_king_attack"


class ScoredEngine:
    """Scores the moves in `scores` (uci -> cp, mover's view), the rest 0."""

    def __init__(self, scores):
        self.scores = scores

    def analyse(self, board, limit, multipv=1):
        me = board.turn
        return [{"score": chess.engine.PovScore(chess.engine.Cp(self.scores.get(mv.uci(), 0)), me),
                 "pv": [mv]}
                for mv in board.legal_moves]


def _obs(qid, fen, uci, gid="g1"):
    pattern, subtype = qid.split(":")[1], qid.split(":")[2]
    return {"game_id": gid, "ply": 20, "missed_pattern": pattern, "subtype": subtype,
            "eval_before": 0, "fen_before": fen, "move_uci": uci, "time_spent_seconds": 30}


_GAME = {"outcome": "loss", "user_color": "white", "played_at": "2026-12-13", "pgn": ""}


# ---------------------------------------------------------------------------
# Row 4: the opening story named the side the student was playing AGAINST.
# S11 was White in a King's Indian (E73 Averbakh) and the card read
# "You played the King's Indian Defense well."
# ---------------------------------------------------------------------------
def _evals():
    row = {"move_number": 8, "move": "b4", "cp_loss": 300, "best_move": "d4",
           "fen_before": chess.STARTING_FEN, "eval_before": 20, "eval_after": -280,
           "evaluation": "blunder", "cognitive_gap": "piece_safety"}
    return [row]


def test_row4_white_against_a_black_opening_is_not_credited_with_it():
    out = compose_story(_evals(), "0-1", "white", "King's Indian Defense")
    assert out is not None
    opener = out["opener"]
    assert "against the King's Indian Defense" in opener
    assert "You played the King's Indian Defense" not in opener


def test_row4_the_side_that_chose_it_still_played_it():
    out = compose_story(_evals(), "0-1", "black", "King's Indian Defense")
    assert "You played the King's Indian Defense" in out["opener"]


def test_row4_a_variation_is_read_as_its_family():
    """The bug under the bug: opening_side answers about the NAME it is given,
    and a variation inside an opening is the other player's choice. Asked
    about the full name it calls the Averbakh White's, which is the very game
    this came from."""
    from services.opening_coach import opening_side

    assert opening_side("King's Indian Defense, Averbakh Variation") == "white"
    assert _opening_chooser("King's Indian Defense, Averbakh Variation") == "black"
    assert _opening_chooser("Ruy Lopez, Berlin Defense") == "white"


def test_row4_an_opening_neither_side_chooses_credits_neither():
    out = compose_story(_evals(), "0-1", "white", "Four Knights Game")
    opener = out["opener"]
    assert _opening_chooser("Four Knights Game") is None
    assert "This game was a Four Knights Game" in opener
    assert "You played" not in opener


# ---------------------------------------------------------------------------
# Row 2: "Missing forks" showed Rxf6, a rook taking a rook. The fork was
# Qg8+. Both won by about the same, so the engine's pick decided which one
# was shown -- and it is not stable between two moves that win equally.
#
# Here: Nc7+ forks the king on e8 and the rook on a8. Nd6+ is a check and
# nothing else. Nd6+ is scored best, Nc7+ 5cp behind, so both are accepted
# answers and the old code would have shown Nd6+ under "Missing forks".
# ---------------------------------------------------------------------------
FORK_FEN = "r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1"


def test_row2_the_board_facts_this_test_rests_on():
    b = chess.Board(FORK_FEN)
    assert chess.Move.from_uci("b5c7") in b.legal_moves
    assert chess.Move.from_uci("b5d6") in b.legal_moves
    assert len(cp.pattern_targets(b, "b5c7", "fork", chess.WHITE)) == 2
    assert len(cp.pattern_targets(b, "b5d6", "fork", chess.WHITE)) == 1


def test_row2_the_move_shown_under_fork_is_the_move_that_forks():
    m = cp.build_moment(_obs(FORK, FORK_FEN, "b5a3"), _GAME,
                        ScoredEngine({"b5d6": 300, "b5c7": 295}))
    assert m is not None
    assert m["test"]["best"]["san"] == "Nc7+"
    assert len(m["test"]["explain"]["targets"]) == 2
    # Both still count as a right answer: the student is not marked wrong for
    # finding the other winning move.
    assert {"b5c7", "b5d6"} <= set(m["test"]["accept"])
    # The engine's own best is reported unchanged; only what is SHOWN moved.
    assert m["best"]["san"] == "Nd6+"


def test_row2_no_fork_on_the_board_means_no_fork_question():
    """When nothing good enough to accept actually forks, the label is not
    supported here and the moment is not asked at all."""
    m = cp.build_moment(_obs(FORK, FORK_FEN, "b5a3"), _GAME,
                        ScoredEngine({"b5d6": 300}))
    assert m is None


def test_row2_a_mate_label_needs_the_engine_to_see_a_mate():
    mate = "gap:missed_tactic:missed_mate"
    m = cp.build_moment(_obs(mate, FORK_FEN, "b5a3"), _GAME,
                        ScoredEngine({"b5d6": 300}))
    assert m is None


# ---------------------------------------------------------------------------
# Row 1: the king-safety step can offer a rule that says "look at whether
# they have a check or a capture that comes at your king". On the S11 moment
# the danger was a quiet knight retreat, with no check and no capture on the
# board at all.
#
# Here: after Rb1 the only black attacker near White's king is the knight on
# f5 hitting g3. Black has no check and no capture anywhere.
# ---------------------------------------------------------------------------
QUIET_FEN = "r5k1/8/8/5n2/8/8/5PPP/R5K1 w - - 0 1"


def test_row1_the_board_facts_this_test_rests_on():
    b = chess.Board(QUIET_FEN)
    b.push(chess.Move.from_uci("a1b1"))
    assert not any(b.gives_check(mv) or b.is_capture(mv) for mv in b.legal_moves)
    assert cp._forcing_at_king(b, chess.WHITE, b.king(chess.WHITE)) is False


def test_row1_a_quiet_threat_is_not_made_into_a_step_at_all():
    # Stale against the gate, and rewritten in the release-148 merge. This test
    # first said the quiet moment survives with forcing False, so the words
    # could soften. trap-and-king-safety-tags then gated the same moment on the
    # same predicate (cognitive_gap_subtypes.threatens_the_king), and the
    # coordinator kept the gate: a step telling a student their king is under
    # attack when nothing is at it is worse than a missed moment. So the row is
    # not built. The board facts it rested on are unchanged -- see
    # test_row1_the_board_facts_this_test_rests_on above.
    m = cp.build_moment(_obs(KING, QUIET_FEN, "a1b1"), _GAME,
                        ScoredEngine({"a1b1": 10}))
    assert m is None


def test_row1_quiet_moment_is_never_given_words_that_promise_a_check():
    quiet = cp.rule_options("king_attack", None, False)
    assert all(o["id"] != cp.FORCING_RULE_ID for o in quiet)
    assert quiet, "a step must still have a rule"
    # Unchanged where the position really does hold a check or a capture.
    assert any(o["id"] == cp.FORCING_RULE_ID for o in cp.rule_options("king_attack", None, True))
    assert any(o["id"] == cp.FORCING_RULE_ID for o in cp.rule_options("king_attack", None))


# ---------------------------------------------------------------------------
# Row 11: the day card offered "Ruy Lopez (White), an opening lesson at your
# level" to a student whose 19 White games open 1.d4 fourteen times and never
# reach the Ruy. The lesson was picked by rating alone.
# ---------------------------------------------------------------------------
def test_row11_his_own_openings_are_read_off_the_coach_file():
    own = dp.own_opening_refs({"openings": [{"line": "Caro-Kann Defense", "side": "black"}],
                               "last_game": {"opening": "London System", "user_color": "white"}})
    assert own.get("caro_kann") == {"black": 0}
    assert own.get("london_system") == {"white": 0}


def test_row11_a_lesson_in_an_opening_he_plays_comes_first():
    rating = 1200
    before = dp.lesson_candidates(rating, set())
    own = dp.own_opening_refs({"openings": [{"line": "Caro-Kann Defense", "side": "black"}]})
    after = dp.lesson_candidates(rating, set(), own)
    assert after[0]["id"] == "lesson:opening_caro_kann_black"
    assert before[0]["id"] != after[0]["id"], "otherwise this test proves nothing"
    assert {c["id"] for c in before} == {c["id"] for c in after}, "ordering only, nothing dropped"


def test_row11_with_no_games_the_rating_ladder_is_unchanged():
    rating = 1200
    assert ([c["id"] for c in dp.lesson_candidates(rating, set(), {})]
            == [c["id"] for c in dp.lesson_candidates(rating, set())])


# ---------------------------------------------------------------------------
# Row 9: the day card offered the Petroff Marshall Trap as something to learn
# and set, to the student who had already set it and won with it. The case
# lists are per game, so the same trap sat under `sprang` and `could_set`.
# ---------------------------------------------------------------------------
def _trap(key="petroff#marshall", name="Petroff Marshall Trap"):
    return {"key": key, "name": name, "school_url": f"/learn/traps/{key}",
            "practice_url": None, "measured": {"games": 1}}


def test_row9_a_trap_he_has_already_sprung_is_not_offered_to_learn():
    traps = {"sprang": [_trap()], "could_set": [_trap()], "caught": [], "waiting": []}
    assert dp.trap_candidates(traps, set()) == []


def test_row9_a_trap_he_has_only_reached_is_still_offered():
    traps = {"sprang": [], "could_set": [_trap()], "caught": [], "waiting": []}
    got = dp.trap_candidates(traps, set())
    assert [c["id"] for c in got] == ["trap:petroff#marshall"]


def test_row9_being_caught_by_it_is_a_different_lesson_and_survives():
    """He sprang it as White; being caught by it is the other side of the
    board, so that lesson is not suppressed."""
    traps = {"sprang": [_trap()], "caught": [_trap()], "could_set": [], "waiting": []}
    assert [c["id"] for c in dp.trap_candidates(traps, set())] == ["trap:petroff#marshall"]


def test_row11_a_lesson_for_the_other_side_is_never_served_as_his_opening():
    """S11 is White against both the Petroff and the King's Indian, and both
    curriculum entries are written for Black. Serving those as "an opening
    lesson" hands a White player his opponent's repertoire."""
    assert dp._lesson_side("opening_petrov_defense", "petrov_defense") == "black"
    assert dp._lesson_side("opening_italian_black", "italian_game_black") == "black"
    assert dp._lesson_side("opening_ruy_lopez", "ruy_lopez") == "white"
    own = {"petrov_defense": {"white"}}
    got = {c["id"]: c["fit"] for c in dp.lesson_candidates(1800, set(), own)}
    assert got["lesson:opening_petrov_defense"] == 1, "his opening, but Black's lesson"
    # Not removed from the ladder: it keeps its rating position, so the
    # fallback for a student with no games is unchanged.
    assert "lesson:opening_petrov_defense" in got


def test_row11_same_side_is_his_and_the_other_side_is_not():
    own = {"ruy_lopez": {"white"}, "petrov_defense": {"white"}}
    rows = {c["id"]: c["fit"] for c in dp.lesson_candidates(1800, set(), own)}
    assert rows["lesson:opening_ruy_lopez"] == 0
    assert rows["lesson:opening_petrov_defense"] == 1


# S11's measured shape: 19 White games, 14 opening 1.d4 and named after the
# systems BLACK chooses, five on 1.e4. Never the Ruy Lopez.
S11_WHITE_GAMES = [{"user_color": "white", "opening": n} for n in
                   ["King's Indian Defense"] * 6 + ["Nimzo-Indian Defense"] * 4
                   + ["Slav Defense"] * 4
                   + ["Petrov Defense", "Bishops Opening", "Vienna Game", "Italian Game"]]


def test_row11_the_opening_move_is_read_off_the_name():
    """The name does not say what he opened with: every one of his 1.d4 games
    is named after a system Black chooses."""
    assert dp.opening_move_of("King's Indian Defense") == "d4"
    assert dp.opening_move_of("Nimzo-Indian Defense") == "d4"
    assert dp.opening_move_of("Slav Defense") == "d4"
    assert dp.opening_move_of("Petrov Defense") == "e4"
    assert sum(1 for g in S11_WHITE_GAMES if dp.opening_move_of(g["opening"]) == "d4") == 14


def test_row11_a_d4_player_gets_the_lesson_his_games_actually_reach():
    """Not just "a d4 lesson": his Averbakh / Nimzo / Slav games all go 2.c4,
    so the Queen's Gambit is his line and the London (2.Bf4) is not. Matching
    the first move alone could not tell them apart."""
    assert dp.opening_move_counts(S11_WHITE_GAMES, "white").get("c4") == 14
    assert "Bf4" not in dp.opening_move_counts(S11_WHITE_GAMES, "white")
    own = dp.repertoire_refs(S11_WHITE_GAMES)
    assert own.get("queens_gambit") == {"white": 14}
    assert own.get("london_system", {}).get("white") in (None, 0)
    rows = dp.lesson_candidates(1800, set(), own)
    assert rows[0]["id"] == "lesson:opening_queens_gambit", rows[0]["id"]
    assert rows[0]["reach"] == 14
    fits = {c["id"]: c["fit"] for c in rows}
    assert fits["lesson:opening_petrov_defense"] == 1
    assert fits.get("lesson:opening_kings_indian_defense") == 1


def test_row11_two_of_his_moves_must_agree_and_three_are_compared():
    """The two bars this rests on, each with the case that set it."""
    ruy = ("e4", "e5", "Nf3", "Nc6", "Bb5")
    italian = ("e4", "e5", "Nf3", "Nc6", "Bc4")
    # Three compared: the Ruy and the Italian only part on White's third move.
    assert not dp.reaches_line(italian, ruy, "white")
    assert dp.reaches_line(italian, italian, "white")
    # Two required: a line offering one move of his is evidence of nothing.
    assert not dp.reaches_line(("d4", "Nf6", "c4", "g6"), ("d4", "e5"), "white")
    assert dp.reaches_line(("d4", "Nf6", "c4", "g6"), ("d4", "d5", "c4"), "white")


def test_row11_his_games_beat_his_rating_band():
    """The white-side 1.d4 lessons sit at 1000-1499 and 1400-1799, so for an
    1800+ player a window-first ladder can only answer with someone else's
    opening. An opening his games show is admitted outside his band."""
    assert not dp.in_window(dp.skill_tree()["opening_queens_gambit"], 1800)
    assert [c["id"] for c in dp.lesson_candidates(1800, set())][0] == "lesson:opening_ruy_lopez"
    own = dp.repertoire_refs(S11_WHITE_GAMES)
    assert [c["id"] for c in dp.lesson_candidates(1800, set(), own)][0] == "lesson:opening_queens_gambit"


def test_row11_nothing_same_side_falls_back_to_the_rating_order():
    plain = [c["id"] for c in dp.lesson_candidates(1800, set())]
    # An opening he only ever meets from the other side is not a match.
    assert [c["id"] for c in dp.lesson_candidates(1800, set(), {"petrov_defense": {"white"}})] == plain
    assert [c["id"] for c in dp.lesson_candidates(1800, set(), {})] == plain


# ---------------------------------------------------------------------------
# The ladder's ranking was not reaching the card. pick_new serves the
# curriculum's knowledge pick BEFORE the ladder, and on S11's real games that
# pick was skill:opening_ruy_lopez with reason_code "level" -- so the ladder
# answered Queen's Gambit while the card still showed the Ruy.
# (Measured by WELCOME on the journey copy of S11, 17 Dec.)
# ---------------------------------------------------------------------------
RUY_BY_LEVEL = {"id": "skill:opening_ruy_lopez", "reason_code": "level",
                "reason_text": "A good next idea at your level."}


def _card_lesson(plan, own=None, rating=1911):
    return dp.pick_new(rating, {}, set(), ["lesson", "theme", "game", "trap"],
                       None, (), plan, own)


def test_card_a_rating_only_opening_pick_yields_to_his_own_repertoire():
    own = dp.repertoire_refs(S11_WHITE_GAMES)
    # What the card did before: the curriculum's level pick wins outright.
    assert _card_lesson({"knowledge": RUY_BY_LEVEL})["id"] == "lesson:opening_ruy_lopez"
    # What it does now, with his games in hand.
    row = _card_lesson({"knowledge": RUY_BY_LEVEL}, own)
    assert row["id"] == "lesson:opening_queens_gambit", row["id"]
    assert row["reason_code"] == "own_opening"
    # The words must not claim his rating chose it.
    assert "at your level" not in row["text"]


def test_card_a_pick_made_on_evidence_is_left_alone():
    own = dp.repertoire_refs(S11_WHITE_GAMES)
    for reason in ("missed", "focus", "objective", "look_back"):
        pick = {"id": "skill:opening_ruy_lopez", "reason_code": reason,
                "reason_text": "You missed this twice."}
        row = _card_lesson({"knowledge": pick}, own)
        assert row["id"] == "lesson:opening_ruy_lopez", reason
        assert row["reason_code"] == reason


def test_card_an_endgame_chosen_by_level_is_not_displaced_by_an_opening():
    """His repertoire says nothing about whether he needs an endgame."""
    own = dp.repertoire_refs(S11_WHITE_GAMES)
    pick = {"id": "skill:endgame_opposition", "reason_code": "level",
            "reason_text": "A good next idea at your level."}
    assert _card_lesson({"knowledge": pick}, own)["id"] == "lesson:endgame_opposition"


def test_card_one_game_is_not_a_repertoire():
    """A single game reaching a line does not displace the curriculum."""
    thin = {"queens_gambit": {"white": 1}}
    assert _card_lesson({"knowledge": RUY_BY_LEVEL}, thin)["id"] == "lesson:opening_ruy_lopez"
    enough = {"queens_gambit": {"white": dp.REPERTOIRE_BEATS_LEVEL}}
    assert _card_lesson({"knowledge": RUY_BY_LEVEL}, enough)["id"] == "lesson:opening_queens_gambit"


def test_card_with_no_games_the_curriculum_pick_stands():
    assert _card_lesson({"knowledge": RUY_BY_LEVEL}, {})["id"] == "lesson:opening_ruy_lopez"
    assert _card_lesson({"knowledge": RUY_BY_LEVEL}, None)["id"] == "lesson:opening_ruy_lopez"
