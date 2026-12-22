"""Coach Chat is the same coach, and may not say what nobody has checked.

Three things are protected here:

  1. it answers from the student's own objective, so two students asking the
     same question are not told the same thing;
  2. no chess claim the board or the engine has not settled gets through;
  3. no fact about the student that is in no store gets through, and when a
     claim is refused he still gets something true and useful.

No network, no engine, no database.

Run: python -m pytest backend/tests/test_coach_chat.py
"""
import asyncio
import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import coach_chat as cc  # noqa: E402
from services.coaching_conversation import (  # noqa: E402
    StudentContext,
    describe_game_read,
)
from services.coaching_moment_facts import (  # noqa: E402
    MomentFacts,
    MoveOption,
    legal_replies_after,
)

SAFETY = "Before you let go of a piece, look at the square it lands on."
MATE = "When their king has few squares, look at every check before anything else."

SAFE_STUDENT = StudentContext(
    rating=1160,
    current_objective={"topic_key": "piece_safety", "what_to_do": SAFETY},
    game_read={"habit": {"label": "Leaving a piece where it can be taken",
                         "rule": SAFETY, "times": 37, "in_games": 19, "of_games": 30,
                         "practice_key": "piece_safety"},
               "plays": [{"line": "e4 Nf3", "side": "white"}],
               "last_game": {"result": 0.0, "his_move": "Kh8", "better": "Kh7"},
               "games_read": 60})
MATE_STUDENT = StudentContext(
    rating=840,
    current_objective={"topic_key": "missed_tactic", "what_to_do": MATE},
    game_read={"habit": {"label": "Missing checkmates", "rule": MATE, "times": 6,
                         "in_games": 2, "of_games": 30,
                         "practice_key": "missed_tactic"}, "games_read": 41})
STRANGER = StudentContext(rating=900)


def session(*sans, color="white", status="active", costs=None):
    board, rows = chess.Board(), []
    for i, san in enumerate(sans):
        before = board.fen()
        board.push_san(san)
        rows.append({"move": san, "fen_before": before,
                     "by": "player" if (i % 2 == 0) == (color == "white") else "coach",
                     "cp_loss": (costs or {}).get(san, 0)})
    return {"current_fen": board.fen(), "user_color": color, "status": status,
            "move_history": rows}


# White to move; the bishop on b5 has just been hit by a6.
BISHOP_HIT = session("e4", "e5", "Nf3", "Nc6", "Bb5", "a6")
# White to move; nothing of anybody's can simply be taken.
QUIET = session("e4", "e5")


