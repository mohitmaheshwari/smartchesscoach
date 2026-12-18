"""What a student's own games prove, and one subject per conversation.

Two faults these hold shut. A coach may not blame a loss on something nobody
showed, so a cause needs three lost games that the board or a trusted detector
says turned on it. And Game Review must get the same one-objective briefing as
Coach Chat, so a review cannot pair his objective with another thing.

Run: python -m pytest backend/tests/test_student_evidence.py
"""
import asyncio
import os
import re
import sys

import chess
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import coach_chat as cc  # noqa: E402
from services import student_evidence as se  # noqa: E402
from services.coaching_conversation import (  # noqa: E402
    CoachAct,
    StudentContext,
    StudentReply,
    decide_coaching_act,
    respond_to_reply,
)
from services import student_briefing as se_briefing  # noqa: E402
from services.student_briefing import asks_why_he_loses  # noqa: E402
from tests.test_coach_chat import KING_STUDENT, SAFE_STUDENT, queen_facts  # noqa: E402

# White plays 4.Nxe5 and loses the knight to Nxe5 (a real game of the corpus).
BEFORE = "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
TAKEN = "r1bqkb1r/pppp1ppp/5n2/4n3/2B1P3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5"
# The same, if his opponent had not taken it.
SAFE = "r1bqkb1r/ppp2ppp/2np1n2/4N3/2B1P3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5"


def lost_game(i, *, cost=360, after=-330, uci="f3e5", next_fen=TAKEN, ends=-600, **game):
    g = {"game_id": f"g{i}", "result": "0-1", "user_color": "white", **game}
    rows = [{"game_id": f"g{i}", "ply": 7, "color": "white", "eval_before": 30,
             "cp_loss": cost, "fen_before": BEFORE, "move_uci": uci},
            {"game_id": f"g{i}", "ply": 9, "color": "white", "eval_before": after,
             "cp_loss": 0, "fen_before": next_fen, "move_uci": "d2d4"},
            {"game_id": f"g{i}", "ply": 11, "color": "white", "eval_before": ends,
             "cp_loss": 0, "fen_before": next_fen, "move_uci": "d2d4"}]
    return g, rows


def evidence(*pairs):
    return se.evidence_from([g for g, _ in pairs], [r for _, rows in pairs for r in rows])


def test_the_same_thing_in_three_lost_games_is_an_answer():
    why = evidence(*[lost_game(i) for i in range(6)])["losses"]
    assert why["lost"] == 6 and why["window"] == 6
    assert why["cause"]["topic"] == "piece_safety" and why["cause"]["in_games"] == 6
    assert "knight on e5 could be taken, and it was" in why["cause"]["detail"]


# (the piece was not taken; a small slip; he came back to level; too few of them)
@pytest.mark.parametrize("games", [
    [lost_game(i, next_fen=SAFE) for i in range(6)],
    [lost_game(i, cost=90) for i in range(6)],
    [lost_game(i, ends=0) for i in range(6)],
    [lost_game(i) for i in range(2)] + [lost_game(i, next_fen=SAFE) for i in range(2, 6)],
    [lost_game(i) for i in range(3)] + [lost_game(i, next_fen=SAFE) for i in range(3, 19)],
])
def test_a_loss_is_never_blamed_on_what_was_not_shown(games):
    assert evidence(*games)["losses"]["cause"] is None


def test_a_game_he_won_is_no_reason_for_losing():
    games = [lost_game(i, result="1-0") for i in range(6)]
    assert "losses" not in evidence(*games)


def test_time_is_the_reason_only_in_a_game_he_was_not_losing():
    def out_of_time(ends):
        return [lost_game(i, cost=0, after=0, ends=ends, termination="timeout")
                for i in range(6)]
    assert evidence(*out_of_time(50))["losses"]["cause"]["topic"] == "time_management"
    assert evidence(*out_of_time(-700))["losses"]["cause"] is None


def test_a_trade_is_not_a_piece_left_to_be_taken():
    board = chess.Board()
    for san in ("e4", "e5", "Nf3", "Nc6", "d4", "exd4"):
        board.push_san(san)
    before = board.fen()
    move = board.parse_san("Nxd4")
    board.push(move)
    board.push_san("Nxd4")
    assert se.taken_piece({"fen_before": before, "move_uci": move.uci()},
                          {"fen_before": board.fen()}) is None


