"""A themed drill may only promise what the theme proves.

docs/home_session_scope.md

king_safety has 151 community puzzles and 341 coach positions and not one passes
verification: there is no king-safety prover, and none of those positions involve
mate, so they carry a classifier's opinion rather than evidence. Rather than
certify them anyway, practice comes from Lichess where the proof already exists.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from services.topic_practice_themes import (  # noqa: E402
    GENERIC_THEME_QUESTION, QUESTION_FOR_THEME, THEMES_FOR_TOPIC, blurb_for,
    mongo_query, question_for_themes, rating_window, themes_for,
)


def test_king_safety_does_not_borrow_attacking_themes():
    """backRankMate and kingsideAttack have huge supply and teach the OPPOSITE
    skill -- in both the solver is attacking a king, not defending one."""
    themes = set(themes_for("king_safety"))
    assert "backRankMate" not in themes
    assert "kingsideAttack" not in themes
    assert "defensiveMove" in themes


def test_every_topic_has_a_blurb_and_themes():
    for topic in THEMES_FOR_TOPIC:
        assert themes_for(topic), topic
        assert blurb_for(topic), topic


def test_an_unknown_topic_yields_no_query():
    assert themes_for("not_a_topic") == ()
    assert mongo_query("not_a_topic", 1200) == {}


def test_the_question_comes_from_the_theme():
    """A defensiveMove puzzle promises the answer is defensive and nothing about
    whose king is where. The first themed king_safety position served was a king
    and pawn endgame under the topic's question, 'Your king is the problem in
    this position', which was simply false about that board."""
    assert question_for_themes(["defensiveMove"]) == QUESTION_FOR_THEME["defensiveMove"]
    assert "king" not in question_for_themes(["defensiveMove"]).lower()


def test_several_themes_fall_back_rather_than_guess():
    """With two known themes the specific sentence might describe the other."""
    assert question_for_themes(["fork", "pin"]) == GENERIC_THEME_QUESTION


def test_an_unknown_theme_falls_back():
    assert question_for_themes(["someNewTheme"]) == GENERIC_THEME_QUESTION
    assert question_for_themes([]) == GENERIC_THEME_QUESTION
    assert question_for_themes(None) == GENERIC_THEME_QUESTION


def test_no_question_shows_a_number():
    for text in list(QUESTION_FOR_THEME.values()) + [GENERIC_THEME_QUESTION]:
        assert not re.search(r"[0-9%]", text), text


def test_the_rating_window_is_around_the_player():
    low, high = rating_window(1200)
    assert low < 1200 < high
    # A missing or junk rating must not produce an empty or absurd band.
    for junk in (None, "", "abc"):
        low, high = rating_window(junk)
        assert 600 <= low < high


def test_the_window_never_goes_below_the_corpus_floor():
    low, _ = rating_window(300)
    assert low >= 600


def test_the_query_filters_on_both_theme_and_rating():
    query = mongo_query("king_safety", 1200)
    assert "$in" in query["themes"]
    assert query["rating"]["$gte"] < query["rating"]["$lte"]


# ── the board must carry the topic (2026-12-14) ──────────────────────────────

import chess  # noqa: E402

from services.topic_practice_themes import (  # noqa: E402
    MATING_NET, QUESTION_FOR_KING_POINT, STOPS_MATE, king_point,
    question_for_position, topic_point,
)

# Mohit, on /training/theme/king_safety: "this is not king safety at all".
# White wins the f6 bishop: Bxe5, and Rxf6+ when it is pinned. No king is ever
# in danger; the checks are on the way to winning a piece.
NOT_KING_SAFETY = "8/p7/1p1R1bk1/4p2p/2r1Pp1n/P4P2/1B5P/4N2K w - - 0 1"
NOT_KING_SAFETY_LINE = ["b2e5", "c4c1", "d6f6", "g6h7", "f6f7", "h7g8"]

BACK_RANK_MATE = "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1"
# Black threatens Ra1 mate; h3 gives the king a square.
MATE_THREAT = "r5k1/5ppp/8/8/7N/8/5PPP/6K1 w - - 0 1"


def _legal(fen, line):
    board = chess.Board(fen)
    for u in line:
        move = chess.Move.from_uci(u)
        assert move in board.legal_moves, u
        board.push(move)


