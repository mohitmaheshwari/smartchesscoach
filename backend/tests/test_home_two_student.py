"""Home 2 about the student (services/home_two_student).

What these hold: the board is the one he left behind and the move is legal on
it; the question names that move; the reply teaches a habit and then offers a
game; Progress 2 does not show the same moment or, when neither page has one,
the same stranger's talk.
"""
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import chess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import home_talk, home_two_student as h2  # noqa: E402
from services import progress_two as p2  # noqa: E402

DAY = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
# 1.e4 e5 2.Nf3 Nc6 3.Bc4 Bc5, White to play, and Nxe5 loses the knight.
FEN = "r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
GAME = {"game_id": "g1", "user_color": "white", "played_at_utc": DAY, "platform": "lichess"}
OLDER = {"game_id": "g0", "user_color": "white", "platform": "lichess",
         "played_at_utc": datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)}
ROW = {"game_id": "g1", "ply": 7, "move_number": 4, "color": "white", "fen_before": FEN,
       "move_uci": "f3e5", "missed_pattern": "piece_safety", "subtype": "simple_hang",
       "severity": "critical", "cp_loss": 300}
OLD_ROW = dict(ROW, game_id="g0", ply=5, move_number=3)


def _newest():
    return p2.moments_from([GAME, OLDER], [ROW, OLD_ROW], most=1, order="age")[0]


# -- the board and the move ------------------------------------------------
def test_the_board_is_the_position_he_left_behind():
    turns = h2.turns_for(_newest())
    board = chess.Board(turns[1]["fen"])
    # His knight really is on e5, and it is Black to move there.
    assert board.piece_at(chess.E5) == chess.Piece(chess.KNIGHT, chess.WHITE)
    assert board.turn is chess.BLACK
    assert turns[1]["last_move"] == ["f3", "e5"]


def test_a_move_the_board_refuses_is_no_talk():
    broken = dict(_newest(), played={"uci": "a1a8", "san": "Ra8"})
    assert h2.turns_for(broken) is None


def test_the_board_is_turned_the_way_he_saw_it():
    black = dict(_newest(), orientation="black")
    assert h2.turns_for(black)[1]["orientation"] == "black"


# -- what is said ----------------------------------------------------------
def test_it_is_the_newest_game_not_the_worst_one():
    one = _newest()
    assert one["game_id"] == "g1"
    assert "8 December" in h2.turns_for(one)[0]["lines"][0]


def test_the_question_names_the_move_he_played():
    ask = h2.turns_for(_newest())[2]
    assert "Nxe5" in ask["text"]
    assert ask["text"].count("?") == 1
    assert ask["input"] == "choice"            # the words box comes with it


def _coach_said(turns):
    return " ".join(line for turn in turns if turn["kind"] == "say"
                    for line in turn["lines"])


def test_the_reply_teaches_a_habit_and_then_offers_a_game():
    turns = h2.reply_turns(_newest(), "missed", "")
    assert h2.TEACH["piece_safety"] in _coach_said(turns)
    where = {one["label"]: one["href"] for one in turns[-1]["choices"]}
    assert where["Play a game"] == "/play-with-coach-2"
    # Said once, and only here: this page is one moment, Progress 2 is the
    # whole picture.
    assert where["See what I think of your chess"] == "/progress-2"


def test_his_own_answer_comes_back_first_in_his_own_words():
    """The page reads the student turn as the line between what has been said
    and what is still open, so a reply without one leaves the talk adrift."""
    chosen = h2.reply_turns(_newest(), "missed", "")[0]
    assert chosen["kind"] == "student" and chosen["said"] == "I did not see it"
    typed = h2.reply_turns(_newest(), "", "I thought it was free")[0]
    assert typed["kind"] == "student" and typed["said"] == "I thought it was free"


def test_an_unknown_pattern_still_gets_one_true_habit():
    odd = dict(_newest(), pattern="no_such_thing", plain=False)
    assert h2.GENERAL_TEACH in _coach_said(h2.reply_turns(odd, "plan", ""))


def test_typed_words_are_answered_as_words():
    said = _coach_said(h2.reply_turns(_newest(), "", "I thought the pawn was free"))
    assert h2.HEARD_TYPED in said
    assert h2.HEARD["plan"] not in said


def test_the_reply_never_says_what_the_board_did_not_show():
    """The note is read off the board; nothing else about the move is said."""
    general = dict(_newest(), note=p2.GENERAL, plain=False)
    assert p2.GENERAL not in _coach_said(h2.reply_turns(general, "unsure", ""))


def test_the_coach_does_not_read_the_note_back_to_him():
    """It is under the board a line above. The reply adds the habit, not the
    sentence he has just read."""
    one = _newest()
    said = _coach_said(h2.reply_turns(one, "missed", ""))
    assert one["note"] not in said
    assert h2.TEACH["piece_safety"] in said


# -- the same talk is not given twice --------------------------------------
def test_progress_two_leaves_the_moment_home_two_took():
    mine = _newest()
    rest = p2.moments_from([GAME, OLDER], [ROW, OLD_ROW], most=3,
                           skip=[p2.key_of(mine)])
    assert p2.key_of(mine) not in [p2.key_of(one) for one in rest]
    assert rest, "the older game still has something to show"


def test_the_student_sees_no_empty_page_when_that_was_his_only_moment():
    """One game, one moment, taken by Home 2: Progress 2 says nothing rather
    than repeating it. The route then shows the example."""
    rest = p2.moments_from([GAME], [ROW], most=3, skip=[p2.key_of(_newest())])
    assert rest == []
    assert p2.compose({}, {}, rest) is None


def test_the_example_is_not_the_talk_home_two_falls_back_to():
    home = " ".join(
        line for turn in home_talk.start("practice_a")["turns"]
        for line in (turn.get("lines") or [])
    )
    example = " ".join(
        piece for para in p2.sample_story()["said"] for piece in para
        if isinstance(piece, str)
    )
    assert home.strip()
    assert example.strip()
    for sentence in [s.strip() for s in home.split(".") if len(s.strip()) > 20]:
        assert sentence not in example, sentence


def test_the_example_is_still_a_real_position_and_still_says_whose():
    story = p2.sample_story()
    assert story["label"] == home_talk.LABEL
    for one in story["moments"].values():
        chess.Board(one["fen"])              # raises if it is not a position


# -- the talk's name -------------------------------------------------------
def test_the_id_names_the_move_and_the_day():
    one = _newest()
    got = h2.conversation_id(one, today=date(2026, 12, 10))
    assert got == "mine:g1:7:2026-12-10"
    assert h2.is_mine(got) and not h2.is_mine("practice_a:2026-12-10")


def test_the_written_talks_are_untouched():
    """Home 2's fallback and its answers are the same file they were."""
    talks = json.loads(home_talk.FILE.read_text(encoding="utf-8"))["talks"]
    assert {t["id"] for t in talks} == {"practice_a", "practice_b"}
    assert home_talk.start("practice_a")["turns"][0]["id"] == "a0"
