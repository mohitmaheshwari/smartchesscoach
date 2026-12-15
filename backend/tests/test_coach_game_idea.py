"""The one idea a finished coach game teaches (services/coach_game_idea.py,
chessguru_tasks/CURRICULUM/coach_game_ending_scope.md). Every position is a
real board, played with python-chess."""
import asyncio
from datetime import datetime, timedelta, timezone

import chess

from services import coach_game_idea as cgi
from services import curriculum_map as cm
from services.curriculum_map import IdeaStanding, StudentState
from test_curriculum_wiring import _Coll, _DB

NOW = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)


def game(sans, scores=None, color="white"):
    """A coach_sessions document: the student is White (moves 0, 2, ...).
    `scores`: {player ply index: (eval_before, eval_after, best_move)}."""
    board, history = chess.Board(), []
    for i, san in enumerate(sans):
        move = board.parse_san(san)
        entry = {"move": san, "uci": move.uci(), "by": "player" if i % 2 == 0 else "coach",
                 "fen_before": board.fen()}
        board.push(move)
        entry["fen_after"] = board.fen()
        if scores and i in scores:
            entry["eval_before"], entry["eval_after"], entry["best_move"] = scores[i]
        history.append(entry)
    return {"move_history": history, "coaching_decisions": [], "user_color": color,
            "user_rating": 1200, "result": "loss"}


ALONE = IdeaStanding(state=StudentState.CAN_DO_ALONE)
NEXT = {"id": "theme:fork", "title": "Fork", "text": "A good next idea at your level. One piece attacks two things.",
        "url": "/training/theme/theme-fork?count=6&from=today"}


# --------------------------------------------------------------------------
# The table, position by position
# --------------------------------------------------------------------------
def test_a_piece_with_no_protector_is_the_loose_pieces_habit():
    # His knight on e4, attacked by the f5 pawn, nothing guarding it.
    entry = {"fen_after": "4k3/8/8/5p2/4N3/8/8/4K3 b - - 0 1"}
    assert cgi._taken_piece_idea(entry, "Now I can take your knight on e4.") == "steps:loose_pieces"


def test_a_protected_piece_still_lost_is_the_check_before_every_move():
    # The same knight, guarded by the d3 pawn: not loose, still lost to a pawn.
    entry = {"fen_after": "4k3/8/8/5p2/4N3/3P4/8/4K3 b - - 0 1"}
    assert cgi._taken_piece_idea(entry, "Now I can take your knight on e4.") == "steps:before_you_move"


def test_an_old_game_is_read_from_the_board_alone():
    """Played before decisions kept their proof: 3.Ng5 drops the knight to
    Qxg5, and nothing guards g5."""
    doc = game(["e4", "e5", "Nf3", "Nc6", "Ng5"], {4: (0.3, -2.8, "Bc4")})
    [m] = cgi.proven_moments(doc)
    assert (m["kind"], m["idea"], m["san"], m["move_number"]) == ("can_take", "steps:loose_pieces", "Ng5", 3)
    choice = cgi.choose(doc, {}, {"steps:loose_pieces"})
    out = cgi.ending(choice, {})
    assert out["case"] == "new" and out["headline"] == "Today's idea: Find unprotected pieces."
    assert out["principle"] == "A piece with no protector is loose. Keep yours protected and hunt theirs."
    assert out["proof"] == "On move 3 you played Ng5. After it, I could take your knight on g5."
    assert out["action"] == {"label": "Learn it now", "href": "/learn-the-moves?class=loose_pieces"}
    assert out["lead"] is None