@pytest.mark.parametrize("question,in_a_game,yes", [
    ("Why do I keep losing?", False, True),
    ("why am i losing so many games", True, True),
    ("Why can't I win?", False, True),
    ("Why am I losing?", True, False),           # the game on the board
    ("Why did I lose that game?", False, False),
    ("What should I work on?", False, False),
])
def test_when_he_is_asking_why_he_loses(question, in_a_game, yes):
    assert asks_why_he_loses(question, in_a_game) is yes


# ------------------------------------------------------- what the coach is told

CAUSE = {"topic": "piece_safety", "in_games": 5, "what": se._WHAT["piece_safety"],
         "detail": "In one of his games, with White, his queen on c6 could be taken, and it was."}
PROVED = {"losses": {"window": 30, "lost": 11, "cause": CAUSE},
          "own_games": {"king_safety": {"in_games": 7, "of_games": 30, "detail":
                        "In one of his games, with Black, his king was under attack "
                        "and he played Qe7."}}}


def knows(student, **more):
    return StudentContext(**{**student.__dict__,
                             "game_read": {**(student.game_read or {}), **(more or PROVED)}})


KING = knows(KING_STUDENT)
WHY = "Why do I keep losing?"


def told(question, student=KING):
    return cc.student_briefing(cc.for_this_question(student, question))


def said(text, question=WHY, student=KING):
    who = cc.for_this_question(student, question)
    return [v["check"] for v in cc.violations_in(
        text, question=question, briefing=cc.student_briefing(who), facts=None, read=None,
        pos=None, reveal=True) + cc.voice_violations(text, student=who, question=question)]


def test_why_he_loses_is_answered_with_the_count_and_nothing_else():
    given = told(WHY)
    # the coach is told the count; he is told to say it in words, never the numbers
    assert "In 5 of those 11" in given and "left a piece" in given
    assert '"in some of the games you lost"' in given and "never the numbers" in given
    assert "king" not in given.lower()               # his objective is another thing
    assert "WHY HE LOSES" not in told("What should I work on?")


# 5 of the 11 he lost: the "some" step. The count picks the words and stays
# out of them (Mohit, 25 Sep: no numbers, ever; coordinator 12-17, option b).
@pytest.mark.parametrize("text,check", [
    ("In some of the games you lost, you left a piece where it could be taken.", None),
    ("In some of your losses a piece could simply be taken. In one of your games, "
     "with White, your queen on c6 could be taken.", None),
    ("In 5 of the 11 games you lost, you left a piece where it could be taken.",
     "says_a_number"),
    ("In five of your losses a piece could simply be taken.", "says_a_number"),
    ("In some of the games you lost, about 45% of the time, a piece hung.", "says_a_number"),
    ("You leave pieces where they can be taken.", "leaves_out_how_often"),
    ("In most of the games you lost, a piece could be taken.",
     "says_more_often_than_counted"),
    ("In every game you lost, a piece could be taken.", "says_more_often_than_counted"),
    ("In some of the games you lost a piece was taken. The reason you lose is that.",
     "blames_more_than_was_counted"),
    ("In some of the games you lost a piece could be taken; that isn't what decided the "
     "other losses.", "blames_more_than_was_counted"),
    ("In some of the games you lost, your king was under attack.", "second_objective"),
])
def test_the_count_is_said_as_it_was_counted(text, check):
    got = said(text)
    assert (not got) if check is None else (check in got), got


@pytest.mark.parametrize("n,lost,step", [
    (1, 1, "one"), (1, 2, "one"), (2, 2, "every"), (1, 11, "one"), (2, 11, "some"),
    (5, 11, "some"), (6, 11, "most"), (10, 11, "most"), (11, 11, "every"),
    (2, 4, "some"), (3, 4, "most"),
])
def test_the_count_picks_the_step(n, lost, step):
    assert se_briefing.how_often(n, lost) == step


def test_no_step_says_more_than_was_counted():
    for lost in range(1, 41):
        for n in range(1, lost + 1):
            step = se_briefing.how_often(n, lost)
            assert {"every": n == lost and lost > 1, "most": 2 * n > lost,
                    "some": 2 <= n and 2 * n <= lost, "one": n == 1}[step], (n, lost, step)


