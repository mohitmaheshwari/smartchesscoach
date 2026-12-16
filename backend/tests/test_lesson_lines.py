"""A bad lesson line must not come back (Milestone 1, Step 3b).

Three guards over the lines the app serves (traps.json, both practice modes,
the endgame theory tree, and opening_curriculum.json: variations, tree paths,
opening traps, critical positions):

1. Board, always: every start position is legal (board.is_valid(): the side
   not to move is not in check, both kings are present) and every move is legal.
2. Evidence, always: every served line has a passing engine record in
   data/lesson_line_evidence.json for exactly its current moves.  Editing a
   line without re-running scripts/validate_lesson_lines.py --write-evidence
   fails here.  A trap that cannot pass is switched off with
   publication_status "quarantined" (curriculum_content_validator stops
   serving it) and needs no record.  An opening variation that cannot pass is
   moved under "quarantined_variations" with a reason (nothing reads that key).
3. Engine, when STOCKFISH_PATH is set: re-grade every served line now.

Hard failures (the test fails): an illegal start or move; a student move that
loses 150 cp or more, allows mate, or gives away an endgame result; an
opponent move off the engine's choice that is neither explained nor bait,
except an opponent setup move up to move 12 within 100 cp (opening theory).
Everything softer is written to data/lesson_lines_review.json and printed by
test_review_items_are_shown, never hidden.
"""

import json
import os
import shlex
import sys
import warnings
from pathlib import Path

import chess
import chess.engine
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from services.lesson_line_validation import (  # noqa: E402
    EVIDENCE_PATH,
    OPENINGS_PATH,
    REVIEW_PATH,
    TRAPS_PATH,
    all_lines,
    grade_line,
    legality_failures,
    open_engine,
)


def _quarantined_trap_ids():
    out = set()
    for family, traps in json.loads(TRAPS_PATH.read_text(encoding="utf-8")).items():
        if str(family).startswith("_") or not isinstance(traps, list):
            continue
        for trap in traps:
            if isinstance(trap, dict) and trap.get("publication_status") == "quarantined":
                out.add(f"{family}/{trap.get('practice_key') or trap.get('name')}")
    return out


def _served_lines():
    off = _quarantined_trap_ids()
    return [
        line for line in all_lines()
        if not (line.source == "traps" and line.key.rsplit(":", 1)[0] in off)
    ]


def test_there_are_lines_to_check():
    sources = {line.source for line in _served_lines()}
    assert sources == {"traps", "theory_tree", "openings"}


def test_every_start_position_is_legal():
    bad = [line.key for line in all_lines() if not chess.Board(line.start_fen).is_valid()]
    assert bad == []


def test_an_illegal_start_is_caught():
    # The old endgames.json rook lesson: the rook on e2 already checks the
    # king on e5 with White to move.  Engines crash on such positions.
    from services.lesson_line_validation import LessonLine

    line = LessonLine(source="traps", key="probe", start_fen="8/8/8/4k3/8/8/4R3/4K3 w - - 0 1",
                      moves=["Re4+"], student_color="white", graded_from=0)
    assert legality_failures(line)[0]["problem"] == "illegal_start_position"


def test_every_move_is_legal():
    bad = [f for line in all_lines() for f in legality_failures(line)]
    assert bad == []


def test_every_served_line_has_passing_engine_evidence():
    evidence = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))["lines"]
    problems = []
    for line in _served_lines():
        name = f"{line.source}:{line.key}"
        record = evidence.get(name)
        if record is None:
            problems.append(f"{name}: no engine record")
        elif record["line_hash"] != line.line_hash():
            problems.append(f"{name}: line changed since its engine check")
        elif not record["passed"]:
            problems.append(f"{name}: engine check failed ({record['failures']} failures)")
    assert problems == []


def test_review_items_are_shown():
    """Not a failure: the moves a person should read, printed every run."""
    items = json.loads(REVIEW_PATH.read_text(encoding="utf-8"))["items"]
    lines = [
        f"{i['lesson']} #{i['index']} {i['role']} {i['move']}: {i['problem']} "
        f"(loss {i['loss_cp']} cp, engine best {i['engine_best']})"
        for i in items
    ]
    print(f"\n{len(lines)} lesson moves for review (data/lesson_lines_review.json):")
    print("\n".join(lines))
    if lines:
        warnings.warn(f"{len(lines)} lesson moves need a person's review: see data/lesson_lines_review.json")
    assert all(i["problem"] in {"student_move_inexact", "bait", "explained_deviation", "opening_reply",
                                "student_gamble", "decided_review", "gambit_trick", "cautionary"}
               for i in items)
    # A cautionary item must carry the authored decision, so the reviewer can
    # see who let an unsound gambit through and under which rule.
    assert all(i.get("decision") for i in items if i["problem"] == "cautionary")


