"""The badge on the played square is the loss graded for the student's rating.

The critique (directionless, walked into, right idea wrong square, ...) picks
the WORDS. It used to pick the badge too, from a fixed map by deviation type,
so the board disagreed with the card and the end screen:

  * game f5eace04, 5.Nd5 cost 305 and the student saw "Mistake";
  * 9.Bxh7 cost 571 and the student saw no badge at all (the policy kept the
    words quiet, and the quiet card carried severity "silent").

Measured over 1,764 made-up moves that cost 60 or more: the critique's badge
differed from the rating grade on 1,416 at rating 800, 605 at 1200 and 447 at
1600.
"""
import asyncio
import inspect

import chess
import pytest

from services import move_critique
from services.move_critique import DeviationType, MoveCritique
from services.realtime_coaching_feedback import quality_for_loss
from services.shared_coaching_v5 import CoachingContext, generate_move_coaching

# A middlegame position, so the opening-book rule cannot step in.
MIDDLEGAME = "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/2N2N2/PPPP1PPP/R1BQK2R w KQkq - 0 1"

# The rebuilt opening of game f5eace04 (white, rating 1200).
F5EACE04 = [
    "e4", "Nc6", "d4", "Nb8", "Nc3", "Na6", "Nf3", "Nb4", "Nd5", "c5",
    "Nxb4", "cxb4", "Bd3", "e6", "e5", "f6", "Bxh7",
]


def _before(ply_index):
    board = chess.Board()
    for san in F5EACE04[:ply_index]:
        board.push_san(san)
    return board


def _badge(board, san, best_san, cp, rating, *, card_grade=None, phase="middlegame",
           book_allowed=True):
    move = board.parse_san(san)
    coaching = asyncio.run(generate_move_coaching(
        board_before=board, move=move, best_move_san=best_san,
        pv_after_played=[], pv_after_best=[], cp_loss=cp,
        phase=phase, is_user_move=True,
        context=CoachingContext.LIVE_AFTER_USER, user_color="white",
        user_rating=rating, card_grade=card_grade, book_allowed=book_allowed,
    ))
    return coaching.severity


@pytest.fixture
def critique_says(monkeypatch):
    """Make the critique return one deviation type, whatever the board."""
    def _set(deviation):
        def fake(board, played, played_san, best_move, best_san, **kw):
            return MoveCritique(
                deviation_type=deviation,
                walked_into_pattern="hanging piece",
                tactical_pattern_missed="fork opportunity",
                cp_loss=int(kw.get("cp_loss") or 0),
                best_move_san=best_san,
                played_move_san=played_san,
            )
        monkeypatch.setattr(move_critique, "classify_move", fake)
    return _set


@pytest.mark.parametrize("every_move_teaches", ["true", "false"])
@pytest.mark.parametrize("deviation", [
    DeviationType.DIRECTIONLESS,
    DeviationType.WALKED_INTO,
    DeviationType.RIGHT_IDEA_WRONG_SQUARE,
])
@pytest.mark.parametrize("rating", [800, 1200, 1600])
@pytest.mark.parametrize("cp", [60, 200, 600])
def test_the_badge_is_the_rating_grade_whatever_the_critique_says(
    monkeypatch, critique_says, every_move_teaches, deviation, rating, cp,
):
    monkeypatch.setenv("PWC_EVERY_MOVE_TEACHES", every_move_teaches)
    critique_says(deviation)
    board = chess.Board(MIDDLEGAME)
    assert _badge(board, "Nxe5", "d3", cp, rating) == quality_for_loss(cp, rating)


def test_the_card_grade_wins_when_the_caller_has_it(critique_says):
    critique_says(DeviationType.DIRECTIONLESS)
    board = chess.Board(MIDDLEGAME)
    # 200 at 1200 is a blunder by the bands; the card's own search said
    # "mistake", and that is what the end screen will repeat.
    assert _badge(board, "Nxe5", "d3", 200, 1200, card_grade="mistake") == "mistake"


def test_a_card_that_was_never_searched_falls_back_to_the_loss(critique_says):
    critique_says(DeviationType.DIRECTIONLESS)
    board = chess.Board(MIDDLEGAME)
    assert _badge(board, "Nxe5", "d3", 600, 1200, card_grade="unknown") == "blunder"


@pytest.mark.parametrize("ply_index, san, cp", [(8, "Nd5", 305), (16, "Bxh7", 571)])
@pytest.mark.parametrize("card_grade", [None, "blunder"])
def test_f5eace04_blunders_read_blunder_on_the_board(ply_index, san, cp, card_grade):
    board = _before(ply_index)
    best = next(
        board.san(m) for m in board.legal_moves if board.san(m) != san
    )
    assert _badge(board, san, best, cp, 1200, card_grade=card_grade) == "blunder"