@pytest.mark.parametrize("n,lost", [(1, 11), (2, 11), (5, 11), (6, 11), (11, 11), (1, 1)])
def test_each_step_said_in_its_own_words_passes(n, lost):
    student = knows(KING_STUDENT, losses={"window": 30, "lost": lost,
                                          "cause": {**CAUSE, "in_games": n}})
    words = se_briefing.how_often_words(n, lost)
    text = f"{words[:1].upper()}{words[1:]}, you left a piece where it could be taken."
    assert not said(text, student=student), (text, said(text, student=student))


def _count_digits(text):
    """Digits left once squares and moves are taken out: c6, Nf3, exd5."""
    return re.findall(r"\d+|%", re.sub(r"[A-Za-z]\d", "", text))


def test_no_digit_ever_reaches_the_player():
    """No count reaches him as a number, with a cause or without, model or no model."""
    for window, lost, n in ((30, 11, 5), (30, 11, 6), (30, 11, 11), (30, 11, 1),
                            (12, 3, 2), (60, 40, 25), (30, 12, None)):
        cause = {**CAUSE, "in_games": n} if n else None
        student = knows(KING_STUDENT, losses={"window": window, "lost": lost, "cause": cause},
                        own_games=KING_GAME)
        who = cc.for_this_question(student, WHY)
        text = cc.plain_answer(student=who, subject=cc.Subject("none"), facts=None,
                               read=None, question=WHY)
        assert not _count_digits(text), (window, lost, n, text)
        assert not re.search(r"\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|"
                             r"twelve|twenty|forty)\b", text, re.I), text
        assert not cc.games_seen_violations(text), text
    # Nothing picked for him yet: "I've read one of your games" counts games too
    # (coordinator, 17 Dec). Asked every way, with and without games read.
    for read in (None, {"games_read": 1}, {"games_read": 9}):
        for question in (WHY, "What should I work on?", "Am I getting better?"):
            who = cc.for_this_question(StudentContext(game_read=read), question)
            text = cc.plain_answer(student=who, subject=cc.Subject("none"), facts=None,
                                   read=None, question=question)
            assert not _count_digits(text) and not cc.games_seen_violations(text), text
            assert not re.search(r"\b(?:one|two|three|nine) (?:of your )?games?\b", text,
                                 re.I), text


# No one cause counted across his losses is not "no answer" (Mohit, 12-10: no
# minimum games before the coach has a view). The chat said "I can't tell you
# one thing that explains those losses" (report_2026-12-14, item 10); the
# answer is what the coach chose for him from his games, with his own game.
KING_GAME = {"king_safety": {"in_games": 7, "of_games": 30, "game_id": "g7", "move": 19,
             "detail": "In one of his games, with Black, his king was under attack and "
                       "he played Qe7."}}


def test_with_nothing_counted_he_hears_what_to_fix_first():
    student = knows(KING_STUDENT, losses={"window": 30, "lost": 12, "cause": None},
                    own_games=KING_GAME)
    given = told(WHY, student)
    assert "no one thing keeps" not in given
    assert "Answering threats to your king" in given and "Qe7" in given
    assert "HE ASKED WHY HE KEEPS LOSING" in given and "give no count" in given
    # inside a game too, when he asks about his games
    who = cc.for_this_question(student, "Why do I keep losing games?", in_a_game=True)
    assert "Qe7" in cc.student_briefing(who)
    assert cc.game_link(who) == "/game/g7?move=19"


def test_show_me_a_game_brings_his_game_and_its_link():
    student = knows(KING_STUDENT, own_games=KING_GAME)
    question = "Can you show me one game where that happened?"
    who = cc.for_this_question(student, question, in_a_game=True)
    assert "Qe7" in cc.student_briefing(who)
    assert cc.game_link(who) == "/game/g7?move=19"


def test_a_counted_cause_links_its_own_game():
    cause = {**CAUSE, "game_id": "g3", "move": 23}
    student = knows(KING_STUDENT, losses={"window": 30, "lost": 11, "cause": cause})
    assert cc.game_link(cc.for_this_question(student, WHY)) == "/game/g3?move=23"