def test_thresholds_are_the_agreed_ones():
    from services import lesson_line_validation as v

    assert (v.HARD_LOSS_CP, v.OPENING_REPLY_MAX_CP, v.OPENING_PHASE_LAST_MOVE) == (150, 100, 12)
    review = json.loads(REVIEW_PATH.read_text(encoding="utf-8"))
    assert review["thresholds"] == {"student_hard_loss_cp": 150, "opening_reply_max_cp": 100,
                                    "opening_phase_last_move": 12}


@pytest.mark.skipif(not os.environ.get("STOCKFISH_PATH"), reason="STOCKFISH_PATH not set")
def test_engine_regrades_every_served_line():
    engine = open_engine(shlex.split(os.environ["STOCKFISH_PATH"]))
    try:
        limit = chess.engine.Limit(depth=int(os.environ.get("LESSON_LINE_DEPTH", "16")))
        failures = [
            f for line in _served_lines()
            for f in grade_line(line, engine, limit)["failures"]
        ]
    finally:
        engine.quit()
    assert failures == []


def test_quarantined_traps_leave_trap_school_and_the_coach_file():
    """trap_school.json is a 13 Nov copy of traps.json; a quarantine must reach it."""
    from services import trap_school
    from services import player_coach_file as pcf

    quarantined = set()
    for family, traps in json.loads(TRAPS_PATH.read_text(encoding="utf-8")).items():
        if str(family).startswith("_") or not isinstance(traps, list):
            continue
        quarantined |= {t.get("name") for t in traps
                        if isinstance(t, dict) and t.get("publication_status") == "quarantined"}

    school_names = {card["name"] for card in trap_school.school()["all"]}
    assert school_names and not (school_names & quarantined)

    roles = pcf.trap_roles()
    q_role = next(t for t in roles.values() if t.get("name") in quarantined)
    ok_role = next(t for t in roles.values() if t.get("name") in school_names)
    fires = [{"game_id": "g1", "user_color": q_role["setter"],
              "fire": {"trap_name": q_role["name"], "full_sprung": True}},
             {"game_id": "g2", "user_color": ok_role["setter"],
              "fire": {"trap_name": ok_role["name"], "full_sprung": True}}]
    shown = {row["name"] for rows in pcf.trap_record(fires, {}).values() for row in rows}
    assert shown == {ok_role["name"]}


def test_quarantined_opening_variations_are_out_of_both_opening_files():
    """A variation that teaches a losing move leaves every reader of "variations".

    opening_curriculum.json feeds the lessons; coaching/opening_theory_tree.json
    feeds the opening lookup that calls a move "book".  Both copies must drop it.
    """
    tree_path = OPENINGS_PATH.parent / "coaching" / "opening_theory_tree.json"
    curriculum = json.loads(OPENINGS_PATH.read_text(encoding="utf-8"))
    tree = json.loads(tree_path.read_text(encoding="utf-8"))
    off = {(key, var_key): var for key, op in curriculum.items() if isinstance(op, dict)
           for var_key, var in (op.get("quarantined_variations") or {}).items()}
    assert off, "16 Dec 2026: czech_benoni is quarantined (9.f4 is 108 cp off, over the 100 cp bar)"
    for (key, var_key), var in off.items():
        assert var.get("publication_status") == "quarantined" and var.get("quarantine_reason")
        assert var_key not in (curriculum[key].get("variations") or {})
        assert var_key not in ((tree.get(key) or {}).get("variations") or {}), (key, var_key)
    served = {line.key for line in all_lines() if line.source == "openings"}
    assert not any(f"{key}/variation/{var_key}" in served for key, var_key in off)


def test_the_cautionary_flag_alone_is_not_enough():
    """Each of the four cautionary conditions must be able to reject on its own.

    No engine: _cautionary_holds is a pure function over scores already taken.
    The flag is an authored human decision, so the engine facts around it are
    the only thing stopping a flag from waving any losing line through.
    """
    from services.lesson_line_validation import (
        DEFENDER_CLEAR_CP, MATE_SCORE, LessonLine, _cautionary_holds)

    def line(flag=True):
        return LessonLine(source="traps", key="probe", start_fen=chess.STARTING_FEN,
                          moves=["e4"], student_color="white", graded_from=0,
                          cautionary=flag, cautionary_decision="a person, some day")

    gambit_at = 6
    losses = [{"index": gambit_at}]
    # A healthy line: defender below zero BEFORE the gambit (every game starts
    # with White a little better), never below zero after it, clear at the end.
    good = [(0, -30), (3, -20), (gambit_at, 170), (8, 120), (10, 95)]
    end_clear = {"cp": -(DEFENDER_CLEAR_CP + 35), "text": "clear"}

    assert _cautionary_holds(line(), end_clear, good, losses)
    # 1. no flag
    assert not _cautionary_holds(line(flag=False), end_clear, good, losses)
    # 2. the line does not end with the defender clearly better
    assert not _cautionary_holds(line(), {"cp": -(DEFENDER_CLEAR_CP - 1), "text": "thin"},
                                 good, losses)
    # 3. the refutation is handed back mid-line, after the gambit
    given_back = [(0, -30), (gambit_at, 170), (8, -5), (10, 120)]
    assert not _cautionary_holds(line(), end_clear, given_back, losses)
    # 4. a forced mate appears in the line
    with_mate = [(0, -30), (gambit_at, 170), (8, MATE_SCORE - 6), (10, 120)]
    assert not _cautionary_holds(line(), end_clear, with_mate, losses)
    # and a mate at the end is rejected too
    assert not _cautionary_holds(line(), {"cp": -(MATE_SCORE - 6), "text": "mate"},
                                 good, losses)
    # no failing student move at all: nothing to excuse
    assert not _cautionary_holds(line(), end_clear, good, [])