def test_a_quiet_card_still_carries_its_badge(monkeypatch, critique_says):
    """Directionless at 1600 is kept quiet by the policy. With no library
    caption to fall back on, the words are empty -- the badge must not be."""
    monkeypatch.setenv("PWC_EVERY_MOVE_TEACHES", "false")
    critique_says(DeviationType.DIRECTIONLESS)
    board = chess.Board(MIDDLEGAME)
    assert _badge(board, "Nxe5", "d3", 600, 1600) == "blunder"


# ── The badge and the end screen read one row ────────────────────────────

def _session():
    return {
        "user_color": "white",
        "coaching_decisions": [
            # A move the student picked up and put back at the same index.
            {"move_index": 0, "move_key": "0:a2a3", "source": "pwc_unified_v1",
             "eval_valid": True, "move_quality": "inaccuracy", "cp_loss": 80},
            # The move they played.
            {"move_index": 0, "move_key": "0:f2f3", "source": "pwc_unified_v1",
             "eval_valid": True, "move_quality": "blunder", "cp_loss": 305,
             "eval_before": 0.3, "eval_after": -2.75, "best_move": "e4"},
        ],
    }


def test_the_card_row_is_the_played_move_not_the_one_put_back():
    from routes.coach_play import card_grade_row

    row = card_grade_row(_session(), 0, "f2f3")
    assert row["move_quality"] == "blunder" and row["cp_loss"] == 305


def test_the_end_screen_and_the_badge_say_the_same_grade():
    from routes.coach_play import card_grade_row
    from services.postgame_analysis import _verdict_of

    row = card_grade_row(_session(), 0, "f2f3")
    # What _unified_coach_turn copies onto move_history and evaluations.
    stored_move = {"move": "f3", "by": "player", "evaluation": row["move_quality"]}
    stored_eval = {"move_index": 0, "cp_loss": row["cp_loss"],
                   "move_quality": row["move_quality"]}
    end_screen, _cost, _best = _verdict_of(stored_eval, stored_move, 1200)

    board = chess.Board()
    badge = _badge(board, "f3", "e4", row["cp_loss"], 1200,
                   card_grade=row["move_quality"], phase="opening")
    assert end_screen.value == badge == "blunder"


def test_one_function_picks_the_row_for_both_sides():
    """The end screen's row is chosen in _unified_coach_turn; the badge's in
    /v5/interactive-feedback. Both must call card_grade_row, or the two can
    drift back to different rows."""
    from routes import coach_play

    assert "card_grade_row(" in inspect.getsource(coach_play._unified_coach_turn)
    assert "card_grade_row(" in inspect.getsource(coach_play.get_interactive_coaching)
    assert "card_grade=card_grade" in inspect.getsource(
        coach_play.get_interactive_coaching)


def test_no_second_grader_raises_the_badge():
    from routes import coach_play

    assert not hasattr(coach_play, "quality_after_deviation_critique")


# ── A book move has one grade: "good" ────────────────────────────────────

def _engine_says(monkeypatch, cp, best):
    """Stub the card grader's search on BOTH pages: /play-with-coach reads
    fast_eval_service.fast_eval, /play-with-coach-2 fast_eval_lines.fast_eval.
    Stubbing only one lets the other run the real engine and pass by luck."""
    from services import fast_eval_lines, fast_eval_service

    def fake(*a, **k):
        return {"depth": 12, "eval_before": 0.3, "eval_after": 0.3 - cp / 100,
                "cp_loss": cp, "best_move": best, "engine_top_move": best}
    monkeypatch.setattr(fast_eval_lines, "fast_eval", fake)
    monkeypatch.setattr(fast_eval_service, "fast_eval", fake)


