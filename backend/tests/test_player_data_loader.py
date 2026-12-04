"""The loader that lets a behavioural detector see a real person.

Ruling D section 5 asks, for every behavioural row, "whether complete
chronological history was loaded". Measured 2026-12-04: for all 59
player-scope rows the answer was no. `PlayerData` was built in exactly two
non-test places and both construct a synthetic actor, so those detectors
had never been asked about anybody real.

These tests use a stub db so they need no Mongo. Each one pins a bug the
first draft actually had.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.player_data_loader import (  # noqa: E402
    _analysis_projection,
    _derive_board_facts,
    load_player_data,
)

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
# Black to move, white queen on h5 and the f7 pawn loose: Qxf7 is mate.
KIDS_MATE = "rnbqkbnr/pppp1ppp/8/4p2Q/4P3/8/PPPP1PPP/RNB1KBNR b KQkq - 0 1"


class _Cursor(list):
    def limit(self, n):
        return _Cursor(self[:n] if n else self)


class _Coll:
    def __init__(self, docs):
        self.docs = docs
        self.last_projection = None

    def find(self, query, projection=None):
        self.last_projection = projection
        out = []
        for doc in self.docs:
            if all(
                doc.get(key) in value["$in"]
                if isinstance(value, dict) and "$in" in value
                else (True if isinstance(value, dict) else doc.get(key) == value)
                for key, value in query.items()
            ):
                out.append(dict(doc))
        return _Cursor(out)


class _DB:
    def __init__(self, games, analyses):
        self.games = _Coll(games)
        self.game_analyses = _Coll(analyses)


def _game(game_id, result, colour, when):
    return {
        "game_id": game_id, "result": result, "user_color": colour,
        "user_id": "u1", "played_at_utc": when, "user_rating": 1500,
        "time_control": "600+0", "termination": "normal",
        "move_time_stats": {"median_user_move_s": 4.0},
    }


def _analysis(game_id, rows):
    return {"game_id": game_id, "user_id": "u1",
            "stockfish_analysis": {"move_evaluations": rows}}


def _row(number, fen, uci, **kw):
    base = {"move_number": number, "fen_before": fen, "move_uci": uci,
            "best_move_uci": uci, "cp_loss": 0, "eval_before": 10,
            "eval_after": 10, "is_best": True, "is_critical": False,
            "is_sacrifice": False, "time_spent_seconds": 4.0}
    base.update(kw)
    return base


def test_won_and_lost_come_from_result_plus_colour():
    """`result` is stored PGN-style, so colour is required to read it.

    The first draft hand-rolled the mapping, matched none of "1-0"/"0-1",
    and left won and lost as None on every game -- silently abstaining
    every post-loss, resilience and tilt row, which is most of what
    ruling D section 1 puts in scope.
    """
    db = _DB(
        [_game("g1", "1-0", "white", "2026-01-01T10:00:00Z"),
         _game("g2", "1-0", "black", "2026-01-01T11:00:00Z"),
         _game("g3", "1/2-1/2", "white", "2026-01-01T12:00:00Z")],
        [],
    )
    data, _ = load_player_data(db, "u1")
    assert data.games["g1"].won is True and data.games["g1"].lost is False
    assert data.games["g2"].won is False and data.games["g2"].lost is True
    assert data.games["g3"].won is False and data.games["g3"].lost is False


def test_session_shape_is_attached_to_each_game():
    """`player_game_sequence.positions` returns a DICT, not a sequence.

    Iterating it yields the keys, every getattr for a session field then
    fails into the except, and the loader reports success having lost the
    session shape entirely -- which is what nineteen catalogue rows
    condition on.
    """
    db = _DB(
        [_game("g1", "1-0", "white", "2026-01-01T10:00:00Z"),
         _game("g2", "0-1", "white", "2026-01-01T10:20:00Z"),
         _game("g3", "1-0", "white", "2026-01-01T10:40:00Z")],
        [],
    )
    data, report = load_player_data(db, "u1")
    assert report["session_shape_from_sequence"] == 3
    sizes = {g.session_size for g in data.games.values()}
    assert sizes == {3}, "all three games are one sitting"
    assert data.games["g1"].index_in_session == 0
    assert data.games["g3"].index_in_session == 2


def test_board_facts_are_derived_not_defaulted():
    """is_capture / is_check / forcing are not stored. They are facts.

    MoveFacts' docstring says "Every field here is stored today". Measured
    over 967 prod moves, nine of its fields are not. Eight are derivable
    from fen_before plus the stored UCI, with no engine.
    """
    facts = _derive_board_facts(
        {"fen_before": KIDS_MATE, "move_uci": "g8f6", "move_number": 3})
    assert facts["mover"] == "black"
    assert facts["is_capture"] is False
    assert facts["is_check"] is False
    assert facts["forcing"] is False
    # Qxf7 is on the board for White, so a forcing option existed for the
    # side to move only if Black has one; this asserts the question is
    # answered from the board rather than defaulted to None.
    assert facts["had_forcing_options"] in (True, False)
    assert facts["phase"] == "opening"


def test_a_capture_is_reported_as_a_capture():
    facts = _derive_board_facts(
        {"fen_before": KIDS_MATE, "move_uci": "e5e4", "move_number": 3})
    # e5e4 is not a capture; d7d5 is not either. Use a real capture:
    facts = _derive_board_facts(
        {"fen_before": "rnbqkbnr/pppp1ppp/8/4p3/3P4/8/PPP1PPPP/RNBQKBNR b KQkq - 0 1",
         "move_uci": "e5d4", "move_number": 2})
    assert facts["is_capture"] is True
    assert facts["forcing"] is True


def test_an_illegal_stored_move_is_not_papered_over():
    """A move that is not legal in its own stored position is a fault."""
    facts = _derive_board_facts(
        {"fen_before": START, "move_uci": "e7e5", "move_number": 1})
    assert facts["mover"] is None
    assert facts["is_capture"] is None
    assert facts["forcing"] is None


def test_available_loss_is_never_substituted():
    """It needs multipv, which analysis does not store.

    Reporting the unconditioned rate instead mixes position difficulty
    into the behaviour; a 7.0pp artifact was measured on exactly that.
    Rows conditioning on it must abstain, so it stays None.
    """
    db = _DB(
        [_game("g1", "1-0", "white", "2026-01-01T10:00:00Z")],
        [_analysis("g1", [_row(1, START, "e2e4")])],
    )
    data, report = load_player_data(db, "u1")
    assert data.moves, "the one white move should load"
    assert all(m.available_loss is None for m in data.moves)
    assert "available_loss" in report["absent_by_design"]


def test_the_other_side_is_filtered_by_the_board_not_a_flag():
    """`is_opponent_move` appears on 0 of 967 measured prod rows.

    So the side cannot be read from a flag. The FEN says who was to move.
    """
    db = _DB(
        [_game("g1", "1-0", "white", "2026-01-01T10:00:00Z")],
        [_analysis("g1", [
            _row(1, START, "e2e4"),                      # white: keep
            _row(1, "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
                 "e7e5"),                                # black: drop
        ])],
    )
    data, report = load_player_data(db, "u1")
    assert len(data.moves) == 1
    assert report["opponent_rows_skipped"] == 1


def test_the_analysis_projection_stays_tight():
    """game_analyses documents run to ~300 KB; never read them whole."""
    projection = _analysis_projection()
    assert projection["_id"] == 0
    assert all(
        key in ("_id", "game_id", "user_id")
        or key.startswith("stockfish_analysis.move_evaluations.")
        for key in projection
    ), projection
    # The bulky fields must not be requested.
    for forbidden in ("stockfish_analysis", "pgn", "gap_evidence"):
        assert forbidden not in projection


def test_secs_ratio_uses_the_game_median():
    db = _DB(
        [_game("g1", "1-0", "white", "2026-01-01T10:00:00Z")],
        [_analysis("g1", [_row(1, START, "e2e4", time_spent_seconds=8.0)])],
    )
    data, _ = load_player_data(db, "u1")
    assert data.moves[0].secs == 8.0
    assert data.moves[0].secs_ratio == pytest.approx(2.0)