def test_a_proven_decision_names_its_idea_and_its_own_words():
    # 2...Ng4 leaves the knight with no protector; 3.d3 lets it go (Qxg4 was free).
    doc = game(["e4", "Nf6", "Nc3", "Ng4", "d3"])
    assert not chess.Board(doc["move_history"][4]["fen_before"]).attackers(chess.BLACK, chess.G4)
    doc["coaching_decisions"] = [{
        "source": "pwc_unified_v1", "layer": "advisory", "caption_verified": True, "cp_loss": 300,
        "rule_name": "reason_better_takes", "move_key": f"4:{doc['move_history'][4]['uci']}",
        "text": "Look back one move: you could take my knight on g4 for free."}]
    [m] = cgi.proven_moments(doc)
    assert m["idea"] == "steps:captures" and m["said"]
    assert cgi.proof_line(m) == "On move 3, instead of d3, you could take my knight on g4 for free."


def test_kinds_outside_the_table_teach_nothing():
    doc = game(["e4", "e5"])
    doc["coaching_decisions"] = [{
        "source": "pwc_unified_v1", "layer": "advisory", "caption_verified": True,
        "rule_name": "reason_better_move", "move_key": f"0:{doc['move_history'][0]['uci']}",
        "text": "d4 was better here."}]
    assert cgi.proven_moments(doc) == []
    # A caption with no board proof never teaches either.
    doc["coaching_decisions"][0].update(rule_name="distilled_x", text="Something.")
    assert cgi.proven_moments(doc) == []


def test_a_stop_he_played_through_counts():
    doc = game(["e4", "e5", "Nf3", "Nc6", "Ng5"])
    doc["coaching_decisions"] = [{
        "source": "pwc_unified_v1", "layer": "critical_interrupt", "outcome": "overridden",
        "move_key": f"4:{doc['move_history'][4]['uci']}",
        "text": "Wait: your knight on g5 can be taken."}]
    [m] = cgi.proven_moments(doc)
    assert m["kind"] == "guard_take" and m["idea"] == "steps:loose_pieces"
    assert cgi.proof_line(m).endswith("I had asked you to look again.")


# --------------------------------------------------------------------------
# New, slip, good move, next
# --------------------------------------------------------------------------
def test_an_idea_he_does_alone_is_a_slip_not_taught_as_new():
    doc = game(["e4", "e5", "Nf3", "Nc6", "Ng5"], {4: (0.3, -2.8, "Bc4")})
    standings = {"steps:loose_pieces": ALONE}
    choice = cgi.choose(doc, standings, {"steps:loose_pieces"})
    assert choice["case"] == "next"
    out = cgi.ending(choice, standings, NEXT)
    assert out["lead"] == "Ng5 on move 3 was a slip. You already know this one: find unprotected pieces."
    assert out["headline"] == "Your next new idea: Fork." and out["action"]["href"] == NEXT["url"]


def test_an_idea_he_is_not_ready_for_is_not_taught():
    doc = game(["e4", "e5", "Nf3", "Nc6", "Ng5"], {4: (0.3, -2.8, "Bc4")})
    choice = cgi.choose(doc, {}, set())
    assert choice["case"] == "next" and choice["seen"]
    # Something did come up: the ending must not say nothing did.
    assert cgi.ending(choice, {}, NEXT)["lead"] is None


def test_an_idea_not_yet_ready_is_taught_from_its_first_step():
    """Found playing a real local game (14 Dec): a brand-new student left a
    bishop loose, but "pieces with no protector" comes after captures and
    threats, so the ending said "Nothing new came up". It now teaches the
    first step he is ready for, with the same proof."""
    doc = game(["e4", "e5", "Nf3", "Nc6", "Ng5"], {4: (0.3, -2.8, "Bc4")})
    m = cm.curriculum_map()
    ready = {i.id for i in cm.ready_ideas(m, {}, 1000, focus={"steps:loose_pieces"})}
    assert "steps:loose_pieces" not in ready and "steps:captures" in ready
    out = cgi.ending(cgi.choose(doc, {}, ready, m), {})
    assert out["case"] == "new" and out["idea"] == "steps:captures"
    assert out["headline"] == "Today's idea: Spot every capture."
    assert out["proof"] == "On move 3 you played Ng5. After it, I could take your knight on g5."
    # Once captures is his, the next step on the road is threats.
    with_captures = {"steps:captures": ALONE}
    ready = {i.id for i in cm.ready_ideas(m, with_captures, 1000, focus={"steps:loose_pieces"})}
    assert cgi.step_toward("steps:loose_pieces", m, with_captures, ready) == "steps:threats"


