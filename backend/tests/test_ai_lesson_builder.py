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
        # m22 sets up m23 as an advantage already there (after m22: 700 - 10 = +690).
        # m24: after m23 the student stood at 755 - 691 = +64, so the +600 was handed over.
        # m25: after m24 the student stood at 600 - 300 = +300; the +200 more is the smaller part.
        "G1": {"stockfish_analysis": {"move_evaluations": [
            _mev(FEN_WIN, 22, "Qd8+", "h3", 700, 10),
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


def test_endgame_steps_come_only_from_the_validated_theory_tree(tmp_path):
    """Coordinator 16 Dec: data/endgames.json is broken (its rook_checkmate
    opened 1.Re4+ Kxe4); steps come only from the theory tree, every start
    position must be a valid board, and a first move that hangs is refused."""
    assert alb.moved_piece_hangs("8/8/8/4k3/8/8/4R3/4K3 w - - 0 1", "e2e4") is True
    ids = {c["id"] for c in alb.endgame_lesson_candidates()}
    assert "endgame:basic_mates/rook_mate" in ids
    assert all(alb.check_step(c) == [] for c in alb.endgame_lesson_candidates())
    pos = lambda fen, uci, san, side="white": {"fen": fen, "correct_move_uci": uci, "correct_move_san": san,
                                               "side_to_move": side}
    tree = {"basic_mates": {"lessons": {
        "good": {"positions": [pos("7k/8/8/4K3/8/8/8/R7 w - - 0 1", "a1a7", "Ra7")]},
        "hangs": {"positions": [pos("8/8/8/4k3/8/8/4R3/4K3 w - - 0 1", "e2e4", "Re4+")]},
        "two_kings_touch": {"positions": [pos("8/8/8/8/8/8/8/Kk6 w - - 0 1", "a1a2", "Ka2")]},
        "bad_later": {"positions": [pos("7k/8/8/4K3/8/8/8/R7 w - - 0 1", "a1a7", "Ra7"),
                                    pos("7k/8/8/4K3/8/8/8/R7 w - - 0 1", "a1a9", "Ra9")]},
        "unpublished": {"positions": [pos("7k/8/8/4K3/8/8/8/R7 w - - 0 1", "a1a7", "Ra7")]},
    }}}
    f = tmp_path / "tree.json"
    f.write_text(json.dumps(tree), encoding="utf-8")
    got = alb.endgame_lesson_candidates(f, publishable=lambda lid: lid != "basic_mates/unpublished")
    assert [c["id"] for c in got] == ["endgame:basic_mates/good"]
    d = alb.step_delivery(got[0], "convert_won_games")
    assert d["url"] == "/endgames/basic_mates/good" and "check-move" in d["graded_by"]


def _draft(steps, why="You {convert_won_games.often} reach a winning game.", worked="G1:m23"):
    return {"need_key": "convert_won_games", "need_title": "Finishing a won game",
            "position_tag": "convert_won_games", "why": why,
            "concept": "When you are winning, look at checks first.",
            "worked_example": {"candidate_id": worked, "intro": "Here is a winning game of yours."},
            "steps": steps}


def test_ai_never_explains_and_never_supplies_the_answer():
    games, analyses = _data()
    cands = alb.candidates_from_games(games, analyses)
    summary = alb.evidence_summary(games, cands)
    steps = [
        {"candidate_id": "G1:m24", "question": "Which check here?", "hint": "Try Qd8.", "expected": "h3"},
        {"candidate_id": "G1:m25", "question": "This works because it is mate.", "hint": ""},  # AI 'because'
        {"candidate_id": "G1:m25", "question": "Is Qh7 good?", "hint": ""},   # not a legal move there
        {"candidate_id": "nope", "question": "?", "hint": ""},
    ]
    lesson = alb.validate_lesson(_draft(steps), cands, "S", ["G1", "G2"], summary)
    assert lesson["worked_example"]["candidate_id"] == "G1:m23"
    assert [p["candidate_id"] for p in lesson["practice"]] == ["G1:m24"]
    assert lesson["practice"][0]["expected_answer"]["move_san"] == "Qd8#"   # never the writer's "h3"
    reasons = {d["candidate_id"] + str(i): d["reasons"] for i, d in enumerate(lesson["dropped"])}
    assert any("because" in " ".join(r) for r in reasons.values())
    assert any("not a legal move" in " ".join(r) for r in reasons.values())
    assert not lesson["shown"]  # one practice position is not enough


def test_worked_example_reasons_come_only_from_evidence():
    games, analyses = _data()
    analyses["G1"]["stockfish_analysis"]["move_evaluations"][0]["pv_after_best"] = []
    cand = [c for c in alb.candidates_from_games(games, analyses) if c["id"] == "G1:m23"][0]
    why = alb.why_evidence(cand)
    assert why, "Qd8# must be explained by the board"
    assert all(w["source"].split()[0] in ("said_on_board.describe", "tactic_opportunity", "stored",
                                          "stored_line_verifier") for w in why)
    assert any("checkmate" in w["text"] for w in why)


def test_reasoning_is_checked_by_the_typed_claim_checker():
    games, analyses = _data()
    cand = [c for c in alb.candidates_from_games(games, analyses) if c["id"] == "G1:m23"][0]
    rc = alb.reason_check(cand)
    by = {o["text"]: o for o in rc["options"]}
    assert by["It gives check."]["board_says"] is True
    from services import said_on_board
    for text, o in by.items():  # every shown verdict is the checker's own
        said = said_on_board.claim(cand["fen"], cand["expected"]["move_uci"], text)
        assert said["true"] is o["board_says"] and said["true"] is not None
        assert o["reply"]
    assert sum(o["board_says"] for o in rc["options"]) <= alb.MAX_TRUE_REASONS
    assert any(not o["board_says"] for o in rc["options"])  # a real choice
    # an option the board cannot rule on is not offered
    assert all(o["board_says"] is not None for o in rc["options"])
    assert "said_on_board.claim" in rc["typed"]


def test_numbers_stay_out_of_prose_but_moves_are_allowed():
    assert alb.plain_text_failures("Find Re8+ here.") == []
    assert alb.plain_text_failures("You won 60% of these.")
    assert alb.plain_text_failures("Opposition and outpost are fine words.") == []
    games, analyses = _data()
    cands = alb.candidates_from_games(games, analyses)
    steps = [{"candidate_id": f"G1:m{n}", "question": "Which check is best?", "hint": "A check."} for n in (24, 25)]
    ok = alb.validate_lesson(_draft(steps), cands, "S", ["G1"], alb.evidence_summary(games, cands))
    assert ok["shown"], ok["not_shown_reasons"]
    for why in ("You lost 13 won games.", "In {convert_won_games.games} games you were winning."):
        bad = alb.validate_lesson(_draft(steps, why=why), cands, "S", ["G1"], alb.evidence_summary(games, cands))
        assert not bad["shown"]
        assert any("number" in r for r in bad["not_shown_reasons"]), bad["not_shown_reasons"]
    bad = alb.validate_lesson(dict(_draft(steps), concept="Play Qd8 when you can."), cands, "S", ["G1"],
                              alb.evidence_summary(games, cands))
    assert any("concept" in r for r in bad["not_shown_reasons"])


def test_other_students_game_is_dropped():
    games, analyses = _data()
    cands = alb.candidates_from_games(games, analyses)
    steps = [{"candidate_id": f"G1:m{n}", "question": "Which check?", "hint": ""} for n in (24, 25)]
    lesson = alb.validate_lesson(_draft(steps), cands, "S", ["G2"], alb.evidence_summary(games, cands))
    assert not lesson["steps"]


def test_memory_key_and_answer_args():
    games, analyses = _data()
    cands = alb.candidates_from_games(games, analyses)
    steps = [{"candidate_id": f"G1:m{n}", "question": "Which check?", "hint": ""} for n in (24, 25)]
    lesson = alb.validate_lesson(_draft(steps), cands, "S", ["G1"], alb.evidence_summary(games, cands))
    assert lesson["memory_topic_key"] == "lesson:ai:convert_won_games"
    args = alb.answer_record_args(lesson, lesson["steps"][0], True, "none")
    assert args["item_id"] == "convert_won_games:G1:m23"
    assert args["surface"] == "ai_lesson" and args["ref_kind"] == "lesson"


def test_build_lesson_with_writer_reply():
    games, analyses = _data()
    reply = json.dumps(_draft([{"candidate_id": f"G1:m{n}", "question": "Which check?", "hint": "A check."}
                               for n in (24, 25)]))

    async def writer(system, user):
        assert "NEVER explain why a move works" in system
        assert "G1:m23" in user
        return "```json\n" + reply + "\n```"

    lesson = asyncio.run(alb.build_lesson("S", games, analyses, [], writer=writer, include_outside=False))
    assert lesson["shown"], lesson["not_shown_reasons"]
    assert lesson["worked_example"] and len(lesson["practice"]) == 2
    assert lesson["concept"]["source"].startswith("AI general")


def test_r129_one_search_gap_rule():
    games = [_game("G1")]
    analyses = {"G1": {"stockfish_analysis": {"move_evaluations": [
        _mev(FEN_WIN, 23, "Qd8+", "h3", 755, 691),
        _mev(FEN_WIN, 24, "Qd8+", "h3", 600, 300,
             [{"move_san": "Qd8#", "eval_cp": 300}, {"move_san": "h3", "eval_cp": 270}]),
        _mev(FEN_WIN, 25, "Qd8+", "h3", 500, 200,
             [{"move_san": "g3", "eval_cp": 400}, {"move_san": "Qd8#", "eval_cp": 390}]),
        _mev(FEN_WIN, 26, "Qd8+", "h3", 500, 200, []),
    ]}}}
    cands = {c["id"]: c for c in alb.candidates_from_games(games, analyses)}
    assert cands["G1:m23"]["facts"]["one_search_gap_cp"] == 700
    assert alb.check_step(cands["G1:m23"]) == []
    assert any("under 50" in r for r in alb.check_step(cands["G1:m24"]))
    assert any("not first" in r for r in alb.check_step(cands["G1:m25"]))
    assert any("no one-search" in r for r in alb.check_step(cands["G1:m26"]))


def test_concrete_claims_cite_evidence_and_strategy_words_pass():
    fen_two = "4k3/8/8/4n3/3P4/5N2/8/4K3 w - - 0 1"
    games = [_game("G2")]
    analyses = {"G2": {"stockfish_analysis": {"move_evaluations": [_mev(fen_two, 30, "dxe5", "Kd2", 50, 300)]}}}
    t = [c for c in alb.candidates_from_games(games, analyses) if c["id"] == "G2:m30"][0]["facts"]
    ev = []
    assert alb.word_claim_failures("There are two ways to capture.", t, ev) == []
    assert {"phrase": "two ways", "fact": "best_capturers_on_target", "value": 2} in ev
    assert alb.word_claim_failures("You had little time left.", dict(t, clock_seconds_left=14.1)) == []
    assert alb.word_claim_failures("You had little time left.", dict(t, clock_seconds_left=300.0))
    assert alb.word_claim_failures("This gives check.", t)            # concrete and false
    for strategy in ("It gains space.", "No tactics here.", "Use the outpost.", "Play where you are stronger."):
        assert alb.word_claim_failures(strategy, t) == [], strategy


def test_delivery_grades_through_the_verified_grader():
    games, analyses = _data()
    cand = [c for c in alb.candidates_from_games(games, analyses) if c["id"] == "G1:m23"][0]
    d = alb.step_delivery(cand, "convert_won_games")
    assert d["url"] == "/game/G1?move=23&find=1"
    assert d["puzzle_id"] == "G1_m23"
    assert "lab/evaluate-move" in d["graded_by"] and "MIN_NAMING_GAP_CP=50" in d["graded_by"]


def test_worked_example_shows_and_does_not_ask():
    """Coordinator 16 Dec: the worked example SHOWS the position, the move,
    the stored line played out and the tool reasons; practice asks."""
    games, analyses = _data()
    cands = alb.candidates_from_games(games, analyses)
    steps = [{"candidate_id": f"G1:m{n}", "question": "Which check is best?", "hint": "A check."} for n in (24, 25)]
    lesson = alb.validate_lesson(_draft(steps), cands, "S", ["G1"], alb.evidence_summary(games, cands))
    w = lesson["worked_example"]
    assert lesson["shown"] and w["role"] == "worked_example" and "question" not in w
    assert w["show"]["move_san"] == "Qd8#" and w["show"]["frames"][0]["san"] == "Qd8#"
    assert chess.Board(w["show"]["frames"][0]["fen"]).is_checkmate()
    t = w["delivery"]["turn"]
    assert t["kind"] == "moment" and t["arrows"] == [["d1", "d8", "green"]] and t["note"]
    assert w["delivery"]["graded_by"] == "shown, not graded"
    asks = dict(_draft(steps), worked_example={"candidate_id": "G1:m23", "intro": "What would you play?"})
    bad = alb.validate_lesson(asks, cands, "S", ["G1"], alb.evidence_summary(games, cands))
    assert not bad["shown"] and any("asks a question" in " ".join(d["reasons"]) for d in bad["dropped"])


def test_needs_are_closed_ids_with_checked_citations_and_rule_set_confidence():
    """Direction 16 Dec: the AI names needs as canonical catalogue ids with
    citations; the code checks every citation and sets the confidence."""
    games, analyses = _data()
    cands = alb.candidates_from_games(games, analyses)
    assert len(alb.catalogue()) == 523
    draft = [
        {"need_id": "CG-16-18", "evidence": ["G1:m23", "G1:m24", "G1:m25", "G2:m17", "nope"],
         "confidence": "observed"},                       # the AI may not set this
        {"need_id": "CG-99-99", "evidence": ["G1:m23", "G1:m24"]},   # not canonical
        {"need_id": "CG-01-01", "evidence": ["G1:m23", "G1:m24"]},   # canonical, no evidence rule here
        {"need_id": "CG-17-09", "evidence": ["G2:m17"]},             # one position is not enough
    ]
    out = alb.validate_needs(draft, cands, "S", ["G1", "G2"])
    assert [n["need_id"] for n in out["needs"]] == ["CG-16-18"]
    # m24 is a chance the opponent handed over: never CG-16-18 (Step 6).
    need = out["needs"][0]
    assert need["name"] == "Winning-position judgment"
    assert need["memory_topic_key"] == "lesson:ai:cg-16-18" and need["concepts"] == ["CG-16-18"]
    assert need["confidence"] == "tentative"   # one game only, whatever the draft said
    assert [e["candidate_id"] for e in need["evidence"]] == ["G1:m23", "G1:m25"]
    assert {r["candidate_id"] for r in need["rejected_citations"]} == {"G1:m24", "G2:m17", "nope"}
    why = {d["need_id"]: " ".join(d["reasons"]) for d in out["dropped"]}
    assert "canonical" in why["CG-99-99"] and "closed map" in why["CG-01-01"] and "fewer" in why["CG-17-09"]
    with_refs = alb.validate_needs([{"need_id": "CG-16-18", "evidence": ["G1:m23", "G1:m25"],
                                     "profile_refs": ["1b-real", "made-up"]}], cands, "S", ["G1"],
                                   profile_text='<a id="1b-real"></a>[observed] text')
    assert with_refs["needs"][0]["profile_refs"] == ["1b-real"]
    other = alb.validate_needs([{"need_id": "CG-16-18", "evidence": ["G1:m23", "G1:m25"]}], cands, "S", ["G2"])
    assert other["needs"] == []   # another student's game never counts


def test_every_need_rule_points_at_a_canonical_id():
    cat = alb.catalogue()
    assert set(alb.NEED_EVIDENCE) <= set(cat)


def _origin_data():
    """One game, White student. Each costly move at a winning score, with the
    score after the previous move chosen to sit on each side of the rule."""
    mevs = [
        _mev(FEN_WIN, 10, "Qd8+", "h3", 50, 0),      # after m10: +50 (not costly: only a previous move)
        _mev(FEN_WIN, 11, "Qd8+", "h3", 450, 400),   # gift 400 > 50: handed -> CG-05-10; after: +50
        _mev(FEN_WIN, 12, "Qd8+", "h3", 400, 160),   # gift 350 > 50: handed; after: +240
        _mev(FEN_WIN, 13, "Qd8+", "h3", 420, 200),   # gift 180 <= 240: established -> CG-16-18; after: +220
        _mev(FEN_WIN, 14, "Qd8+", "h3", 440, 250),   # gift 220 == 220: established (not larger)
    ]
    mate = dict(_mev(FEN_WIN, 15, "Qd8+", "h3", 900, 400), mate_info={"mate_in": 3})
    return [_game("G9")], {"G9": {"stockfish_analysis": {"move_evaluations": mevs + [mate]}}}


def test_a_handed_chance_never_lands_in_cg_16_18_and_an_established_one_never_in_cg_05_10():
    """Step 6 (coordinator, approved split): CG-05-10 = the opponent just handed
    the chance; CG-16-18 = the advantage was already there. Never both."""
    games, analyses = _origin_data()
    cands = {c["id"]: c for c in alb.candidates_from_games(games, analyses)}
    origin = {cid: c["facts"]["advantage_origin"] for cid, c in cands.items()}
    assert origin["G9:m11"] == alb.ORIGIN_HANDED and origin["G9:m12"] == alb.ORIGIN_HANDED
    assert origin["G9:m13"] == alb.ORIGIN_ESTABLISHED and origin["G9:m14"] == alb.ORIGIN_ESTABLISHED
    assert origin["G9:m15"] is None             # mate score: not classified, in neither need
    assert cands["G9:m11"]["facts"]["score_after_previous_cp"] == 50
    assert cands["G9:m11"]["facts"]["opponent_gift_cp"] == 400
    a_rule, b_rule = alb.NEED_EVIDENCE["CG-05-10"]["test"], alb.NEED_EVIDENCE["CG-16-18"]["test"]
    for c in cands.values():
        assert not (a_rule(c) and b_rule(c))
        if c["facts"]["advantage_origin"] == alb.ORIGIN_HANDED:
            assert not b_rule(c)
        if c["facts"]["advantage_origin"] == alb.ORIGIN_ESTABLISHED:
            assert not a_rule(c)
    out = alb.validate_needs([{"need_id": "CG-05-10", "evidence": ["G9:m11", "G9:m12", "G9:m13"]},
                              {"need_id": "CG-16-18", "evidence": ["G9:m11", "G9:m13", "G9:m14"]}],
                             list(cands.values()), "S", ["G9"])
    got = {n["need_id"]: n for n in out["needs"]}
    assert [e["candidate_id"] for e in got["CG-05-10"]["evidence"]] == ["G9:m11", "G9:m12"]
    assert [r["candidate_id"] for r in got["CG-05-10"]["rejected_citations"]] == ["G9:m13"]
    assert [e["candidate_id"] for e in got["CG-16-18"]["evidence"]] == ["G9:m13", "G9:m14"]
    assert [r["candidate_id"] for r in got["CG-16-18"]["rejected_citations"]] == ["G9:m11"]
    assert got["CG-05-10"]["name"] == "Last-move awareness"


def test_need_split_same_input_same_output():
    games, analyses = _origin_data()
    draft = [{"need_id": "CG-05-10", "evidence": ["G9:m11", "G9:m12"]},
             {"need_id": "CG-16-18", "evidence": ["G9:m13", "G9:m14"]}]
    runs = [json.dumps(alb.validate_needs(draft, alb.candidates_from_games(games, analyses), "S", ["G9"]),
                       sort_keys=True, default=str) for _ in range(2)]
    assert runs[0] == runs[1]
