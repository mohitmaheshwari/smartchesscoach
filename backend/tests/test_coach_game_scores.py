"""A game with the coach means the same thing whichever colour the student had.

Every test plays one game twice: as White, and the same game with the board
turned round, as Black. Both must give the same answers. The scores come from
the two real writers (today's page and page two), so a change in either that
puts them on another side fails here too.
"""
import asyncio

import chess
import pytest

import config
from routes import coach_play
from services import coach_game_scores as scores

MISTAKE, BLUNDER, GOOD, BETTER, MATE = "mistake", "blunder", "good", "better", "mate"

# The student's moves, as (what it was, score before, score after), both from
# the student's side. The last one is a checkmate.
STUDENT = [
    (GOOD, 0.3, 0.2), (MISTAKE, 0.3, -1.4), (GOOD, -0.2, -0.3),
    (BLUNDER, 0.9, -4.6), (BETTER, -4.0, -1.0), (MATE, 100.0, 100.0),
]
LOSSES = [10, 170, 10, 550, 0, 0]
# The student's knight goes out and back, and then mates with the queen.
WHITE_GAME = ["e2e4", "e7e5", "g1f3", "b8c6", "f3g1", "c6b8",
              "d1h5", "b8c6", "f1c4", "g8f6", "h5f7"]


def _mirror(uci):
    return "".join(c if c.isalpha() else str(9 - int(c)) for c in uci)


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _ordinary(fen_before, san, fen_after, color, before, after):
    """What today's page stores: its own quick analysis of the move."""
    from coach_play import coach_commentary as cc

    async def engine(self, fen, depth=12, multipv=1):
        # The engine speaks for whoever is to move, and has nothing to say
        # about a finished game.
        if chess.Board(fen).is_game_over():
            return 0.0, None, []
        value = before if fen == fen_before else -after
        return value, None, [{"move": san, "eval": value, "is_mate": False}]

    async def opening(self, fen):
        return None, None

    patch = pytest.MonkeyPatch()
    patch.setattr(cc.CoachCommentary, "_stockfish_analyze", engine)
    patch.setattr(cc.CoachCommentary, "_get_opening_info", opening)
    try:
        quick = _run(cc.get_quick_analysis(
            fen_before=fen_before, move_san=san, fen_after=fen_after,
            user_color=color, move_number=1))
    finally:
        patch.undo()
    return {"eval_before": quick["eval_before"], "eval_after": quick["eval_after"]}


def _page_two(fen_before, san, fen_after, color, before, after):
    """What page two stores: its White-side verdict, turned to the student."""
    from services import fast_eval_service as fast
    from services.unified_pwc_coaching_2 import (
        _engine_evidence, engine_evidence_for_player,
    )

    side = 1 if color == "white" else -1
    verdict = fast._build_result(
        before * side, after * side, "", color == "white", 10, 1, 1.0)
    stored = engine_evidence_for_player(
        _engine_evidence(verdict, eval_valid=True, move_quality="x"), color)
    return {key: stored[key] for key in ("eval_before", "eval_after", "cp_loss")}


KINDS = {"ordinary": _ordinary, "page two": _page_two}
COLORS = ["white", "black"]
every_game = pytest.mark.parametrize(
    "kind,color", [(k, c) for k in KINDS for c in COLORS])


def _history(kind, color):
    board = chess.Board()
    moves = WHITE_GAME
    if color == "black":
        # White passes the move with a pawn step, and from there the same
        # game is played with the colours the other way round.
        board.push_uci("a2a3")
        moves = [_mirror(m) for m in WHITE_GAME]
    history, student = [], iter(STUDENT)
    for i, uci in enumerate(moves):
        move = chess.Move.from_uci(uci)
        san, before_fen = board.san(move), board.fen()
        board.push(move)
        entry = {"move": san, "uci": uci, "by": "coach" if i % 2 else "player",
                 "fen_before": before_fen, "fen_after": board.fen()}
        if entry["by"] == "player":
            _, before, after = next(student)
            entry.update(KINDS[kind](
                before_fen, san, board.fen(), color, before, after))
            best = next(m for m in chess.Board(before_fen).legal_moves
                        if m.uci() != uci)
            entry["best_move"] = chess.Board(before_fen).san(best)
        history.append(entry)
    assert history[-1]["move"].endswith("#")
    return history


def _players(rows):
    return [r for r in rows if r.get("by") == "player"]


@every_game
def test_the_history_holds_the_students_side(kind, color):
    for entry, (_, before, after) in zip(_players(_history(kind, color)), STUDENT):
        assert scores.student_scores(entry) == pytest.approx((before, after))


@every_game
def test_what_each_move_cost_the_student(kind, color):
    losses = [scores.student_loss(e) for e in _players(_history(kind, color))]
    assert losses == pytest.approx(LOSSES, abs=1)


@every_game
def test_the_saved_game(kind, color):
    rows, _, blunders, mistakes = (
        coach_play._build_enriched_coach_move_evaluations(
            _history(kind, color), color))
    mine = [r for r in rows if r["is_user_move"]]
    assert [r["cp_loss"] for r in mine] == pytest.approx(LOSSES, abs=1)
    assert (blunders, mistakes) == (1, 1)
    # White's side, in centipawns, like an imported game.
    side = 1 if color == "white" else -1
    for row, (_, before, after) in zip(mine, STUDENT):
        assert row["eval_before"] == pytest.approx(before * side * 100, abs=1)
        assert row["eval_after"] == pytest.approx(after * side * 100, abs=1)