def test_evidence_remembers_the_game_and_move():
    why = evidence(*[lost_game(i) for i in range(6)])["losses"]
    assert why["cause"]["game_id"] == "g0" and why["cause"]["move"] == 4


@pytest.mark.parametrize("cause", [CAUSE, {**CAUSE, "topic": "time_management",
                                           "what": se._WHAT["time_management"],
                                           "detail": ""}])
def test_with_no_model_the_answer_is_the_same_truth(cause):
    student = knows(KING_STUDENT, losses={"window": 30, "lost": 11, "cause": cause})
    who = cc.for_this_question(student, WHY)
    text = cc.plain_answer(student=who, subject=cc.Subject("none"), facts=None, read=None,
                           question=WHY)
    assert "in some of the games you lost" in text.lower() and not said(text, student=student), text
    assert " he " not in text and " his " not in text


def test_with_no_model_and_no_count_the_answer_is_his_objective():
    student = knows(KING_STUDENT, losses={"window": 30, "lost": 11, "cause": None},
                    own_games=KING_GAME)
    who = cc.for_this_question(student, WHY)
    text = cc.plain_answer(student=who, subject=cc.Subject("none"), facts=None, read=None,
                           question=WHY)
    assert text.startswith("From your games, the thing I'd fix first is"), text
    assert "your king was under attack and you played Qe7" in text
    assert "can't be sure" not in text and "no one thing" not in text
    assert not said(text, student=student), said(text, student=student)
    assert " he " not in text and " his " not in text


def test_two_students_with_one_objective_hear_their_own_games():
    question = "What should I work on?"
    assert "his king was under attack and he played Qe7" in told(question)
    assert not said("Look at what is aimed at your king first. In one of your games, with "
                    "Black, your king was under attack and you played Qe7.", question)
    assert "not_his_last_game" in said(
        "In your newest game your king was under attack and you played Qe7.", question)
    where = {"piece_safety": {"in_games": 2, "of_games": 30, "detail":
             "In one of his games, with White, his bishop on g5 could be taken."}}
    student = knows(SAFE_STUDENT, own_games=where)
    assert not said("In one of your games your bishop on g5 could be taken.", question, student)
    assert "his_own_game_told_wrong" in said(
        "In one of your games your knight on g5 could be taken.", question, student)
    # and with the board in front of him, not unless he asks about his work
    who = cc.for_this_question(KING, "What should I look for here?", in_a_game=True)
    assert "Qe7" not in cc.student_briefing(who)


# ------------------------------------------------------------------ Game Review

def coach_that_says(*answers):
    seen = []
    pending = list(answers)

    async def llm(system, user, **_):
        seen.append(user)
        return pending.pop(0)

    llm.seen = seen
    return llm


MIXED = '{"kind":"explain","text":"You often leave pieces where they can be taken."}'
FINE = '{"kind":"explain","text":"Look at what is coming at your king first."}'


def test_game_review_is_told_one_thing_and_so_is_the_reply():
    act = CoachAct(kind="ask", text="What did you expect here?")
    for run in (lambda llm: decide_coaching_act(queen_facts(), student=KING, llm=llm),
                lambda llm: respond_to_reply(queen_facts(), act, StudentReply(text="Not sure."),
                                             student=KING, llm=llm)):
        llm = coach_that_says(FINE)
        assert asyncio.run(run(llm)).text
        assert "Answering threats to your king" in llm.seen[0]
        assert "Leaving a piece" not in llm.seen[0] and "Kh8" not in llm.seen[0]


def test_game_review_is_sent_back_when_it_brings_up_another_thing():
    llm = coach_that_says(MIXED, FINE)
    act = asyncio.run(decide_coaching_act(queen_facts(), student=KING, llm=llm))
    assert act.text.startswith("Look at what is coming")
    assert "not what he is working on" in llm.seen[1]


# ---------------------------------------------- a motif is said only when proved
# Loop check, 17 Dec: the no-model chat said "there was a skewer to find and
# you played d4" from G-S11-02's stored label missed_skewer. Neither the
# skewer prover nor Stockfish 17.1 at depth 22 sees a skewer there (best
# 19...R2xe3 20.fxe3 Ne5). The words come from se._detail, which both the
# chat's fallback and the coach's briefing read.