def test_a_free_piece_he_took_is_the_capture_habit():
    doc = game(["e4", "Nf6", "Nc3", "Ng4", "Qxg4"])
    out = cgi.ending(cgi.choose(doc, {}, set()), {})
    assert out["case"] == "good" and out["idea"] == "steps:captures"
    assert out["proof"] == "On move 3, Qxg4 took my knight on g4. It had no protector. That is the habit."
    assert out["principle"] == "Before every move, look at everything you can take."


def test_a_take_back_is_not_a_free_piece():
    # 2...Nxe4?? 3.Nxe4: the knight on e4 had no protector, but it had just
    # taken; that is a trade, not a piece left loose.
    doc = game(["e4", "Nf6", "Nc3", "Nxe4", "Nxe4"])
    assert cgi.good_move(doc) is None


def test_no_piece_left_loose_all_game_is_the_loose_pieces_habit():
    sans = []
    for _ in range(6):
        sans += ["Nf3", "Nf6", "Ng1", "Ng8"]
    doc = game(sans)
    good = cgi.good_move(doc)
    assert good["kind"] == "kept_safe" and good["idea"] == "steps:loose_pieces"
    # Too short a game proves nothing.
    assert cgi.good_move(game(sans[:8])) is None


def test_nothing_proven_ends_on_the_next_new_idea_said_honestly():
    doc = game(["e4", "e5"])
    out = cgi.ending(cgi.choose(doc, {}, set()), {}, NEXT)
    assert out["case"] == "next" and out["lead"] == "Nothing new came up in this game."
    assert cgi.ending(cgi.choose(doc, {}, set()), {}, None) is None


def test_a_passed_habit_practises_on_real_games():
    assert cgi.practice_link("steps:captures", passed=True)["href"] == "/learn-the-moves?class=captures&practice=1"
    assert cgi.practice_link("theme:pin", passed=False)["href"] == "/training/theme/theme-pin?count=3"


# --------------------------------------------------------------------------
# The day card agrees the next day
# --------------------------------------------------------------------------
def test_the_games_idea_leads_the_next_new_with_its_own_reason():
    m = cm.curriculum_map()
    default = cm.next_new(m, {}, 1300, now=NOW, family_order=("tactic",))
    other = next(i.id for i in cm.ready_ideas(m, {}, 1300, "tactic") if i.id != default["id"])
    pick = cm.next_new(m, {}, 1300, now=NOW, family_order=("tactic",), from_game=[other])
    assert pick["id"] == other and pick["reason_code"] == "this_game"
    assert pick["reason_text"] == "It came up in our last game."


def test_only_a_recent_finished_game_is_read():
    from services import daily_plan as dp

    doc = game(["e4", "e5", "Nf3", "Nc6", "Ng5"], {4: (0.3, -2.8, "Bc4")})

    def db(ended, status="completed"):
        return _DB(coach_sessions=_Coll([{**doc, "user_id": "u1", "pwc2": True, "status": status,
                                          "ended_at": ended.isoformat()}]))

    ready = ["steps:loose_pieces"]
    got = asyncio.run(dp.last_coach_game_idea(db(NOW - timedelta(days=1)), "u1", {}, ready, NOW))
    assert got == "steps:loose_pieces"
    # A resigned game is finished too (the local game on 14 Dec was stored "resigned").
    resigned = db(NOW - timedelta(days=1), "resigned")
    assert asyncio.run(dp.last_coach_game_idea(resigned, "u1", {}, ready, NOW)) == "steps:loose_pieces"
    abandoned = db(NOW - timedelta(days=1), "abandoned")
    assert asyncio.run(dp.last_coach_game_idea(abandoned, "u1", {}, ready, NOW)) is None
    assert asyncio.run(dp.last_coach_game_idea(db(NOW - timedelta(days=3)), "u1", {}, ready, NOW)) is None


