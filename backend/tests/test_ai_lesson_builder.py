"""AI lesson builder: the writer chooses and writes English; the board and
engine supply every move; failed steps are dropped."""

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import chess  # noqa: E402

from services import ai_lesson_builder as alb  # noqa: E402

# Made-up positions (no cohort data in git).
# White to move; Qd8+ is a queen check (and mate); h3 is the "played" move.
FEN_WIN = "6k1/5ppp/8/8/8/8/5PPP/3Q2K1 w - - 0 1"
# Black to move; f5 is a quiet pawn move that strikes at the e4 pawn.
FEN_QUIET = "4k3/5p2/8/8/4P3/8/8/4K3 b - - 0 1"


def _uci(fen, san):
    return chess.Board(fen).parse_san(san).uci()


def _game(gid, result="0-1", color="white"):
    return {"game_id": gid, "user_id": "S", "user_color": color, "result": result, "pgn": ""}


def _mev(fen, mn, best, played, eval_before, cp, candidates=None):
    board = chess.Board(fen)
    best_san = board.san(board.parse_san(best))
    if candidates is None:  # one stored search: best clearly on top
        candidates = [{"move_san": best_san, "eval_cp": 900}, {"move_san": "zz1", "eval_cp": 300},
                      {"move_san": "zz2", "eval_cp": 200}]
    return {"move_number": mn, "fen_before": fen, "best_move_uci": _uci(fen, best),
            "move_uci": _uci(fen, played), "eval_before": eval_before, "cp_loss": cp,
            "mate_info": None, "candidates": candidates}


def _data():
    games = [_game("G1"), _game("G2", result="1-0", color="black")]
    analyses = {
        "G1": {"stockfish_analysis": {"move_evaluations": [
            _mev(FEN_WIN, 23, "Qd8+", "h3", 755, 691),
            _mev(FEN_WIN, 24, "Qd8+", "h3", 600, 300),
            _mev(FEN_WIN, 25, "Qd8+", "h3", 500, 200),
        ]}},
        # Black student, White-relative eval -128 = +128 for Black.
        "G2": {"stockfish_analysis": {"move_evaluations": [
            _mev(FEN_QUIET, 17, "f5", "Kd7", -128, 134),
        ]}},
    }
    return games, analyses


def test_notation_detector():
    for s in ("play Nf3", "e4 is good", "O-O now", "exd5", "Qh6+", "e8=Q"):
        assert alb.has_chess_notation(s), s
    for s in ("Look at your checks first.", "Your queen can help.", "Be careful, a plan matters."):
        assert not alb.has_chess_notation(s), s


def test_candidates_tags_and_board_facts():
    games, analyses = _data()
    cands = {c["id"]: c for c in alb.candidates_from_games(games, analyses)}
    c = cands["G1:m23"]
    assert "convert_won_games" in c["tags"]
    assert c["expected"]["move_san"] == "Qd8#"
    assert c["facts"]["best_gives_check"] and not c["facts"]["best_is_capture"]
    assert c["facts"]["best_piece"] == "queen"
    q = cands["G2:m17"]
    assert q["facts"]["student_score_cp"] == 128  # flipped for Black
    assert "quiet_plan" in q["tags"]
    assert q["facts"]["best_is_pawn_move"] and q["facts"]["best_is_pawn_break"]


def test_endgame_lessons_are_legal_outside_positions():
    cands = alb.endgame_lesson_candidates()
    assert cands, "data/endgames.json should give outside positions"
    for c in cands:
        assert alb.board_facts(c["fen"], c["expected"]["move_uci"]) is not None


def _draft(steps, why="You {convert_won_games.often} reach a winning game."):
    return {"need_key": "convert_won_games", "need_title": "Finishing a won game",
            "position_tag": "convert_won_games", "why": why,
            "idea": "Look at every check and capture first.", "steps": steps}


def test_validate_drops_failed_claims_and_never_takes_moves_from_writer():
    games, analyses = _data()
    cands = alb.candidates_from_games(games, analyses)
    summary = alb.evidence_summary(games, cands)
    steps = [
        {"candidate_id": "G1:m23", "question": "Which check keeps the attack?", "hint": "A check.",
         "expected": "h3"},                                                    # writer move ignored
        {"candidate_id": "G1:m24", "question": "Which move?", "hint": "Use your king."},   # king: false
        {"candidate_id": "G1:m25", "question": "Play Qd8 here?", "hint": ""},  # notation: dropped
        {"candidate_id": "nope", "question": "?", "hint": ""},                  # not verified
    ]
    lesson = alb.validate_lesson(_draft(steps), cands, "S", ["G1", "G2"], summary)
    assert [s["candidate_id"] for s in lesson["steps"]] == ["G1:m23"]
    assert lesson["steps"][0]["expected_answer"]["move_san"] == "Qd8#"
    assert not lesson["shown"]  # fewer than MIN_STEPS
    assert len(lesson["dropped"]) == 3
    assert lesson["why"] == "You often reach a winning game."