D4_ROW = {"fen_before": "4r1k1/p2n1ppp/1qpb4/2pp4/8/1PPPBQ1P/P2NrPP1/3R1RK1 b - - 8 19",
          "move_uci": "d5d4", "subtype": "missed_skewer", "missed_pattern": "missed_tactic"}
SKEWER_FEN = "4k2r/8/8/8/8/2K5/8/R7 w - - 0 1"      # Ra8+ skewers king and rook


def test_a_stored_skewer_the_board_does_not_prove_is_not_named():
    said = se._detail(D4_ROW, "missed_tactic")
    assert "skewer" not in said.lower()
    assert said == "In one of his games, with Black, there was a better move and he played d4."
    assert "skewer" not in cc._to_him(said).lower()          # the fallback's words


def test_a_skewer_the_board_proves_is_named():
    row = {"fen_before": SKEWER_FEN, "move_uci": "a1a2", "subtype": "missed_skewer"}
    assert se._detail(row, "missed_tactic") == \
        "In one of his games, with White, there was a skewer to find and he played Ra2."


def test_the_skewer_he_played_is_not_a_skewer_he_missed():
    row = {"fen_before": SKEWER_FEN, "move_uci": "a1a8", "subtype": "missed_skewer"}
    assert "skewer" not in se._detail(row, "missed_tactic")


def test_a_pin_is_never_named_from_a_label():
    row = {**D4_ROW, "subtype": "missed_pin"}
    assert "pin" not in se._detail(row, "missed_tactic").split("played")[0]


def test_a_label_with_no_prover_or_a_broken_board_names_nothing():
    board = chess.Board(SKEWER_FEN)
    assert se.proved_motif(board, "missed_discovered_attack") is None
    assert se.proved_motif(board, None) is None
    assert se.proved_motif(board, "missed_skewer") == "skewer"


# ---------------------------------------- an example has to show the lead's idea
# Coordinator, 17 Dec: an example shown under the lead must show the lead's
# idea on the board (1042b9c8a's rule and check, coach_plan_service
# .pattern_targets, reused). G-S11-02 d4 sat under "see if there's something
# to win" with nothing to win: the point was his rook on e2 under attack.
from tests.test_coach_chat import MATE_STUDENT  # noqa: E402

SKEWER_ROW = {"fen_before": SKEWER_FEN, "move_uci": "a1a2", "subtype": "missed_skewer",
              "missed_pattern": "missed_tactic"}


def _games_and_rows(*rows):
    games = [{"game_id": f"m{i}", "result": "1-0", "user_color": "white"} for i in range(len(rows))]
    return games, {f"m{i}": [{**r, "game_id": f"m{i}"}] for i, r in enumerate(rows)}


def test_d4_does_not_show_something_to_win_and_a_proved_skewer_does():
    assert se.shows_the_idea(D4_ROW, "missed_tactic") is False
    assert se.shows_the_idea(SKEWER_ROW, "missed_tactic") is True


def test_the_example_is_the_newest_move_that_shows_it_and_the_count_keeps_both():
    games, rows = _games_and_rows(D4_ROW, SKEWER_ROW)        # m0 (d4) is the newest
    mine = se.own_games(games, rows)["missed_tactic"]
    assert mine["game_id"] == "m1" and "a skewer to find and he played Ra2" in mine["detail"]
    assert mine["in_games"] == 2


def test_with_no_move_that_shows_it_there_is_no_example_and_the_words_stay():
    games, rows = _games_and_rows(D4_ROW)
    assert "missed_tactic" not in se.own_games(games, rows)
    student = knows(MATE_STUDENT, own_games=se.own_games(games, rows))
    question = "What should I work on?"
    who = cc.for_this_question(student, question)
    text = cc.plain_answer(student=who, subject=cc.Subject("none"), facts=None, read=None,
                           question=question)
    assert "d4" not in text and "one of your games" not in text, text
    assert "d4" not in cc.student_briefing(who)
    assert cc.game_link(who) is None