def test_above_the_habits_ceiling_a_coach_game_teaches_no_first_steps_class():
    """chessguru.ai/learn-the-moves?class=captures (15 Dec): a free piece
    taken, or one he could have taken, made the capture habit the idea for a
    player above its ceiling. Above it the game ends on the next idea."""
    m = cm.curriculum_map()
    took = game(["e4", "Nf6", "Nc3", "Ng4", "Qxg4"])
    assert cgi.choose(took, {}, set(), m, 1300)["case"] == "next"
    assert cgi.choose(took, {}, set(), m, 1100)["case"] == "good"
    out = cgi.ending(cgi.choose(took, {}, set(), m, 1300), {}, NEXT)
    assert out["action"]["href"] == NEXT["url"]
    loose = game(["e4", "e5", "Nf3", "Nc6", "Ng5"], {4: (0.3, -2.8, "Bc4")})
    ready = {i.id for i in cm.ready_ideas(m, {}, 1300, focus={"steps:loose_pieces"})}
    assert not any(i.startswith("steps:") for i in ready)
    assert cgi.choose(loose, {}, ready, m, 1300)["case"] == "next"
    assert cgi.game_idea_for_tomorrow(loose, {}, ready) is None


def test_the_end_screen_carries_the_idea_and_its_button():
    from services.unified_pwc_coaching_2 import build_unified_postgame_summary

    doc = game(["e4", "Nf6", "Nc3", "Ng4", "Qxg4"])
    idea = cgi.ending(cgi.choose(doc, {}, set()), {})
    out = build_unified_postgame_summary(session_doc=doc, idea=idea)
    assert out["idea"]["headline"] == "Today's idea: Spot every capture."
    assert out["next_action"] == {"label": "Learn it now", "href": "/learn-the-moves?class=captures"}
    play = build_unified_postgame_summary(session_doc={**doc, "game_mode": "play"}, idea=idea)
    assert play["idea"] == out["idea"] and play["next_action"]["href"] == "/learn-the-moves?class=captures"
    assert build_unified_postgame_summary(session_doc=doc)["idea"] is None


def test_a_move_that_lets_mate_is_the_check_before_every_move():
    # 1.f3 e5 2.g4?? and Qh4 is checkmate.
    doc = game(["f3", "e5", "g4"], {2: (-0.5, -99.0, "Nc3")})
    after = chess.Board(doc["move_history"][2]["fen_after"])
    after.push_san("Qh4")
    assert after.is_checkmate()
    [m] = cgi.proven_moments(doc)
    assert (m["kind"], m["idea"]) == ("lets_mate", "steps:before_you_move")
    assert cgi.proof_line(m) == "On move 2 you played g4. After it, I could force checkmate."
    assert cgi.idea_words(m["idea"])["principle"] == "Before every move: checks, captures, threats."


def test_a_mate_in_one_he_missed_is_checkmate_in_one():
    # 3...Nf6?? and Qxf7 is checkmate; he played d3.
    doc = game(["e4", "e5", "Qh5", "Nc6", "Bc4", "Nf6", "d3"], {6: (99.0, 0.5, "Qxf7#")})
    board = chess.Board(doc["move_history"][6]["fen_before"])
    board.push_san("Qxf7#")
    assert board.is_checkmate()
    [m] = cgi.proven_moments(doc)
    assert (m["kind"], m["idea"]) == ("missed_mate", "theme:mate_in_one")
    assert cgi.proof_line(m) == "On move 4, Qxf7# was checkmate."