def test_numbers_must_come_from_evidence():
    games, analyses = _data()
    cands = alb.candidates_from_games(games, analyses)
    steps = [{"candidate_id": f"G1:m{n}", "question": "Which check is best?", "hint": "A check."}
             for n in (23, 24, 25)]
    ok = alb.validate_lesson(_draft(steps), cands, "S", ["G1"], alb.evidence_summary(games, cands))
    assert ok["shown"], ok["not_shown_reasons"]
    for why in ("You lost 13 won games.", "In {convert_won_games.games} games you were winning."):
        bad = alb.validate_lesson(_draft(steps, why=why), cands, "S", ["G1"],
                                  alb.evidence_summary(games, cands))
        assert not bad["shown"]
        assert any("number" in r for r in bad["not_shown_reasons"]), bad["not_shown_reasons"]


def test_student_text_is_plain_english():
    assert alb.plain_text_failures("Look at every check first.") == []
    assert alb.plain_text_failures("You won 60% of these.")
    assert alb.plain_text_failures("The engine likes this move.")
    assert alb.plain_text_failures("This is a very long sentence that keeps going and going past twelve words.")
    assert alb.plain_text_failures("Prophylactic thinking matters.")


def test_other_students_game_is_dropped():
    games, analyses = _data()
    cands = alb.candidates_from_games(games, analyses)
    steps = [{"candidate_id": f"G1:m{n}", "question": "Which check?", "hint": ""} for n in (23, 24, 25)]
    lesson = alb.validate_lesson(_draft(steps), cands, "S", ["G2"], alb.evidence_summary(games, cands))
    assert not lesson["steps"]


def test_memory_key_and_answer_args():
    games, analyses = _data()
    cands = alb.candidates_from_games(games, analyses)
    steps = [{"candidate_id": f"G1:m{n}", "question": "Which check?", "hint": ""} for n in (23, 24, 25)]
    lesson = alb.validate_lesson(_draft(steps), cands, "S", ["G1"], alb.evidence_summary(games, cands))
    assert lesson["memory_topic_key"] == "lesson:ai:convert_won_games"
    args = alb.answer_record_args(lesson, lesson["steps"][0], True, "none")
    assert args["topic_key"] == "lesson:ai:convert_won_games"
    assert args["item_id"] == "convert_won_games:G1:m23"
    assert args["surface"] == "ai_lesson" and args["ref_kind"] == "lesson"


def test_build_lesson_with_writer_reply():
    games, analyses = _data()
    reply = json.dumps(_draft([{"candidate_id": f"G1:m{n}", "question": "Which check?", "hint": "A check."}
                               for n in (23, 24, 25)]))

    async def writer(system, user):
        assert "NEVER write a chess move" in system
        assert "G1:m23" in user
        return "```json\n" + reply + "\n```"

    lesson = asyncio.run(alb.build_lesson("S", games, analyses, [], writer=writer, include_outside=False))
    assert lesson["shown"]
    assert len(lesson["steps"]) == 3


def test_r129_one_search_gap_rule():
    """Keep a step only if ONE stored search puts the answer 50 cp or more above
    the played move; drop it when the stored best is not top of its own search
    or no search is stored."""
    games = [_game("G1")]
    analyses = {"G1": {"stockfish_analysis": {"move_evaluations": [
        _mev(FEN_WIN, 23, "Qd8+", "h3", 755, 691),                                  # gap 700: kept
        _mev(FEN_WIN, 24, "Qd8+", "h3", 600, 300,
             [{"move_san": "Qd8#", "eval_cp": 300}, {"move_san": "h3", "eval_cp": 270}]),  # gap 30
        _mev(FEN_WIN, 25, "Qd8+", "h3", 500, 200,
             [{"move_san": "g3", "eval_cp": 400}, {"move_san": "Qd8#", "eval_cp": 390}]),  # not top
        _mev(FEN_WIN, 26, "Qd8+", "h3", 500, 200, []),                              # no search
    ]}}}
    cands = {c["id"]: c for c in alb.candidates_from_games(games, analyses)}
    assert cands["G1:m23"]["facts"]["one_search_gap_cp"] == 700
    assert alb.check_step(cands["G1:m23"]) == []
    assert any("under 50" in r for r in alb.check_step(cands["G1:m24"]))
    assert any("not first" in r for r in alb.check_step(cands["G1:m25"]))
    assert any("no one-search" in r for r in alb.check_step(cands["G1:m26"]))