@every_game
def test_the_coachs_moves_do_not_swing_the_game(kind, color):
    rows, *_ = coach_play._build_enriched_coach_move_evaluations(
        _history(kind, color), color)
    for last, coach, following in zip(rows, rows[1:], rows[2:]):
        if not coach["is_user_move"]:
            assert coach["eval_before"] == last["eval_after"]
            assert coach["eval_after"] == following["eval_before"]


@every_game
def test_whole_scores_are_not_taken_for_pawns_or_the_reverse(kind, color):
    """eval_trajectory tells pawns from centipawns by a fraction, so a game
    whose every score is a whole pawn must never reach it as pawns."""
    from services.eval_trajectory import detect_trajectory

    history = _history(kind, color)
    for move in _players(history):
        move.update(eval_before=-4.0, eval_after=-4.0, cp_loss=0)
    history[-1]["move"] = "Qe7"         # not over yet
    saved = [r for r in coach_play._build_enriched_coach_move_evaluations(
        history, color)[0] if r["is_user_move"]]
    live = [{"move_number": n, "eval_before": s[0], "eval_after": s[1]}
            for n, s in enumerate((scores.white_centipawns(m, color)
                                   for m in _players(history)), 1)]
    for rows in (saved, live):
        assert all(type(r["eval_before"]) is int for r in rows)
        assert detect_trajectory(rows, 6, color == "white")[
            "position_was_already_losing"]
        # Four pawns AHEAD is not trouble, whichever side it is told from.
        assert not detect_trajectory(rows, 6, color == "black")[
            "position_was_already_losing"]


@pytest.mark.parametrize("kind", KINDS)
def test_both_colours_get_the_same_accuracy_and_gaps(kind):
    white, black = (
        coach_play._build_enriched_coach_move_evaluations(
            _history(kind, color), color) for color in COLORS)
    assert white[1] == black[1] < 100
    gaps = [[r.get("cognitive_gap") for r in game[0] if r["is_user_move"]]
            for game in (white, black)]
    assert gaps[0] == gaps[1]
    assert gaps[0][3], "the blunder was left without a reason"


class _Rows:
    def __init__(self, doc=None):
        self.doc, self.saved = doc, []

    async def find_one(self, *_a, **_k):
        return self.doc

    async def insert_one(self, doc):
        self.saved.append(doc)

    async def update_one(self, _query, update, **_k):
        if "$setOnInsert" in update and self.doc is None:
            self.doc = {**update["$setOnInsert"], **update.get("$set", {})}


class _Db:
    def __init__(self, session):
        self.coach_sessions = _Rows(session)
        self.games, self.game_analyses = _Rows(), _Rows()
        self.community_training_positions = _Rows()

    def __getattr__(self, _name):
        return _Rows()


@every_game
def test_the_saved_game_without_the_reasons(kind, color, monkeypatch):
    """The older way of saving a coach game, still there behind its setting."""
    monkeypatch.setattr(config, "PWC_GAP_ENRICHMENT", False)
    db = _Db({"session_id": "s" * 12, "user_color": color, "result": "win",
              "move_history": _history(kind, color)})
    _run(coach_play._promote_session_to_game(db, "s" * 12, "u"))
    saved = db.game_analyses.doc["stockfish_analysis"]
    assert (saved["blunders"], saved["mistakes"]) == (1, 1)
    assert [m["cp_loss"] for m in saved["move_evaluations"]] == pytest.approx(
        LOSSES, abs=1)


@every_game
def test_the_practice_made_from_the_game(kind, color):
    from services.coach_puzzle_extractor import extract_puzzles_from_coach_session

    db = _Db({"move_history": _history(kind, color), "user_color": color,
              "user_rating": 1500})
    _run(extract_puzzles_from_coach_session(db, "s" * 12, "u"))
    assert [p["cp_loss"] for p in db.community_training_positions.saved] == (
        pytest.approx([170, 550], abs=1))


@every_game
def test_the_count_of_the_one_thing_to_work_on(kind, color, monkeypatch):
    from services import mission_scoreboard

    seen = []
    monkeypatch.setattr(mission_scoreboard, "update_scoreboard",
                        lambda _board, **move: seen.append(move["cp_loss"]))
    mission_scoreboard.rebuild_scoreboard_from_history(
        {"focus_topic": "x"}, _history(kind, color), color)
    assert seen == pytest.approx(LOSSES, abs=1)


@every_game
def test_the_comment_on_todays_page(kind, color):
    from services.pwc_caption_bridge import _build_move_evaluations
    from services.realtime_coaching_feedback import generate_move_feedback

    rows = _build_move_evaluations(_history(kind, color), color)
    assert [r["cp_loss"] for r in rows if "cp_loss" in r] == pytest.approx(
        LOSSES, abs=1)

    # The word the comment is built on.
    history = _history(kind, color)
    db = _Db({"session_id": "s", "user_id": "u", "user_color": color,
              "user_rating": 1500, "move_history": history})
    words = [
        _run(generate_move_feedback(db, "s", n, "u")).user_move_quality
        for n in (2, 4, 5)
    ]
    assert words[0] in ("mistake", "blunder")
    assert words[1] == "blunder"
    assert words[2] not in ("inaccuracy", "mistake", "blunder")


def test_no_score_is_not_a_level_game():
    assert scores.student_scores({"eval_before": 1.0}) is None
    assert scores.student_loss({"eval_before": 1.0, "cp_loss": 300}) is None
    assert scores.white_scores({}, "black") is None
    assert scores.white_side(None, "black") is None
    assert str(scores.white_side(0.0, "black")) == "0.0"
