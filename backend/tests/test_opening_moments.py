"""A session from the student's own games when they have no repeated mistake.

2026-12-09: 53 of 70 students with games were all given the same general
session. One real moment from one game is better -- as long as it is said as
one moment, and only when the engine and the board prove it.
"""
import asyncio
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import opening_coach as oc  # noqa: E402
from services import opening_learning as ol  # noqa: E402
from services import opening_moments as om  # noqa: E402
from tests.test_opening_coach import (  # noqa: E402
    SCOTCH_FEN, SCOTCH_PGN, _Coll, _DB, _assert_plain, _game, _names, _player_strings,
)
from tests.test_opening_learning import _Writable  # noqa: E402

OTHER = SCOTCH_PGN.replace("4. Ng5 *", "4. Nxd4 Nxd4 5. Qxd4 *")


def _row(fen=SCOTCH_FEN, move="Ng5", best="Bc4", cp=300, ev=20, pv=("h6", "Nf3"), **over):
    return {"fen_before": fen, "move": move, "best_move": best, "cp_loss": cp, "eval_before": ev,
            "pv_after_played": list(pv or ()), "is_opponent_move": False, **over}


def _db(row=None, pgn=SCOTCH_PGN, n=6, opening="Scotch Game"):
    """One game with a moment in it, the rest of the student's games clean."""
    games = [_game(1, opening, pgn=pgn)]
    games += [_game(i, opening, pgn=OTHER) for i in range(2, n + 1)]
    for g in games:
        g["is_analyzed"] = True
    db = _DB(games=games)
    rows = [] if row is None else [row] if isinstance(row, dict) else row
    db.game_analyses = _Coll([{"game_id": "g1", "stockfish_analysis": {"move_evaluations": rows}}])
    db.user_opening_mastery = _Writable()
    return db


def _build(db):
    return asyncio.run(oc.build_opening_coach(db, "u1"))


def _plain_all(out):
    for text in _player_strings(out):
        # The date of the student's own game is the one number with a reason.
        text = re.sub(r"on \d{1,2} [A-Z][a-z]{2}( \d{4})?", "there", text)
        _assert_plain(text, _names(out))


def test_one_costly_move_is_said_as_one_game():
    out = _build(_db(_row()))
    rec = out["recommendation"]
    assert rec["objective"]["kind"] == "one_game"
    why = rec["objective"]["why"]
    assert "our game on " in why
    assert "ou put your knight on g5." in why
    assert "Then the pawn on h6 hits your knight." in why and "brings out your bishop" in why
    said = json.dumps([out["assessment"], rec["objective"]])
    for claim in ("again", "more than once", "One early choice", "each time"):
        assert claim not in said
    assert "No early move keeps costing you." in out["assessment"]["body"]
    assert [e["game_id"] for e in rec["evidence"]] == ["g1"]
    assert "objective=" in rec["cta"]["href"] and rec["opening"]["name"] == "Scotch Game"
    assert rec["board"]["line_san"] == ["e4", "e5", "Nf3", "Nc6", "d4", "exd4"]
    _plain_all(out)


@pytest.mark.parametrize("row", [
    None,
    _row(ev=600), _row(ev=-600), _row(ev=None),    # already decided, or unknown
    _row(best="h3", pv=None),                      # no reason anyone can prove
    _row(move="Bc4"),                              # not the move in the game
    _row(is_opponent_move=True),
    _row(mate_info={"before": -3, "after": None}),
])
def test_without_a_provable_moment_the_page_says_what_it_said_before(row):
    out = _build(_db(row))
    assert out["recommendation"]["objective"]["kind"] == "plans"
    assert out["assessment"]["headline"] == "No early move keeps costing you so far."


def test_a_small_loss_is_not_a_mistake():
    # It is not called one, but the spot is one they keep reaching.
    out = _build(_db(_row(cp=40)))
    assert out["recommendation"]["objective"]["kind"] == "common_position"
    assert "cost" not in out["recommendation"]["objective"]["why"]


def test_a_repeated_choice_still_comes_first(monkeypatch):
    db = _db(_row())
    for i in (2, 3):
        db.games.rows[i - 1]["pgn"] = SCOTCH_PGN
        db.game_analyses.rows.append({"game_id": f"g{i}", "stockfish_analysis": {
            "move_evaluations": [_row()]}})

    async def boom(*_a, **_k):
        raise AssertionError("not needed, so not read")
    monkeypatch.setattr(om, "opening_moments", boom)
    assert _build(db)["recommendation"]["objective"]["kind"] == "after_book"