def says(*answers):
    state = {"prompts": [], "systems": []}
    pending = list(answers)

    async def llm(system, user, *, model, max_tokens):
        state["prompts"].append(user)
        state["systems"].append(system)
        answer = pending.pop(0) if len(pending) > 1 else pending[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    llm.state = state
    return llm


def ask(question, *, student=SAFE_STUDENT, session=None, llm=None, history=()):
    return asyncio.run(cc.answer_student(
        None, user_id="u", question=question, student=student, session=session,
        llm=llm or says("All right."), history=history))


def checks(text, *, student=SAFE_STUDENT, session=None, question="?", facts=None,
           reveal=True):
    pos = cc.position_from_session(session)
    return [v["check"] for v in cc.violations_in(
        text, question=question, briefing=cc.student_briefing(student), facts=facts,
        read=cc.read_board(pos) if pos else None, pos=pos, reveal=reveal)]


def voice(text, *, student=SAFE_STUDENT, question="?", **kw):
    return [v["check"] for v in cc.voice_violations(
        text, student=cc.for_this_question(student, question), question=question, **kw)]


# ------------------------------------------------------------ the same coach

def test_two_students_are_coached_on_their_own_objective():
    one, two = says("Fine."), says("Fine.")
    ask("What should I work on?", student=SAFE_STUDENT, llm=one)
    ask("What should I work on?", student=MATE_STUDENT, llm=two)
    mine, theirs = one.state["prompts"][0], two.state["prompts"][0]
    assert "ON: Keeping your pieces safe" in mine and "what you can win" not in mine
    assert "ON: Spotting what you can win" in theirs and "pieces safe" not in theirs


# The live answer of 2026-12-09: a king-safety objective "connected" to pieces
# left hanging, with our own note read out in quotation marks.
KING = "Today, before you get on with your own plan, check whether they have a check or a capture coming at your king."
KING_STUDENT = StudentContext(**{
    **SAFE_STUDENT.__dict__,
    "current_objective": {"topic_key": "king_safety", "what_to_do": KING}})


def test_evidence_is_from_his_objective_or_there_is_none():
    given = cc.student_briefing(cc.for_this_question(KING_STUDENT, "What should I work on?"))
    assert "Answering threats to your king" in given
    assert "Leaving a piece" not in given and "37" not in given
    # nor is the coach handed our sentence to read out
    assert KING not in given
    same = cc.student_briefing(cc.for_this_question(SAFE_STUDENT, "What should I work on?"))
    assert "Leaving a piece" in same and "37" in same
    # his file is untouched, and asking for the other thing gets the other thing
    assert KING_STUDENT.game_read["habit"]["rule"] == SAFETY
    asked = cc.for_this_question(KING_STUDENT, "What mistake do I make most often?")
    assert asked.current_objective is None and asked.game_read["habit"]["times"] == 37


@pytest.mark.parametrize("text, check", [
    ("Keep working on this: \u201c" + KING + "\u201d It connects to a pattern in your "
     "games: you sometimes leave a piece where it can be taken.", "reads_out_the_note"),
    ("Threats to your king. You also leave pieces where they can be taken.",
     "second_objective"),
    (KING, "reads_out_the_note"),
    ("Keep your rule in mind.", "reads_out_the_note"),
    ("Watch your king, and look for forks too.", "second_objective"),
])
def test_one_objective_in_his_coachs_own_words(text, check):
    assert check in voice(text, student=KING_STUDENT), text


@pytest.mark.parametrize("text", [
    "Threats to your king. Each time they move, see if a check is coming before you "
    "carry on with your own idea.",
    "Take a breath when they come at your king, and deal with that first.",
])
def test_a_coach_talking_is_left_alone(text):
    assert voice(text, student=KING_STUDENT) == []
    assert checks(text, student=KING_STUDENT) == []


def test_words_written_for_him_are_what_the_coach_goes_by():
    mine = StudentContext(current_objective={
        "topic_key": "king_safety", "what_to_do": "Castle before move ten.",
        "chosen_from": "focus_instruction"})
    assert "Castle before move ten" in cc.student_briefing(mine)


@pytest.mark.parametrize("text", [
    "In the last one, Kh8 decided it, and Kh7 was better.",
    "In one of your recent games, Kh8 left you in trouble.",
])
def test_his_own_game_may_be_told(text):
    assert checks(text) == []


def test_his_last_game_is_told_when_he_asks_and_never_as_evidence():
    asked = cc.student_briefing(cc.for_this_question(SAFE_STUDENT, "How was my last game?"))
    assert "Kh8" in asked and "WORKING ON" not in asked
    other = cc.student_briefing(cc.for_this_question(SAFE_STUDENT, "Why do I keep losing?"))
    assert "Kh8" not in other and "WORKING ON" in other


def test_the_moves_of_his_last_game_may_be_named_once_he_asks():
    q = "How was my last game?"
    briefing = cc.student_briefing(cc.for_this_question(SAFE_STUDENT, q))

    def held(text):
        return cc.violations_in(text, question=q, briefing=briefing, facts=None,
                                read=None, pos=None, reveal=True)

    assert held("You lost it, and Kh8 decided it. Kh7 was the better move there.") == []
    assert held("You lost it. Qh5 was the better move there.")
    assert held("Kh7 was better because it attacks the rook.")


def test_a_slip_does_not_decide_a_game_he_won():
    won = {"last_game": {"result": 1.0, "his_move": "Rxh2", "better": "Rdxd2"}}
    lost = {"last_game": {"result": 0.0, "his_move": "Rxh2", "better": "Rdxd2"}}
    assert "decided" not in " ".join(describe_game_read(won))
    assert "decided" in " ".join(describe_game_read(lost))


@pytest.mark.parametrize("says_so", [
    "In the games we've looked at, pieces sometimes land where your opponent can "
    "simply take them.",
    "I don\u2019t know the full reason yet, but one thing I\u2019ve noticed is that "
    "sometimes a piece lands where your opponent can take it.",
])
def test_what_he_does_is_said_only_with_something_to_show_for_it(says_so):
    other = StudentContext(**{**MATE_STUDENT.__dict__,
                              "current_objective": SAFE_STUDENT.current_objective})
    assert "no_evidence_for_it" in voice(says_so, student=other)
    assert voice(says_so, student=SAFE_STUDENT) == []


def test_his_rating_comes_up_only_when_he_brings_it_up():
    assert "1160" not in cc.student_briefing(cc.for_this_question(SAFE_STUDENT, "hi"))
    assert "1160" in cc.student_briefing(
        cc.for_this_question(SAFE_STUDENT, "what rating am I?"))


def test_read_but_nothing_picked_out_is_said_as_it_is():
    read = StudentContext(game_read={"games_read": 10, "plays": [
        {"line": "e4 Nf3", "side": "white"}]})
    ready = cc.for_this_question(read, "What should I work on?")
    assert "NOT SETTLED ON ONE THING" in cc.student_briefing(ready)
    out = ask("What should I work on?", student=read, llm=says(TimeoutError()))
    # nothing counted, and it points on: the page adds the step (after_home_answer)
    assert "nothing stands out yet as the one thing" in out["text"]
    # Was "Here's how we find it." -- a promise of a next step the page
    # never shows: the chat renders no link (21 Dec).
    assert "Ask me about any move" in out["text"] and "10" not in out["text"]
    assert checks(out["text"], student=read) == []


def test_a_mistake_is_not_called_a_lost_game():
    assert "mistake_called_a_lost_game" in voice(
        "Leaving a piece where it can be taken has cost you games.")
    assert voice("That\u2019s where you\u2019ve lost games recently.")
    assert voice("Ng3 was one time that cost you a piece.")
    assert voice("Leaving a piece where it can be taken has cost you in some games.") == []


def test_a_king_objective_does_not_invent_a_threat_to_the_king():
    told = "Look at your captures, then decide how to answer the threat to your king."
    assert "king_is_not_attacked" in checks(told, session=BISHOP_HIT)
    asked = "Then see whether anything is aimed at your king."
    assert checks(asked, session=BISHOP_HIT) == []


def test_he_may_ask_about_something_else():
    assert voice("I don't know yet how good you are at forks.", student=KING_STUDENT,
                 question="am I good at forks?") == []
    # and on a board the board decides what comes up
    assert voice("Your bishop on b5 can be taken, so start there.",
                 student=KING_STUDENT, in_a_game=True) == []


@pytest.mark.parametrize("topic", ["piece_safety", "king_safety", "missed_tactic",
                                   "time_management"])
def test_the_coach_with_no_model_sounds_like_one_too(topic):
    student = StudentContext(current_objective={"topic_key": topic, "what_to_do": KING})
    text = cc.plain_answer(student=student, subject=cc.Subject("none", "", ""),
                           facts=None, read=None, question="what should I work on?")
    assert text.startswith("Right now we're working on") and KING not in text
    assert voice(text, student=student) == [] and checks(text, student=student) == []


def test_with_no_model_at_all_two_students_still_get_different_true_answers():
    down = says(TimeoutError())
    one = ask("What should I work on?", student=SAFE_STUDENT, llm=down)
    two = ask("What should I work on?", student=MATE_STUDENT, llm=says(TimeoutError()))
    assert one["source"] == two["source"] == "checked_facts"
    assert "pieces safe" in one["text"] and "what you can win" in two["text"]


def test_the_context_is_the_one_the_game_review_coach_reads(monkeypatch):
    from services import coaching_conversation_runtime as runtime
    asked = []

    async def build(db, user_id):
        asked.append(user_id)
        return SAFE_STUDENT

    monkeypatch.setattr(runtime, "build_student_context", build)
    cc._context_cache.clear()
    llm = says("Fine.")
    for _ in range(2):
        asyncio.run(cc.answer_student(None, user_id="s1", question="hello", llm=llm))
    assert asked == ["s1"]                     # once; the second is remembered
    assert "Keeping your pieces safe" in llm.state["prompts"][0]
    cc._context_cache.clear()


def test_he_is_followed_up_not_restarted():
    llm = says("Fine.")
    ask("and after that?", llm=llm, history=[
        {"role": "user", "content": "what is a rook lift"},
        {"role": "coach", "content": "Bringing it up a rank."}, "junk", {"role": "user"}])
    assert "He: what is a rook lift" in llm.state["prompts"][0]
    assert "You: Bringing it up a rank." in llm.state["prompts"][0]


# --------------------------------------------------------- what is he asking about

@pytest.mark.parametrize("question, kind, san", [
    ("is Ba4 good?", "considering", "Ba4"),
    ("what about ba4", "considering", "Ba4"),
    ("should I play O-O", "considering", "O-O"),
    ("should I play d3?", "considering", "d3"),
    ("why was Nf3 bad?", "played", "Nf3"),
    ("how was my last move?", "played", "Bb5"),
    ("is my bishop on b5 ok?", "board", ""),
    ("what should I look for here?", "board", ""),
])
def test_the_question_settles_what_gets_checked(question, kind, san):
    found = cc.subject_of(question, cc.position_from_session(BISHOP_HIT))
    if question == "what about ba4":
        # "ba4" could be a pawn capture written loosely; a bishop is not guessed.
        assert found.kind == "board"
        return
    assert (found.kind, found.san) == (kind, san)


def test_where_did_it_go_wrong_is_the_move_that_cost_most():
    lost = session("e4", "e5", "Qh5", "Nc6", "Qxf7+", "Kxf7", "d3", "d6",
                   status="completed", costs={"Qxf7+": 850, "d3": 120})
    found = cc.subject_of("where did this game go wrong?",
                          cc.position_from_session(lost))
    assert (found.kind, found.san) == ("played", "Qxf7+")


def test_no_session_is_no_board():
    assert cc.position_from_session(None) is None
    assert cc.position_from_session({}) is None
    assert cc.position_from_session({"current_fen": "not a fen"}) is None


def test_the_stored_evals_are_read_in_his_own_colour():
    board = chess.Board()
    board.push_san("e4")
    doc = {"current_fen": board.fen(), "user_color": "black", "move_history": [
        {"move": "e5", "by": "player", "fen_before": board.fen(),
         "eval_before": 0.3, "eval_after": 1.9}]}
    assert cc.position_from_session(doc).moves[0].cost_cp == 160


# ------------------------------------------------------------ chess it may not say

@pytest.mark.parametrize("text", [
    "Play Ba4 and you keep the bishop.",           # nobody evaluated it
    "Try d4 here.",
    "You're winning here.",
    "There's a fork on c7.",
    "Your king is weak.",
    "Your opponent is threatening mate.",
    "Your knight on c3 is doing well.",            # there is no knight on c3
    "Nothing of yours can be taken.",              # the bishop can
    "Your knight on f3 can be taken.",             # it cannot
    "Your rook is hanging.",
])
def test_an_unchecked_chess_claim_is_refused(text):
    assert checks(text, session=BISHOP_HIT), text


@pytest.mark.parametrize("text", [
    "Your bishop on b5 can be taken.",
    "Your bishop is attacked, so start there.",
    "Their last move a6 attacks your bishop on b5.",
    "Before you move, look at every check and every capture you have.",
    "What can your opponent take next?",
    "I don't know yet whether you're winning.",
    "I want you to find it: what did their last move attack?",
    "You're level on material.",
])
def test_a_checked_or_harmless_sentence_is_left_alone(text):
    assert checks(text, session=BISHOP_HIT) == [], text


def test_the_piece_count_has_to_be_right():
    assert "material_count_is_wrong" in checks("You're ahead on material.", session=QUIET)
    assert "material_count_is_wrong" in checks("You're a pawn down.", session=QUIET)


def test_without_a_board_there_is_no_board_to_talk_about():
    assert checks("Put your rook on e1.")
    assert checks("Play Ne5 next.")
    assert checks(SAFETY) == []


def test_his_own_openings_may_be_named_anywhere():
    assert checks("You usually open with e4 and Nf3, and that's fine.") == []
    assert checks("You usually open with d4 and Nc3.")


def option(fen, san, cp, line, **kw):
    return MoveOption(san=san, eval_cp=cp, line_san=tuple(line),
                      legal_replies=legal_replies_after(chess.Board(fen), san), **kw)


QUEEN_FEN = session("e4", "e5", "Qh5", "Nc6")["current_fen"]


def queen_facts(considering=False):
    return MomentFacts(
        fen_before=QUEEN_FEN, played_san="Qxf7+", mover_is_white=True, move_number=3,
        options=(option(QUEEN_FEN, "Bc4", 20, ["Bc4", "g6", "Qf3"], is_engine_best=True),
                 option(QUEEN_FEN, "Qxf7+", -850, ["Qxf7+", "Kxf7", "Nf3"],
                        is_played=True)),
        engine={"depth": 12}, stored={})


LOST_QUEEN = session("e4", "e5", "Qh5", "Nc6", "Qxf7+", "Kxf7")
BEFORE_QUEEN = session("e4", "e5", "Qh5", "Nc6")


def test_about_a_move_the_engine_settles_it():
    good = "After Qxf7+ your opponent plays Kxf7 and takes your queen. Bc4 was the move."
    assert checks(good, session=LOST_QUEEN, facts=queen_facts()) == []


@pytest.mark.parametrize("text", [
    "You could have played Kxf7 there.",                    # the opponent's move
    "Kxf7 takes your rook.",                                # it takes the queen
    "Nf3 was better because it attacks the pawn.",          # nobody checked that
    "Qxf7+ was fine, but your king on e1 is weak.",
    "You should have played Qg4.",                          # never evaluated
])
def test_about_a_move_a_wrong_claim_is_refused(text):
    assert checks(text, session=LOST_QUEEN, facts=queen_facts()), text


def test_in_a_live_game_the_better_move_is_his_to_find():
    given = "Don't play Qxf7+. Bc4 is stronger."
    held = checks(given, session=BEFORE_QUEEN, facts=queen_facts(), reveal=False)
    assert "gives_the_move_away" in held
    subject = cc.Subject("considering", QUEEN_FEN, "Qxf7+")
    assert "Bc4" not in cc.describe_move(queen_facts(), subject)
    assert "Bc4" not in cc.plain_answer(student=SAFE_STUDENT, subject=subject,
                                        facts=queen_facts(), read=None)


@pytest.mark.parametrize("text", [
    "Your last move, Qg4, was too early.",
    "You played Bc4 and lost the queen.",                   # only on the engine's line
    "Your opponent played g6.",
])
def test_a_move_nobody_played_is_not_history(text):
    assert "move_not_played" in checks(text, session=LOST_QUEEN, facts=queen_facts()), text


@pytest.mark.parametrize("text", [
    "Your last move Qxf7+ gave up the queen.",
    "You played Qxf7+ and your opponent took back with Kxf7.",
    "If you had played Bc4, the queen was safe.",
    "You could have played Bc4.",
    "You haven't played Bc4 yet.",
])
def test_a_move_that_was_played_may_be_told(text):
    assert "move_not_played" not in checks(text, session=LOST_QUEEN,
                                           facts=queen_facts()), text


# 1 e4 e5 2 d4 exd4: Qxd4 wins the pawn back, and Nxd4 Nxd4 is a straight trade.
TRADE = session("e4", "e5", "d4", "exd4")
TRADE_FEN = TRADE["current_fen"]


def trade_facts():
    line = ["Qxd4", "Nc6", "Qd1", "Nf6"]
    return MomentFacts(
        fen_before=TRADE_FEN, played_san="Qxd4", mover_is_white=True, move_number=3,
        options=(option(TRADE_FEN, "Nf3", 10, ["Nf3", "Nc6", "Nxd4", "Nxd4", "Qxd4"],
                        is_engine_best=True),
                 option(TRADE_FEN, "Qxd4", -20, line, is_played=True)),
        engine={"depth": 12}, stored={})


def test_an_even_trade_is_not_told_as_a_loss():
    told = "After Nf3 Nc6, Nxd4 lets them take your knight with Nxd4."
    assert "trade_told_as_a_loss" in checks(told, facts=trade_facts(), session=TRADE)
    fair = "After Nf3 Nc6, Nxd4 is a trade: they take your knight with Nxd4, you take back."
    assert "trade_told_as_a_loss" not in checks(fair, facts=trade_facts(), session=TRADE)


def test_who_came_out_ahead_is_said_only_when_the_line_settles_it():
    # Qxd4 wins the pawn back: level, and the line ends on a quiet move
    assert cc.settled_material(trade_facts()) == 0
    assert "material_count_is_wrong" in checks(
        "That left you behind on material.", facts=trade_facts(), session=TRADE)
    # mid-exchange there is no result to tell
    facts = queen_facts()
    short = MomentFacts(**{**facts.__dict__, "options": (
        facts.options[0], option(QUEEN_FEN, "Qxf7+", -850, ["Qxf7+", "Kxf7"],
                                 is_played=True))})
    # ... unless the last capture cannot be taken back: the queen is simply gone
    assert cc.settled_material(short) == -8
    assert checks("Kxf7 takes your queen, leaving you far behind on material.",
                  facts=short, session=LOST_QUEEN) == []
    assert checks("You ended up far behind on material.", facts=short,
                  session=LOST_QUEEN) == []
    open_ = MomentFacts(**{**trade_facts().__dict__, "options": (
        trade_facts().options[0],
        option(TRADE_FEN, "Nf3", 0, ["Nf3", "Nc6", "Nxd4", "Nxd4"], is_played=True))})
    assert cc.settled_material(open_) is None


# 1 e4 e5 2 Nf3 d6 3 d4 Bg4 4 dxe5, and Black took back. Queens come off level;
# the pawn only falls on the move after.
PAWN = session("e4", "e5", "Nf3", "d6", "d4", "Bg4", "dxe5", "dxe5", "Qxd8+", "Kxd8",
               color="black")
PAWN_FEN = PAWN["move_history"][7]["fen_before"]


def pawn_facts():
    return MomentFacts(
        fen_before=PAWN_FEN, played_san="dxe5", mover_is_white=False, move_number=4,
        options=(option(PAWN_FEN, "Bxf3", -40, ["Bxf3", "Qxf3", "dxe5"],
                        is_engine_best=True),
                 option(PAWN_FEN, "dxe5", -170, ["dxe5", "Qxd8+", "Kxd8", "Nxe5"],
                        is_played=True)),
        engine={"depth": 12}, stored={})


@pytest.mark.parametrize("text, refused", [
    ("After dxe5 they can trade queens with Qxd8+ Kxd8 and then take the pawn with "
     "Nxe5, leaving you a pawn down.", False),
    ("Your opponent can trade queens with Qxd8+ and Kxd8 and then takes that pawn "
     "with Nxe5.", False),
    ("After Qxd8+ and Kxd8 you were a pawn behind.", True),
    ("After dxe5 your opponent simply takes your queen with Qxd8+.", True),
])
def test_the_pawn_is_lost_when_it_is_lost(text, refused):
    assert bool(checks(text, facts=pawn_facts(), session=PAWN)) is refused, text


def test_one_move_stopping_another_is_a_claim():
    assert "unproved_link" in checks("Bxf3 doesn't stop Qxf3.", facts=pawn_facts(),
                                     session=PAWN)


def test_his_rule_is_tied_to_a_move_only_when_the_board_says_so():
    subject = cc.Subject("played", QUEEN_FEN, "Qxf7+")
    # he put the queen on a square where it is taken, and that is his objective
    assert cc.touches_objective(queen_facts(), SAFE_STUDENT) == "broke"
    assert "very thing he is working on" in cc.describe_move(
        queen_facts(), subject, SAFE_STUDENT)
    # for a student working on something else, the rule stays out of it
    assert cc.touches_objective(queen_facts(), STRANGER) is None
    assert "working on" not in cc.describe_move(queen_facts(), subject, STRANGER)


@pytest.mark.parametrize("question, told", [
    ("why was dxe5 bad?", False),
    ("why was dxe5 bad, is it what I'm working on?", True),
])
def test_a_move_that_is_not_about_his_objective_is_answered_without_it(
        monkeypatch, question, told):
    async def facts(subject):
        return pawn_facts()

    monkeypatch.setattr(cc, "_move_facts", facts)
    monkeypatch.setattr(cc, "touches_objective", lambda facts, student: None)
    llm = says("dxe5 was a mistake. Bxf3 was better.")
    assert ask(question, session=PAWN, llm=llm)["source"] == "coach"
    assert ("Keeping your pieces safe" in llm.state["prompts"][0]) is told
    out = ask(question, session=PAWN, llm=says(TimeoutError()))
    assert ("working on" in out["text"]) is told


# ------------------------------------------------- what it may not say about him

@pytest.mark.parametrize("text, check", [
    ("You always leave pieces hanging.", "absolute_claim_about_student"),
    ("You never look at checks.", "absolute_claim_about_student"),
    ("You do this in every game.", "absolute_claim_about_student"),
    ("You've left a piece hanging 52 times.", "uncounted_number"),
    ("You've really improved at this.", "unmeasured_change"),
    ("You're impulsive.", "unmeasured_change"),
    ("You told me endgames bore you.", "invented_memory"),
    ("You keep losing to the Sicilian.", "unknown_opening"),
    ("Your biggest weakness is the endgame.", "ungrounded_student_claim"),
    ("You often run short on the clock.", "ungrounded_student_claim"),
    ("Yesterday you played well.", "invented_event"),
    # "don't" is only modesty when it is the coach's own
    ("You don't look at the clock.", "ungrounded_student_claim"),
    ("You don't know this, but you always rush.", "absolute_claim_about_student"),
])
def test_an_invented_fact_about_him_is_refused(text, check):
    assert check in checks(text), text


@pytest.mark.parametrize("text", [
    "The thing to keep doing: " + SAFETY,
    "You've left a piece where it can be taken 37 times in your last 30 games.",
    "I don't know yet whether you're good at endgames.",
    "I shouldn't have said you always lose on time.",
    "You can't win every game.",
    "I shouldn\u2019t have said you always lose on time.",
    "In your last game, Kh8 was the move that cost you.",
    "I haven't seen you play the Sicilian, so I can't say.",
])
def test_what_is_in_his_file_may_be_said(text):
    assert checks(text) == [], text


@pytest.mark.parametrize("text", [
    "I don\u2019t know that yet; I haven\u2019t read any of your games.",
    "I don\u2019t know your style yet, so I can\u2019t say which opening suits you.",
])
def test_saying_he_does_not_know_is_never_refused(text):
    assert checks(text, student=STRANGER) == [], text


def test_a_stranger_is_told_we_do_not_know_yet():
    assert checks("You usually rush.", student=STRANGER)
    assert checks("I don't know your games well enough yet.", student=STRANGER) == []
    out = ask("What am I bad at?", student=STRANGER, llm=says(TimeoutError()))
    assert "only seen a little of your chess so far" in out["text"]
    llm = says("I don't know yet.")
    ask("What am I bad at?", student=STRANGER, llm=llm)
    assert "You have not read any of his games" in llm.state["prompts"][0]


# ----------------------------------------------------------- when a claim fails

def test_a_refused_claim_is_handed_back_once():
    llm = says("You always hang pieces.", "Look at the square it lands on.")
    out = ask("what's my problem?", llm=llm)
    assert out["text"] == "Look at the square it lands on."
    assert out["source"] == "coach" and out["attempts"] == 2
    assert "always or never" in llm.state["prompts"][1]


def test_refused_twice_he_still_gets_something_true_and_useful():
    out = ask("what should I do?", session=BISHOP_HIT,
              llm=says("Play Ba4!", "Play Bxc6!"))
    assert out["source"] == "checked_facts" and out["attempts"] == 2
    assert "bishop on b5" in out["text"] and "pieces safe" in out["text"]
    assert "Ba4" not in out["text"]
    # and the fallback passes the very checks that refused the model
    assert checks(out["text"], session=BISHOP_HIT) == []


@pytest.mark.parametrize("student", [SAFE_STUDENT, MATE_STUDENT, STRANGER])
@pytest.mark.parametrize("where", [None, BISHOP_HIT, QUIET, LOST_QUEEN])
def test_every_fallback_passes_the_checks(student, where):
    out = ask("so?", student=student, session=where, llm=says(TimeoutError()))
    assert out["text"] and checks(out["text"], student=student, session=where) == []


@pytest.mark.parametrize("kind, where", [("played", LOST_QUEEN),
                                         ("considering", BEFORE_QUEEN)])
def test_the_fallback_about_a_move_passes_the_checks(kind, where):
    subject = cc.Subject(kind, QUEEN_FEN, "Qxf7+")
    text = cc.plain_answer(student=SAFE_STUDENT, subject=subject,
                           facts=queen_facts(), read=None)
    assert "Qxf7+" in text
    assert checks(text, session=where, facts=queen_facts(),
                  reveal=kind == "played") == []


def test_a_missing_engine_is_not_a_crash(monkeypatch):
    async def none(subject):
        return None

    monkeypatch.setattr(cc, "_move_facts", none)
    out = ask("is Ba4 good?", session=BISHOP_HIT, llm=says("Ba4 is strong."))
    assert out["source"] == "checked_facts"


def test_a_slow_model_hands_over_to_a_quick_one(monkeypatch):
    monkeypatch.setattr(cc, "FIRST_TRY_S", 0.05)
    models = []

    async def llm(system, user, *, model, max_tokens):
        models.append(model)
        if len(models) == 1:
            await asyncio.sleep(5)
        return "Look at the square it lands on."

    out = ask("what should I do?", llm=llm)
    assert out["source"] == "coach" and models == [cc.CHAT_MODEL, cc.FAST_MODEL]


def test_quotes_are_stripped_only_as_a_pair():
    assert ask("hi", llm=says('"Hello."'))["text"] == "Hello."
    assert ask("hi", llm=says('He asks "what now?"'))["text"].endswith('"')


def test_json_or_plain_words_are_both_an_answer():
    assert ask("hi", llm=says('{"text": "Hello."}'))["text"] == "Hello."
    assert ask("hi", llm=says("Hello."))["text"] == "Hello."


def test_a_runaway_client_is_slowed_down(monkeypatch):
    monkeypatch.setattr(cc, "MAX_PER_HOUR", 3)
    cc._asked.clear()
    assert [cc.too_many("x") for _ in range(4)] == [False, False, False, True]
    assert cc.too_many("somebody else") is False


# ------------------------------------------------------------------- the route

class _Sessions:
    def __init__(self, doc):
        self.doc = doc

    async def find_one(self, query, projection=None):
        if not self.doc:
            return None
        # A field the route forgets to ask for is a field it does not get.
        return {k: v for k, v in self.doc.items() if not projection or projection.get(k)}


class _DB:
    def __init__(self, doc=None):
        self.coach_sessions = _Sessions(doc)


class _User:
    user_id = "u"


def _post(monkeypatch, body, doc=None):
    from routes import coach_play

    seen = {}

    async def answer(db, **kw):
        seen.update(kw)
        return {"text": "Hello.", "source": "coach", "subject": "none"}

    monkeypatch.setattr(coach_play, "db", _DB(doc))
    monkeypatch.setattr(cc, "answer_student", answer)
    monkeypatch.setattr(cc, "too_many", lambda user_id: False)
    handler = getattr(coach_play.coach_chat_message, "__wrapped__",
                      coach_play.coach_chat_message)
    return asyncio.run(handler(request=body, user=_User())), seen


def test_the_route_answers_every_student_with_or_without_a_game(monkeypatch):
    out, seen = _post(monkeypatch, {"message": "hi"})
    assert out["success"] and out["response"] == "Hello."
    assert seen["session"] is None and seen["user_id"] == "u"
    out, seen = _post(monkeypatch, {"message": "hi", "session_id": "s", "history": "x"},
                      doc={**QUIET, "user_id": "u"})
    assert seen["session"]["current_fen"] == QUIET["current_fen"]
    assert seen["history"] == []


def test_the_server_refuses_a_game_he_chose_to_play_alone(monkeypatch):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as err:
        _post(monkeypatch, {"message": "hi", "session_id": "s"},
              doc={**QUIET, "user_id": "u", "game_mode": "play"})
    assert err.value.status_code == 403
    out, _ = _post(monkeypatch, {"message": "hi", "session_id": "s"},
                   doc={**QUIET, "user_id": "u", "game_mode": "coach"})
    assert out["success"]


def test_the_route_keeps_another_students_game_private(monkeypatch):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as err:
        _post(monkeypatch, {"message": "hi", "session_id": "s"},
              doc={**QUIET, "user_id": "someone"})
    assert err.value.status_code == 403