def test_wing_two_ways_and_clock_claims_cite_evidence():
    # Black to move; ...b5 goes to the queenside, where Black has more.
    fen_wing = "4k3/ppp5/8/8/8/8/P7/4K3 b - - 0 1"
    # White to move; the e5 knight can be taken by the d4 pawn or the f3 knight.
    fen_two = "4k3/8/8/4n3/3P4/5N2/8/4K3 w - - 0 1"
    games = [_game("G1", result="1-0", color="black"), _game("G2")]
    analyses = {
        "G1": {"stockfish_analysis": {"move_evaluations": [
            _mev(fen_wing, 30, "b5", "Kd7", -100, 120)]}},
        "G2": {"stockfish_analysis": {"move_evaluations": [
            _mev(fen_two, 30, "dxe5", "Kd2", 50, 300)]}},
    }
    cands = {c["id"]: c for c in alb.candidates_from_games(games, analyses)}
    w = cands["G1:m30"]["facts"]
    assert w["best_stronger_on_wing"] is True
    assert alb.word_claim_failures("Push where you are stronger.", w) == []
    assert alb.word_claim_failures("Push on the side where you want to attack.", w)
    t = cands["G2:m30"]["facts"]
    assert t["best_capturers_on_target"] == 2
    ev = []
    assert alb.word_claim_failures("There are two ways to capture.", t, ev) == []
    assert {"phrase": "two ways", "fact": "best_capturers_on_target", "value": 2} in ev
    assert alb.word_claim_failures("You had little time left.", dict(t, clock_seconds_left=14.1)) == []
    assert alb.word_claim_failures("You had little time left.", dict(t, clock_seconds_left=300.0))


def test_delivery_grades_through_the_verified_grader():
    games, analyses = _data()
    cand = [c for c in alb.candidates_from_games(games, analyses) if c["id"] == "G1:m23"][0]
    d = alb.step_delivery(cand, "convert_won_games")
    assert d["url"] == "/game/G1?move=23&find=1"
    assert d["puzzle_id"] == "G1_m23"
    assert "lab/evaluate-move" in d["graded_by"] and "MIN_NAMING_GAP_CP=50" in d["graded_by"]
    assert d["then_play_from"]["practice_position"]["fen"] == FEN_WIN


def test_space_line_and_no_tactics_checks():
    # White to move. e5 goes into Black's half (rank 5) and lets the c1... no:
    # here the d3 bishop is behind e4; after e5 the bishop sees through e4.
    b = chess.Board("4k3/8/8/8/4P3/3B4/8/4K3 w - - 0 1")
    e5 = b.parse_san("e5")
    assert alb.pawn_gains_space(b, e5) is True
    assert alb.pawn_opens_line(b, e5) is True
    # A pawn push with no piece behind it opens nothing; a rank-3 push gains no space.
    b2 = chess.Board("4k3/8/8/8/8/8/P7/4K3 w - - 0 1")
    a3 = b2.parse_san("a3")
    assert alb.pawn_gains_space(b2, a3) is False and alb.pawn_opens_line(b2, a3) is False
    # Black: ...e5 is rank 5 for Black = not the opponent's half; ...e4 later would be.
    b3 = chess.Board("4k3/4p3/8/8/8/8/8/4K3 b - - 0 1")
    assert alb.pawn_gains_space(b3, b3.parse_san("e5")) is False
    # Free queen on the board: a tactic chance exists, so "no tactics" fails.
    assert alb.no_tactic_chance("4k3/8/8/8/8/8/3q4/3RK3 w - - 0 1") is False
    assert alb.no_tactic_chance("4k3/8/8/8/8/8/8/4K3 w - - 0 1") is True
    f = {"no_tactic_chance": False, "best_gains_space": True, "best_opens_line": False}
    assert alb.word_claim_failures("No tactics here.", f)
    assert alb.word_claim_failures("This gains space.", f) == []
    assert alb.word_claim_failures("It opens a line.", f)