def test_the_why_he_loses_example_has_to_show_it_too():
    def lost(i, row):
        g = {"game_id": f"w{i}", "result": "1-0", "user_color": "black"}
        return g, [{**row, "game_id": f"w{i}", "ply": 37, "color": "black", "eval_before": 20,
                    "cp_loss": 238},
                   {**row, "game_id": f"w{i}", "ply": 39, "color": "black", "eval_before": 300,
                    "cp_loss": 0, "move_uci": "e8e7", "subtype": None, "missed_pattern": None}]
    why = evidence(*[lost(i, D4_ROW) for i in range(6)])["losses"]
    assert why["cause"]["topic"] == "missed_tactic"
    assert why["cause"]["detail"] == "" and "game_id" not in why["cause"]


# ------------------------------------- a reply that links a game never denies it
# WELCOME's model-on smoke, 17 Dec: "Show me a game where it happened." got
# "I don't know which game it was yet. ..." while the reply linked
# /game/G-S11-06?move=18. The model is told a game is shown under its answer
# (no id, no date), a reply that denies it is refused, and the no-model
# answer says "Here is one of those games."
from tests.test_coach_chat import ask, says  # noqa: E402

SHOW = "Show me a game where it happened."
DENIAL = ("I don't know which game it was yet. I do know that in one of your games your "
          "king was under attack.")
GOOD = "Here is one of those games: your king was under attack and you played Qe7."


def _shown():
    return knows(KING_STUDENT, own_games=KING_GAME, losses=None)


def test_a_reply_with_a_link_never_says_it_does_not_know_the_game():
    student = _shown()
    who = cc.for_this_question(student, SHOW)
    assert cc.game_link(who) == "/game/g7?move=19"
    assert "denies_the_game_shown" in [v["check"] for v in cc.voice_violations(
        DENIAL, student=who, question=SHOW)]
    assert "denies_the_game_shown" not in [v["check"] for v in cc.voice_violations(
        GOOD, student=who, question=SHOW)]


def test_with_no_link_saying_so_is_allowed():
    who = cc.for_this_question(KING_STUDENT, SHOW)
    assert cc.game_link(who) is None
    assert "denies_the_game_shown" not in [v["check"] for v in cc.voice_violations(
        DENIAL, student=who, question=SHOW)]


def test_the_model_is_told_a_game_is_shown_and_a_denial_is_sent_back():
    llm = says(DENIAL, GOOD)
    out = ask(SHOW, student=_shown(), llm=llm)
    assert cc.SHOWN_GAME_NOTE in llm.state["prompts"][0]
    assert "g7" not in cc.SHOWN_GAME_NOTE and "date" in cc.SHOWN_GAME_NOTE
    assert out["link"] == "/game/g7?move=19"
    assert "don't know which game" not in out["text"].lower(), out


def test_with_no_model_the_answer_gives_the_game_it_links():
    llm = says(RuntimeError("no model"))
    out = ask(SHOW, student=_shown(), llm=llm)
    assert out["source"] == "checked_facts" and out["link"] == "/game/g7?move=19"
    assert out["text"].startswith("Here is one of those games."), out["text"]
    assert "can't be sure" not in out["text"] and "won't guess" not in out["text"]


# --------------------------- a king example has to show the king under attack
# The cohort check, 17 Dec: "In one of your games, your king was under attack
# and you played Bb7" (G-S06-09 26...Bb7, stored ignored_king_attack). On
# that board nothing was aimed at his king: Stockfish 17.1 with his opponent
# to move again finds only Re7, worth nothing; Bb7 itself let Re7 win the
# bishop. The same for G-S04-01 23.Qh6 and G-S07-14 18.Nh4.
def _king_row(fen, uci, game="k1", ply=52):
    board = chess.Board(fen)
    return {"game_id": game, "ply": ply, "color": "white" if board.turn else "black",
            "fen_before": fen, "move_uci": uci, "eval_before": 30, "cp_loss": 400,
            "missed_pattern": "king_safety", "subtype": "ignored_king_attack",
            # Made by the current deriver: an older king label is not trusted
            # at all (cognitive_gap_subtypes.king_label_is_backed, 18 Dec).
            "deriver_identity": {"dependencies": {"cognitive_gap_subtypes": {}}}}