def test_a_failure_to_find_a_moment_never_costs_the_page(monkeypatch):
    async def boom(*_a, **_k):
        raise RuntimeError
    monkeypatch.setattr(om, "opening_moments", boom)
    assert _build(_db(_row()))["recommendation"]["objective"]["kind"] == "plans"


@pytest.mark.parametrize("follow,says", [
    ("h6 5. Nf3", "Your opponent found it."), ("a6 5. Nf3", "Your opponent missed it."), ("", None)])
def test_what_the_real_opponent_did_is_told(follow, says):
    out = _build(_db(_row(), pgn=SCOTCH_PGN.replace("4. Ng5 *", f"4. Ng5 {follow} *")))
    why = out["recommendation"]["objective"]["why"]
    assert (says in why) if says else ("Your opponent" not in why)


def test_a_moment_they_handled_well_is_praised_and_leads_on():
    pgn = '[Event "x"]\n\n1. e4 e5 2. Bc4 d6 3. d4 Bg4 4. Qxg4 *\n'
    fen = "rn1qkbnr/ppp2ppp/3p4/4p3/2BPP1b1/8/PPP2PPP/RNBQK1NR w KQkq - 1 4"
    out = _build(_db(_row(fen=fen, move="Qxg4", best="Qxg4", cp=0, pv=None), pgn=pgn))
    rec = out["recommendation"]
    assert rec["objective"]["kind"] == "handled_well"
    assert "That was the best move." in rec["objective"]["why"]
    assert [a["kind"] for a in rec["board"]["arrows"]] == ["better"]
    assert "objective=" not in rec["cta"]["href"]
    _plain_all(out)
    # Taking something off the board is not praised when it only took back.
    assert rec["objective"]["title"] == "You saw the free bishop"


def test_taking_back_is_not_called_free():
    line = ["e4", "d5", "exd5"]
    fen = "rnbqkbnr/ppp1pppp/8/3P4/8/8/PPPP1PPP/RNBQKBNR b KQkq - 0 2"
    assert oc.what_better_does(fen, "c6", "Qxd5", line) == "The better move takes back."
    assert oc.what_better_does(fen, "c6", "Qxd5") == "The better move takes a pawn."
    fen = "rnbqkbnr/ppp2ppp/8/3pp3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 3"
    assert oc.what_better_does(fen, "a3", "Nxe5", ["e4", "e5", "Nf3", "d5"]) == (
        "The better move takes a pawn for free.")


def test_the_spot_they_reach_most_tells_what_opponents_do():
    pgn = '[Event "x"]\n\n1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 4. d3 Bc5 5. O-O *\n'
    fen = "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
    db = _db(_row(fen=fen, move="d3", best="O-O", cp=30, pv=None), pgn=pgn, opening="Italian Game")
    for g in db.games.rows:
        g["pgn"] = pgn
    rec = _build(db)["recommendation"]
    assert rec["objective"]["kind"] == "common_position"
    why = rec["objective"]["why"]
    assert why == ("You reach this spot again and again. Your opponents usually put a knight on f6. "
                   "The best answer is to castle. Your king gets safe.")
    assert rec["objective"]["title"] == "When your opponent puts a knight on f6"
    _plain_all(_build(db))


def test_once_found_alone_the_moment_is_not_offered_again():
    db = _db(_row())
    key = _build(db)["recommendation"]["objective"]["key"]
    obj = asyncio.run(oc.objective_by_key(db, "u1", key))
    snap = oc.objective_snapshot(obj)
    later = datetime.now(timezone.utc)
    asyncio.run(ol.record_objective_evidence(db, "u1", "scotch_game", snap, "studied", now=later))
    rec = _build(db)["recommendation"]
    assert rec["objective"]["key"] == key and rec["status"] == "studied"
    assert rec["board"]["answer_hidden"] is True and [a["kind"] for a in rec["board"]["arrows"]] == ["played"]
    assert "brings out" not in rec["objective"]["why"]
    asyncio.run(ol.record_objective_evidence(db, "u1", "scotch_game", snap, "independent",
                                             now=later + timedelta(hours=2)))
    assert _build(db)["recommendation"]["objective"]["key"] != key


