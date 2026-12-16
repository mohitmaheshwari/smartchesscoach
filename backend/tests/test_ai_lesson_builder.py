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


def _mev(fen, mn, best, played, eval_before, cp):
    return {"move_number": mn, "fen_before": fen, "best_move_uci": _uci(fen, best),
            "move_uci": _uci(fen, played), "eval_before": eval_before, "cp_loss": cp,
            "mate_info": None}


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


def _draft(steps, why="In {convert_won_games.games} of your {games} games you were winning."):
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
    assert lesson["why"] == "In 1 of your 2 games you were winning."


def test_numbers_must_come_from_evidence():
    games, analyses = _data()
    cands = alb.candidates_from_games(games, analyses)
    steps = [{"candidate_id": f"G1:m{n}", "question": "Which check is best?", "hint": "A check."}
             for n in (23, 24, 25)]
    ok = alb.validate_lesson(_draft(steps), cands, "S", ["G1"], alb.evidence_summary(games, cands))
    assert ok["shown"], ok["not_shown_reasons"]
    bad = alb.validate_lesson(_draft(steps, why="You lost 13 won games."), cands, "S", ["G1"],
                              alb.evidence_summary(games, cands))
    assert not bad["shown"]
    assert any("number" in r for r in bad["not_shown_reasons"])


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