QUIET_KING = _king_row("r1br4/6bk/p7/1pp5/3p4/1P4R1/PBP3PP/4R1K1 b - - 2 26", "c8b7")
IN_CHECK = _king_row("4k3/8/8/8/8/8/4q3/4K3 w - - 0 30", "e1e2", game="k2")
MATE_THREAT = _king_row("r5k1/8/8/8/8/8/5PPP/6K1 w - - 0 30", "g1f1", game="k3")


def test_the_stored_label_is_a_king_topic():
    assert se._topic_of(QUIET_KING) == "king_safety"


def test_a_king_label_from_before_the_fix_is_no_topic_at_all():
    old = {k: v for k, v in MATE_THREAT.items() if k != "deriver_identity"}
    assert se._topic_of(old) is None
    games = [{"game_id": "k3", "result": "1-0", "user_color": "white"}]
    assert "king_safety" not in (se.evidence_from(games, [old]).get("own_games") or {})


def test_a_king_example_needs_the_king_under_attack_on_the_board():
    assert not se.shows_the_idea(QUIET_KING, "king_safety")
    assert "under attack" not in se._detail(QUIET_KING, "king_safety")
    assert se._detail(QUIET_KING, "king_safety").endswith("a better move and he played Bb7.")
    for row in (IN_CHECK, MATE_THREAT):                 # in check; mate in one if he passed
        assert se.shows_the_idea(row, "king_safety"), row["fen_before"]
        assert "his king was under attack" in se._detail(row, "king_safety")


def test_the_king_example_is_the_newest_one_that_shows_it():
    games = [{"game_id": g, "result": "1-0", "user_color": c}
             for g, c in (("k1", "black"), ("k3", "white"))]       # k1 newest
    mine = se.evidence_from(games, [QUIET_KING, MATE_THREAT])["own_games"]
    assert mine["king_safety"]["game_id"] == "k3"
    assert mine["king_safety"]["in_games"] == 2                     # every game counts
    only_quiet = se.evidence_from(games[:1], [QUIET_KING]).get("own_games") or {}
    assert "king_safety" not in only_quiet                          # no example, no claim


# ------------------- the coach file's habit instance has to show it, too
# Cohort check, 17 Dec: with no king example left in the chat's evidence,
# S09 still heard "you played Qa4 as Black without answering an attack on
# your king": the coach file's habit instance (student_read -> "A real
# instance from his own game"), G-S09-26 36...Qa4, with nothing at his king.
from services.player_coach_file import student_read  # noqa: E402


def _habit_doc(kind, *fens_and_sans):
    moments = [{"san": san, "fen_before": fen, "color": "white", "date": None}
               for fen, san in fens_and_sans]
    return {"habit": {"label": "Not answering an attack on the king", "kind": kind,
                      "moments": moments, "measured": {"moments": 3}}}


def test_a_king_habit_instance_needs_the_king_under_attack():
    quiet = (QUIET_KING["fen_before"], "Bb7")
    threat = (MATE_THREAT["fen_before"], "Kf1")
    assert student_read(_habit_doc("king_attack", quiet))["habit"]["example"] is None
    ex = student_read(_habit_doc("king_attack", quiet, threat))["habit"]["example"]
    assert ex["san"] == "Kf1"                       # the first one that shows it
    other = student_read(_habit_doc("piece_left", quiet))["habit"]["example"]
    assert other["san"] == "Bb7"                    # other habits are told as they are


def test_i_do_not_know_to_show_me_a_game_is_a_denial_when_one_is_linked():
    # Cohort check, 17 Dec (S10): "I don't know that yet. I do know that in
    # one of your games as Black, your rook could be taken." under a link.
    s10 = "I don't know that yet. I do know that in one of your games your king was under attack."
    student = _shown()
    who = cc.for_this_question(student, SHOW)
    assert "denies_the_game_shown" in [v["check"] for v in cc.voice_violations(
        s10, student=who, question=SHOW)]
    other = "Am I getting better?"                       # honest there
    assert "denies_the_game_shown" not in [v["check"] for v in cc.voice_violations(
        s10, student=cc.for_this_question(student, other), question=other)]
    assert "denies_the_game_shown" not in [v["check"] for v in cc.voice_violations(
        GOOD, student=who, question=SHOW)]