def test_only_halloween_is_flagged_cautionary():
    """The coordinator flagged exactly one lesson on 16 Dec 2026."""
    flagged = {f"{family}/{trap.get('name')}"
               for family, traps in json.loads(TRAPS_PATH.read_text(encoding="utf-8")).items()
               if isinstance(traps, list)
               for trap in traps if isinstance(trap, dict) and trap.get("cautionary")}
    assert flagged == {"four-knights/Halloween Gambit"}, flagged
    for family, traps in json.loads(TRAPS_PATH.read_text(encoding="utf-8")).items():
        if not isinstance(traps, list):
            continue
        for trap in traps:
            if isinstance(trap, dict) and trap.get("cautionary"):
                assert trap.get("cautionary_decided_by"), trap.get("name")


def test_the_siberian_trap_line_really_mates():
    """Board-only guard on the 16 Dec 2026 re-authoring (no engine needed).

    The old entry promised "Black wins White's queen" but played a queen trade
    and ended level.  The line now served is the real Siberian Trap from the
    Smith-Morra, and it ends in checkmate.  The mate depends on White's own rook
    standing on f1, so that is checked too.
    """
    line = next(l for l in all_lines()
                if l.key == "sicilian-defense/siberian_trap:execution")
    board = chess.Board(line.start_fen)
    for san in line.moves:
        board.push_san(san)
    assert board.is_checkmate(), board.fen()
    assert board.turn == chess.WHITE, "Black is the side giving mate"

    before = chess.Board(line.start_fen)
    for san in line.moves[:-1]:
        before.push_san(san)
    rook = before.piece_at(chess.F1)
    assert rook is not None and rook.piece_type == chess.ROOK and rook.color == chess.WHITE
    escaped = before.copy()
    escaped.remove_piece_at(chess.F1)
    escaped.push_san("Qh2+")
    assert not escaped.is_checkmate(), "with f1 empty the king must have a square"


def test_public_opening_pages_hide_withheld_traps():
    """/learn/openings shows the curriculum's traps; a quarantined twin must not show."""
    import asyncio
    from routes import public_seo
    from services.curriculum_content_validator import trap_content_id

    withheld = public_seo._withheld_trap_ids()
    assert withheld, "the content validator still withholds something; otherwise this test proves nothing"
    curriculum = json.loads(OPENINGS_PATH.read_text(encoding="utf-8"))

    # The filter itself, proved against a real withheld id rather than against
    # whichever traps happen to be quarantined today.  On 16 Dec 2026 the
    # Siberian and Englund twins both came back, so the live list can be empty.
    probe_name = "Rubinstein Trap"
    assert trap_content_id("queens-gambit", probe_name) in withheld, sorted(withheld)
    entry = {"traps": [{"name": probe_name}, {"name": "A trap with no traps.json twin"}]}
    kept_names = {t["name"] for t in public_seo._public_traps("queens_gambit", entry)}
    assert kept_names == {"A trap with no traps.json twin"}

    # And the live pages: any curriculum twin that is withheld must not show,
    # and the listed count must match what the page actually serves.
    twins = [(key, trap["name"]) for key, op in curriculum.items() if isinstance(op, dict)
             for trap in op.get("traps") or []
             if trap_content_id(key.replace("_", "-"), trap.get("name", "")) in withheld]
    listed = {o["key"]: o for o in asyncio.run(public_seo.list_openings_public())["openings"]}
    for key, name in twins:
        page = asyncio.run(public_seo.get_opening_public(key.replace("_", "-")))
        assert name not in {t.get("name") for t in page["traps"]}
        assert listed[key]["trap_count"] == len(page["traps"])
    kept = asyncio.run(public_seo.get_opening_public("london-system"))["traps"]
    assert kept, "traps without a withheld twin stay on the page"