def test_mohits_position_is_not_king_safety():
    _legal(NOT_KING_SAFETY, NOT_KING_SAFETY_LINE)
    board = chess.Board(NOT_KING_SAFETY)
    assert king_point(board, NOT_KING_SAFETY_LINE) is None
    assert topic_point("king_safety", board, NOT_KING_SAFETY_LINE) == (False, None)


def test_a_line_that_ends_in_mate_is_a_mating_net():
    assert king_point(chess.Board(BACK_RANK_MATE), ["a1a8"]) == MATING_NET


def test_stopping_a_mate_threat_is_king_safety():
    assert king_point(chess.Board(MATE_THREAT), ["h2h3"]) == STOPS_MATE


def test_a_move_that_leaves_the_mate_on_is_not():
    assert king_point(chess.Board(MATE_THREAT), ["h4f5"]) is None


def test_an_illegal_answer_never_fits():
    assert king_point(chess.Board(MATE_THREAT), ["a1a8"]) is None
    assert king_point(chess.Board(MATE_THREAT), []) is None


def test_the_check_does_not_move_the_board():
    board = chess.Board(MATE_THREAT)
    king_point(board, ["h2h3"])
    assert board.fen() == MATE_THREAT


def test_a_topic_without_a_check_is_served_on_its_themes():
    board = chess.Board(NOT_KING_SAFETY)
    assert topic_point("piece_safety", board, NOT_KING_SAFETY_LINE) == (True, None)


def test_the_question_says_what_the_board_proved():
    assert question_for_position(["defensiveMove", "exposedKing"], STOPS_MATE) == \
        QUESTION_FOR_KING_POINT[STOPS_MATE]
    assert question_for_position(["fork"], None) == QUESTION_FOR_THEME["fork"]
    for text in QUESTION_FOR_KING_POINT.values():
        assert not re.search(r"[0-9%]", text), text


# The real row Mohit was served (Lichess MpC7V, public CC0 puzzle file).
MPC7V = {
    "puzzle_id": "MpC7V", "rating": 1453,
    "fen": "8/p5b1/1p1R2k1/4p2p/2r1Pp1n/P4P2/1B5P/4N2K b - - 5 36",
    "moves": "g7f6 b2e5 c4c1 d6f6 g6h7 f6f7 h7g8 f7g7 g8f8 g7g1",
    "themes": ["crushing", "defensiveMove", "endgame", "pin", "veryLong"],
}
THREAT_ROW = {
    "puzzle_id": "T1", "rating": 1200,
    "fen": "6k1/r4ppp/8/8/7N/8/5PPP/6K1 b - - 0 1",
    "moves": "a7a8 h2h3",
    "themes": ["defensiveMove"],
}


class _Cursor:
    def __init__(self, rows):
        self._rows = list(rows)

    def __aiter__(self):
        self._it = iter(self._rows)
        return self

    async def __anext__(self):
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration


class _Coll:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def find(self, *_a, **_k):
        return _Cursor(self.rows)

    async def find_one(self, *_a, **_k):
        return {"current_rating": 1300}


def test_the_drill_skips_a_king_safety_row_that_is_not_about_a_king():
    import asyncio
    from types import SimpleNamespace

    from services.motif_drill_service import get_themed_positions

    db = SimpleNamespace(lichess_puzzles=_Coll([MPC7V, THREAT_ROW]),
                         puzzle_attempts=_Coll(), player_profiles=_Coll(),
                         games=_Coll())
    out = asyncio.run(get_themed_positions(db, "u1", "king_safety", limit=10))
    ids = [p["position_id"] for p in out["positions"]]
    assert ids == ["lichess_puzzles:T1"]
    assert out["positions"][0]["question"] == QUESTION_FOR_KING_POINT[STOPS_MATE]


def test_the_check_is_only_on_king_safety():
    import asyncio
    from types import SimpleNamespace

    from services.motif_drill_service import get_themed_positions

    db = SimpleNamespace(lichess_puzzles=_Coll([MPC7V]), puzzle_attempts=_Coll(),
                         player_profiles=_Coll(), games=_Coll())
    out = asyncio.run(get_themed_positions(db, "u1", "missed_tactic", limit=10))
    assert [p["position_id"] for p in out["positions"]] == ["lichess_puzzles:MpC7V"]