def test_the_lesson_opens_on_the_moment_and_says_one_game():
    from services.opening_lesson_plan import build_lesson_plan
    db = _db(_row())
    key = _build(db)["recommendation"]["objective"]["key"]
    plan = asyncio.run(build_lesson_plan(db, "u1", "scotch-game", player_color="white", objective=key))
    chapter = plan["chapters"][0]
    assert chapter["key"] == "your_game" and chapter["play"][-1]["move"] == "Bc4"
    assert chapter["play"][-2]["say"] == "This is from one of your own games."
    assert "more than once" not in json.dumps(chapter)


def test_home_is_not_told_about_a_single_moment():
    hook = asyncio.run(oc.opening_hook(_db(_row()), "u1"))
    assert hook["candidate"] is None  # Home's bar is a choice that repeats


@pytest.mark.parametrize("when,said", [
    (None, "In one of your games"),
    (datetime(2026, 11, 30, tzinfo=timezone.utc), "In your game on 30 Nov"),
    (datetime(2025, 2, 3, tzinfo=timezone.utc), "In your game on 3 Feb 2025"),
])
def test_the_date_is_said_the_way_people_say_it(when, said):
    assert om.said_date(when, now=datetime(2026, 12, 9, tzinfo=timezone.utc)) == said


# ── the reason answers what happened ────────────────────────────────────────

def test_a_piece_left_behind_is_kept_safe_and_a_moved_one_gets_a_reason():
    # White leaves the bishop on c4 where a pawn push will hit it.
    fen = "rnbqkbnr/ppp2ppp/4p3/3p4/2B1P3/8/PPPP1PPP/RNBQK1NR w KQkq - 0 3"
    left = oc.allowed_fact(fen, "a3", "Bb3", "dxc4")
    assert left["type"] == "takes" and left["keeps"] == "left"
    assert oc.better_words(fen, "a3", "Bb3", None, left) == "The better move keeps it safe."
    moved = oc.allowed_fact(SCOTCH_FEN, "Ng5", "Bc4", "h6")
    assert moved["keeps"] == "moved"
    assert "brings out" in oc.better_words(SCOTCH_FEN, "Ng5", "Bc4", None, moved)


def test_a_pawn_they_are_owed_is_won_back_not_free():
    line = ["d4", "d5", "c4", "dxc4", "Nf3", "Nf6", "e3", "e6"]
    fen = "rnbqkb1r/ppp2ppp/4pn2/8/2pP4/4PN2/PP3PPP/RNBQKB1R w KQkq - 0 5"
    assert oc.what_better_does(fen, "a3", "Bxc4", line) == "The better move wins a pawn back."


def test_taking_with_the_other_piece_is_said_as_that():
    fen = "r1bqkbnr/pppp1ppp/2B5/4p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 0 4"
    assert oc.what_better_does(fen, "bxc6", "dxc6") == "The better move takes with your pawn instead."


def test_the_other_knight_is_the_other_knight():
    fen = "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2"
    assert oc.what_better_does(fen, "Nc6", "Nf6").endswith(("other knight.", "attacks a pawn."))
    # Two ways to bring a piece out is not a mistake with a reason.
    assert om._slip(_row(fen=fen, move="Nc6", best="Nf6", pv=None), fen, 86, []) is None


@pytest.mark.parametrize("answered,says", [
    (True, "Your opponent took your knight for free."),
    (False, "Your opponent could take your knight for free. They missed it."),
    (None, "Then your opponent takes your knight for free."),
])
def test_a_loose_piece_taken_or_missed(answered, says):
    m = {"type": "takes", "piece": "knight", "answered": answered,
         "allows": "Then your opponent takes your knight for free."}
    assert om._allowed(m) == says
    _assert_plain(says)
    head = om.headline({"kind": "one_game", "moment": m})
    assert (head == "You got away with one.") == (answered is False)
    _assert_plain(head)


def test_reading_only_the_start_of_a_long_game_reads_the_same_opening(monkeypatch):
    import chess
    import chess.pgn
    board, game = chess.Board(), chess.pgn.Game()
    node = game
    while board.ply() < 80:
        move = sorted(board.legal_moves, key=lambda m: m.uci())[board.ply() % 3]
        node = node.add_main_variation(move)
        node.comment = "[%eval 0.31] [%clk 0:09:58]"
        board.push(move)
    pgn = str(game)
    short = om._opening_line(pgn)
    monkeypatch.setattr(om, "PGN_CHARS", 10 ** 9)
    assert len(short) >= 2 * om.OPENING_MOVES and short == om._opening_line(pgn)