@pytest.mark.parametrize("cp", [60, 110])
@pytest.mark.parametrize("module_name", [
    "services.unified_pwc_coaching",      # /play-with-coach
    "services.unified_pwc_coaching_2",    # /play-with-coach-2
])
def test_a_book_move_is_good_on_the_card_the_badge_and_the_end_screen(
    monkeypatch, module_name, cp,
):
    """1.e4 losing 60 or 110 is a mistake or a blunder by the 1800 band.
    It is a book move, so the grade the card's grader stores is "good", the
    badge reads that stored grade, and the end screen counts nothing. The
    rule runs once, where the grade is made; nothing changes it later."""
    import importlib
    from routes.coach_play import card_grade_row
    from services.postgame_analysis import _verdict_of

    grader = importlib.import_module(module_name)
    _engine_says(monkeypatch, cp, "d4")
    start = chess.Board()
    session = {"game_mode": "coach", "user_color": "white",
               "coaching_decisions": [], "move_history": [],
               "current_fen": start.fen()}
    answer = asyncio.run(grader.evaluate_unified_pending(
        session_doc=session, fen_before=start.fen(), uci="e2e4",
        user_rating=1800,
    ))
    evidence = answer["_engineEvidence"]
    # The row /evaluate-pending pushes (coach_play.py, move_key index:uci).
    row = {"move_index": 0, "move_key": "0:e2e4", "source": "pwc_unified_v1",
           "eval_valid": True, "move_quality": evidence["move_quality"],
           "cp_loss": evidence["cp_loss"]}
    picked = card_grade_row({"coaching_decisions": [row]}, 0, "e2e4")
    badge = _badge(chess.Board(), "e4", "d4", picked["cp_loss"], 1800,
                   card_grade=picked["move_quality"], phase="opening")
    end_screen = _verdict_of({"move_quality": picked["move_quality"],
                              "cp_loss": picked["cp_loss"]},
                             {"evaluation": picked["move_quality"]}, 1800)
    assert (picked["move_quality"], badge, end_screen[0]) == ("good", "good", None)


@pytest.mark.parametrize("cp, grade", [(60, "mistake"), (110, "blunder")])
def test_the_book_rule_leaves_a_move_that_is_not_book_alone(cp, grade):
    from services.shared_coaching_v5 import book_grade

    start = chess.Board()
    assert quality_for_loss(cp, 1800) == grade
    assert book_grade(start, chess.Move.from_uci("e2e4"), cp, grade) == "good"
    assert book_grade(start, chess.Move.from_uci("a2a4"), cp, grade) == grade


def test_a_card_grade_is_never_changed_after_it_is_made(critique_says):
    """The card graded this move "mistake" (say no book rule reached it);
    the badge must say "mistake" too, not a second opinion."""
    critique_says(DeviationType.DIRECTIONLESS)
    assert _badge(chess.Board(), "e4", "d4", 110, 1800,
                  card_grade="mistake", phase="opening") == "mistake"


# ── No book exemption in a game started from the student's own position ──

# A middlegame position saved with its move counters reset ("0 1"), so the
# ply count alone would read it as move one, where Nf3 is a book move.
RESET_MIDDLEGAME = "r1bq1rk1/ppp2ppp/2np1n2/2b1p3/2B1P3/2NP4/PPP2PPP/R1BQK1NR w KQ - 0 1"


def _stored_grade(monkeypatch, module_name, fen, uci, cp, session_extra):
    import importlib

    grader = importlib.import_module(module_name)
    _engine_says(monkeypatch, cp, "h3")
    # The words are not under test; keep the slow caption step out of it.
    monkeypatch.setattr(grader, "build_verified_caption",
                        lambda **k: {"verified": False, "text": ""},
                        raising=False)
    session = {"game_mode": "coach", "user_color": "white",
               "coaching_decisions": [], "move_history": [],
               "current_fen": fen, **session_extra}
    answer = asyncio.run(grader.evaluate_unified_pending(
        session_doc=session, fen_before=fen, uci=uci, user_rating=1800,
    ))
    return answer["_engineEvidence"]["move_quality"]


@pytest.mark.parametrize("module_name", [
    "services.unified_pwc_coaching", "services.unified_pwc_coaching_2",
])
def test_a_position_from_the_students_game_is_never_called_book(
    monkeypatch, module_name,
):
    own_position = {"practice_mode": True, "starting_fen": RESET_MIDDLEGAME}
    assert quality_for_loss(100, 1800) == "mistake"
    assert _stored_grade(monkeypatch, module_name, RESET_MIDDLEGAME,
                         "g1f3", 100, own_position) == "mistake"
    # The badge's fallback (no card grade yet) follows the same rule.
    from routes.coach_play import card_grade_row  # noqa: F401  (route loads)
    from services.shared_coaching_v5 import book_rule_applies
    assert _badge(chess.Board(RESET_MIDDLEGAME), "Nf3", "h3", 100, 1800,
                  phase="opening", book_allowed=book_rule_applies(own_position),
                  ) == "mistake"


@pytest.mark.parametrize("module_name", [
    "services.unified_pwc_coaching", "services.unified_pwc_coaching_2",
])
def test_opening_practice_keeps_the_book_rule(monkeypatch, module_name):
    start = chess.Board().fen()
    opening_practice = {"practice_mode": True, "starting_fen": start,
                        "opening_practice": {"opening_key": "italian"}}
    assert _stored_grade(monkeypatch, module_name, start, "e2e4", 100,
                         opening_practice) == "good"
