"""Home 2 about the student (services/home_two_student).

What these hold: the board is the one he left behind and the move is legal on
it; the question names that move; the reply teaches a habit and then offers a
game; Progress 2 does not show the same moment or, when neither page has one,
the same stranger's talk.
"""
import asyncio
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
    assert one["when"] == "8 December"
    # Said in words from when it was played, never as a date (22 Dec).
    assert h2.turns_for(one)[0]["lines"][0] == h2.game_line(one)
    assert one["played_at"] and "December" not in h2.game_line(one)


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
    # The game it opens works on the lesson just taught.
    assert where["Play a game"] == "/play-with-coach-2?lesson=piece"
    # Said once, and only here: this page is one moment, Progress 2 is the
    # whole picture.
    assert where["See what I think of your chess"] == "/progress-2"


def test_his_own_answer_comes_back_first_in_his_own_words():
    """The page reads the student turn as the line between what has been said
    and what is still open, so a reply without one leaves the talk adrift."""
    chosen = h2.reply_turns(_newest(), "missed", "")[0]
    # The words are the button he tapped, which is built from this board.
    assert chosen["kind"] == "student" and chosen["said"] == h2._label("missed", _newest())
    assert chosen["said"].startswith("I did not see my ")
    typed = h2.reply_turns(_newest(), "", "I thought it was free")[0]
    assert typed["kind"] == "student" and typed["said"] == "I thought it was free"


def test_an_unknown_pattern_still_gets_one_true_habit():
    odd = dict(_newest(), pattern="no_such_thing", plain=False)
    # Words with nothing to check, after the one follow-up: kept, then the habit.
    turns = h2.after_the_second_question(odd, h2.FOLLOW, {"said": "I just felt like it"})
    assert h2.GENERAL_TEACH in _coach_said(turns)


def test_typed_words_are_read_not_thanked():
    """The Qd4 talk (HOME_AND_MY_COACH.md section 16): typed words got
    "Thank you" and the same advice. Words with nothing a board can check now
    get ONE follow-up question, its answers built from this board."""
    turns = h2.reply_turns(_newest(), "", "I thought the pawn was free")
    said = _coach_said(turns)
    assert h2.HEARD_TYPED not in said and h2.HEARD["plan"] not in said
    assert turns[0]["read"] == "unread"
    assert turns[-1]["id"] == h2.FOLLOW and turns[-1]["text"] == h2.FOLLOW_ASK
    assert [c for c in turns[-1]["choices"] if c["id"] != "unsure"] == \
        [c for c in h2.choices_for(_newest()) if c["id"] != "unsure"][:3]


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
def test_the_id_names_the_move_and_no_day():
    # "mine:<game_id>:<ply>", which coaching_relationship.home_move_of parses.
    got = h2.conversation_id(_newest())
    assert got == "mine:g1:7"
    assert h2.is_mine(got) and not h2.is_mine("practice_a:2026-12-10")
    from services.coaching_relationship import home_move_of
    assert home_move_of(got) == ("g1", 7)


def test_the_written_talks_are_untouched():
    """Home 2's fallback and its answers are the same file they were."""
    talks = json.loads(home_talk.FILE.read_text(encoding="utf-8"))["talks"]
    assert {t["id"] for t in talks} == {"practice_a", "practice_b"}
    assert home_talk.start("practice_a")["turns"][0]["id"] == "a0"


# -- the reply answers the student, not the question ------------------------
# A reply that is the same whatever he says reads like a form (ad, 10 Dec).
# Each of the four answers gets its own, and the two that look at the board
# fall back to the plain reply when the board cannot show what they need.
def _kinds(turns):
    return [turn["kind"] for turn in turns]


def _last_is_a_game(turns):
    play = turns[-1]
    return (play["kind"] == "ask"
            and [one["href"] for one in play["choices"]][0].startswith(
                "/play-with-coach-2"))


def test_a_plan_is_asked_about_before_it_is_corrected():
    turns = h2.reply_turns(_newest(), "plan", "")
    assert _kinds(turns) == ["student", "say", "ask"]
    assert turns[-1]["text"] == h2.WONDERED
    # Not taught yet: he has been asked something, and the coach waits.
    assert h2.TEACH["piece_safety"] not in _coach_said(turns)


def test_and_then_the_habit_comes_after_his_answer():
    assert h2.reply_turns(_newest(), "plan", "")[-1]["id"] == h2.WONDER
    turns = h2.after_the_second_question(
        _newest(), h2.WONDER, {"said": "I wanted the pawn back"})
    assert turns[0] == {"id": "s1q2w:you", "kind": "student",
                        "said": "I wanted the pawn back", "read": "unread"}
    assert h2.TEACH["piece_safety"] in _coach_said(turns)
    assert _last_is_a_game(turns)


def test_not_seeing_it_is_shown_on_the_board():
    turns = h2.reply_turns(_newest(), "missed", "")
    assert _kinds(turns) == ["student", "say", "moment", "say", "ask"]
    board = turns[2]
    assert board["arrows"] == [["c6", "e5", "red"]]
    assert board["note"] == "Their knight on c6 can take it."
    # The arrow is a real capture in the position the board is showing.
    position = chess.Board(board["fen"])
    assert chess.Move.from_uci("c6e5") in position.legal_moves
    assert h2.TEACH["piece_safety"] in _coach_said(turns)
    assert _last_is_a_game(turns)


def test_not_sure_is_a_question_about_that_board():
    turns = h2.reply_turns(_newest(), "unsure", "")
    assert _kinds(turns) == ["student", "say", "moment", "ask"]
    board, ask = turns[2], turns[3]
    assert board["input"] == "move" and board["side_to_move"] == "black"
    assert "arrows" not in board          # it is his to find, not ours to draw
    assert ask["input"] == "move" and ask["text"] == h2.SHOW_ME
    assert h2.TEACH["piece_safety"] not in _coach_said(turns)


def test_the_piece_he_finds_is_judged_on_the_board():
    right = h2.after_the_second_question(
        _newest(), h2.BOARD_ASK, {"move": "c6e5", "move_san": "Nxe5"})
    assert "Yes, their knight can take it." in _coach_said(right)
    assert right[0]["said"] == "Nxe5"
    wrong = h2.after_the_second_question(
        _newest(), h2.BOARD_ASK, {"move": "d8h4", "move_san": "Qh4"})
    assert "Not that one. It is their knight on c6." in _coach_said(wrong)
    for turns in (right, wrong):
        assert h2.TEACH["piece_safety"] in _coach_said(turns)
        assert _last_is_a_game(turns)


def test_the_piece_he_found_stays_taken():
    """Right: the capture stays on the board while the coach says so. Wrong:
    nothing is sent, so the board springs back to the position he must look
    at again (ad, 10 Dec)."""
    right = h2.after_the_second_question(
        _newest(), h2.BOARD_ASK, {"move": "c6e5", "move_san": "Nxe5"})
    boards = [t for t in right if t["kind"] == "moment"]
    assert len(boards) == 1 and boards[0]["replaces"] == "s1"
    after = chess.Board(boards[0]["fen"])
    # His knight is gone and theirs is standing on the square.
    assert after.piece_at(chess.E5) == chess.Piece(chess.KNIGHT, chess.BLACK)
    assert boards[0]["last_move"] == ["c6", "e5"]
    # It comes before the coach speaks, and the board is still his way round.
    assert right.index(boards[0]) < next(
        i for i, t in enumerate(right) if t["kind"] == "say")
    assert boards[0]["orientation"] == "white"

    wrong = h2.after_the_second_question(
        _newest(), h2.BOARD_ASK, {"move": "d8h4", "move_san": "Qh4"})
    assert [t for t in wrong if t["kind"] == "moment"] == []


def test_a_capture_the_board_refuses_leaves_it_alone():
    assert h2.taken_board(_newest(), {"from": "a1", "to": "a8"}) is None
    assert h2.taken_board(SAFE_ONE, {"from": "c6", "to": "e5"}) is None


def test_the_second_board_redraws_the_first_one():
    """Two boards never sit side by side, so the second one names the first
    (HomeConversation.jsx's own rule; ad chose this way on 10 Dec)."""
    for choice in ("missed", "unsure"):
        boards = [t for t in h2.reply_turns(_newest(), choice, "")
                  if t["kind"] == "moment"]
        assert len(boards) == 1
        assert boards[0]["replaces"] == "s1"
    # And the board it names is the one the talk opened with.
    assert h2.turns_for(_newest())[1]["id"] == "s1"


# -- more than one of their pieces can take it -----------------------------
# 1.e4 e5 2.Nf3 Nc6 3.Bc4 d6, and Nxe5 can be answered by the pawn OR the
# knight. Neither is "not that one" (ad, 10 Dec).
TWO = chess.Board()
for _san in ("e4", "e5", "Nf3", "Nc6", "Bc4", "d6"):
    TWO.push_san(_san)
TWO_ONE = {"fen": TWO.fen(), "played": {"uci": "f3e5", "san": "Nxe5"},
           "orientation": "white", "note": p2.GENERAL, "plain": False,
           "pattern": "piece_safety"}


def test_every_piece_that_wins_it_is_an_answer():
    hits = h2.winners(TWO_ONE)
    assert [one["from"] for one in hits] == ["d6", "c6"]   # cheapest first
    # The coach names the pawn, and still calls the knight right.
    assert h2.taker(TWO_ONE)["from"] == "d6"
    said = _coach_said(h2.after_the_second_question(
        TWO_ONE, h2.BOARD_ASK, {"move": "c6e5", "move_san": "Nxe5"}))
    assert "Yes, their knight can take it." in said
    assert "Not that one" not in said


# A knight on e5 guarded by the f4 pawn: the d6 pawn wins it, the rook on e8
# only loses by taking it.
COSTLY = {"fen": "4r1k1/pppq1ppp/3p4/8/5P2/5N2/PPPPQ1PP/R1B1K2R w - - 0 1",
          "played": {"uci": "f3e5", "san": "Ne5"},
          "orientation": "white", "note": p2.GENERAL, "plain": False,
          "pattern": "piece_safety"}


def test_a_piece_that_loses_by_taking_is_not_an_answer():
    # Both of them reach it; only one of them wins it.
    after = chess.Board(COSTLY["fen"])
    after.push_uci("f3e5")
    assert {chess.square_name(s) for s in after.attackers(chess.BLACK, chess.E5)} == {"d6", "e8"}
    assert [one["from"] for one in h2.winners(COSTLY)] == ["d6"]
    said = _coach_said(h2.after_the_second_question(
        COSTLY, h2.BOARD_ASK, {"move": "e8e5", "move_san": "Rxe5"}))
    assert "Not that one. It is their pawn on d6." in said


def test_a_move_on_the_board_reaches_the_coach():
    """A move arrives under the BOARD's id, because that is what he moved on.
    The question beside it only holds the words, so keying the reply to the
    question's id ended the talk the moment he found the piece."""
    board = h2.reply_turns(_newest(), "unsure", "")[2]
    assert board["id"] == h2.BOARD and board["input"] == "move"

    async def _one_moment(*_a, **_k):
        return [_newest()]

    was = p2.read_moments
    p2.read_moments = _one_moment
    try:
        said = asyncio.run(h2.answer(None, "u1", {
            "conversation_id": h2.conversation_id(_newest()),
            "turn_id": board["id"], "move": "c6e5", "move_san": "Nxe5"}))
    finally:
        p2.read_moments = was
    assert said["turns"], "a move on the board must be answered"
    assert "Yes, their knight can take it." in _coach_said(said["turns"])


def test_the_words_beside_the_tap_say_whose_piece_to_play():
    # "Play it on the board" never said the piece was theirs (ad, 10 Dec).
    ask = h2.reply_turns(_newest(), "unsure", "")[3]
    assert ask["move_prompt"] == "Show me: play their move on the board."
    assert "their" in ask["move_prompt"]


def test_his_own_words_get_one_follow_up_then_are_kept():
    """Coordinator, 14 Dec: one follow-up in words; if that still names
    nothing checkable, accept it and move on -- never a third question."""
    turns = h2.reply_turns(_newest(), "", "I thought it was free")
    assert _kinds(turns) == ["student", "ask"] and turns[-1]["id"] == h2.FOLLOW
    end = h2.after_the_second_question(_newest(), h2.FOLLOW, {"said": "I just thought so"})
    assert h2.KEPT in _coach_said(end)
    assert h2.TEACH["piece_safety"] in _coach_said(end)
    assert _last_is_a_game(end)


# -- what the board will not show, the coach does not say -------------------
# 1.e4 e5 2.Nf3 Nc6 3.Bc4 Bc5 4.d3 d6 5.Nc3 -- Nd5 is met by nothing.
SAFE = chess.Board()
for _san in ("e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "d3", "d6"):
    SAFE.push_san(_san)
SAFE_ONE = {"fen": SAFE.fen(), "played": {"uci": "b1c3", "san": "Nc3"},
            "orientation": "white", "note": p2.GENERAL, "plain": False,
            "pattern": "piece_safety"}


def test_a_piece_nobody_attacks_has_no_taker():
    assert h2.taker(SAFE_ONE) is None


def test_the_two_board_replies_fall_back_when_there_is_no_taker():
    for choice in ("missed", "unsure"):
        turns = h2.reply_turns(SAFE_ONE, choice, "")
        assert _kinds(turns) == ["student", "say", "ask"], choice
        assert h2.TEACH["piece_safety"] in _coach_said(turns), choice
        assert _last_is_a_game(turns), choice


def test_a_defended_piece_is_not_called_takeable():
    """Taking it would be a trade, and `is_hanging` says so. The coach keeps
    the plain reply rather than pointing at an even exchange."""
    board = chess.Board()
    for san in ("d4", "d5", "Nf3", "Nc6", "Bf4", "Bf5"):
        board.push_san(san)
    # Ne5 is attacked by the knight on c6 and defended by the pawn on d4.
    traded = {"fen": board.fen(), "played": {"uci": "f3e5", "san": "Ne5"},
              "orientation": "white", "note": p2.GENERAL, "plain": False,
              "pattern": "piece_safety"}
    assert h2.taker(traded) is None


def test_the_cheapest_taker_is_the_one_named_and_never_the_king():
    one = _newest()
    them = h2.taker(one)
    assert them["from"] == "c6" and them["theirs"] == "knight"
    assert h2.WORTH[chess.KING] > h2.WORTH[chess.QUEEN]


def test_a_second_answer_to_a_question_that_was_not_asked_ends_the_talk():
    assert h2.after_the_second_question(_newest(), "s9", {"said": "hello"}) is None
    assert h2.after_the_second_question(_newest(), h2.AGAIN, {"said": " "}) is None


# -- a move that allowed mate is talked about as a mate (Mohit, 13 Dec) -------
# 21.Rxf7 left the e-file open and ...Re1 is mate; f7 cannot be taken at all.
RXF7_BEFORE = "r3r1k1/1p2Rpbp/p1q2np1/3p2N1/P5b1/2P5/1PQ2PPP/RNB3K1 w - - 0 1"
RXF7_ROW = dict(ROW, fen_before=RXF7_BEFORE, move_uci="e7f7", ply=41, move_number=21)


def _rxf7():
    return p2.moments_from([GAME], [RXF7_ROW], most=1, order="age")[0]


def test_rxf7_opens_on_the_mate_and_asks_about_the_e_file():
    turns = h2.turns_for(_rxf7())
    assert turns[1]["note"] == ("Here they can mate you on your back rank with Re1: "
                                "your own pawns box your king in.")
    assert turns[2]["text"] == ("When you played Rxf7, did you look at what Black "
                                "could do on the e-file?")
    assert "could be taken" not in json.dumps(turns)


def test_rxf7_names_no_taker_and_teaches_checks():
    one = _rxf7()
    assert h2.taker(one) is None and h2.winners(one) == []
    assert h2.habit(one) == h2.BACK_RANK_TEACH
    assert "can anything take it" not in h2.habit(one)


def test_not_seeing_the_mate_is_shown_with_its_arrow():
    turns = h2.reply_turns(_rxf7(), "missed", "")
    assert _kinds(turns) == ["student", "say", "moment", "say", "ask"]
    board = turns[2]
    assert board["arrows"] == [["e8", "e1", "red"]]
    assert board["note"] == "Re1 is checkmate."
    position = chess.Board(board["fen"])
    position.push_uci("e8e1")
    assert position.is_checkmate()
    assert h2.BACK_RANK_TEACH in _coach_said(turns)
    assert _last_is_a_game(turns)
    assert "could be taken" not in json.dumps(turns)


def test_not_sure_about_the_mate_asks_him_to_find_it_and_judges_it_on_the_board():
    one = _rxf7()
    turns = h2.reply_turns(one, "unsure", "")
    assert _kinds(turns) == ["student", "say", "moment", "ask"]
    assert turns[2]["input"] == "move" and turns[2]["side_to_move"] == "black"
    assert turns[2]["arrows"] == []
    assert turns[3]["text"] == h2.SHOW_MATE
    right = h2.after_the_second_question(one, h2.BOARD_ASK, {"move": "e8e1", "move_san": "Re1#"})
    assert "Yes, that is checkmate." in _coach_said(right)
    assert right[1]["kind"] == "moment" and right[1]["last_move"] == ["e8", "e1"]
    wrong = h2.after_the_second_question(one, h2.BOARD_ASK, {"move": "c6c2", "move_san": "Qxc2"})
    assert "Not that one. It is Re1." in _coach_said(wrong)
    for said in (right, wrong):
        assert _last_is_a_game(said)


def test_a_move_with_no_mate_keeps_the_open_question():
    assert h2.turns_for(_newest())[2]["text"] == "When you played Nxe5, what were you looking at?"
    assert _newest()["mate"] is None


# -- after a reload ----------------------------------------------------------
class _Cursor:
    def __init__(self, rows):
        self._rows = rows

    def sort(self, *_a, **_k):
        return self

    async def to_list(self, length=None):
        return list(self._rows)


class _Reflections:
    def __init__(self):
        self.rows = {}

    async def update_one(self, query, update, upsert=False):
        row = self.rows.setdefault(query["reflection_id"], {})
        if not row:
            row.update(update.get("$setOnInsert") or {})
        row.update(update["$set"])

    def find(self, query, *_a, **_k):
        rows = [r for r in self.rows.values()
                if all(r.get(k) == v for k, v in query.items())]
        return _Cursor(sorted(rows, key=lambda r: r["created_at"]))


class _Db:
    def __init__(self):
        self.reflection_sessions = _Reflections()


def test_after_a_reload_the_talk_carries_on_from_his_answer():
    """Tester, 14 Dec: Home 2 asked the same question again after a reload,
    as if he had never answered."""
    db = _Db()

    async def _one_moment(*_a, **_k):
        return [_newest()]

    from services import coaching_relationship as cr

    async def _next(*_a, **_k):
        return {"pick": "objective_moment", "moment": _newest(), "topic": {"key": "piece_safety"}}

    was_read, was_next = p2.read_moments, cr.next_conversation
    p2.read_moments, cr.next_conversation = _one_moment, _next
    try:
        first = asyncio.run(h2.talk(db, "u1"))
        assert not any(t["kind"] == "student" for t in first["turns"])
        reply = asyncio.run(h2.answer(db, "u1", {
            "conversation_id": first["id"], "turn_id": h2.ASK, "choice": "missed"}))
        again = asyncio.run(h2.talk(db, "u1"))
    finally:
        p2.read_moments, cr.next_conversation = was_read, was_next
    assert again["id"] == first["id"]
    assert again["turns"] == first["turns"] + reply["turns"]
    assert [t["said"] for t in again["turns"] if t["kind"] == "student"] == [h2._label("missed", _newest())]
    kept = list(db.reflection_sessions.rows.values())
    assert len(kept) == 1 and kept[0]["surface"] == "home_2"
    assert kept[0]["coaching"]["input_mode"] == "tapped"


def test_answering_the_same_question_twice_keeps_one_answer():
    db = _Db()

    async def _one_moment(*_a, **_k):
        return [_newest()]

    was = p2.read_moments
    p2.read_moments = _one_moment
    try:
        cid = h2.conversation_id(_newest())
        for _ in range(2):
            asyncio.run(h2.answer(db, "u1", {"conversation_id": cid,
                                              "turn_id": h2.ASK, "said": "I was attacking"}))
    finally:
        p2.read_moments = was
    assert len(db.reflection_sessions.rows) == 1


# -- the moment comes from the coach-memory read (next_conversation) -------
def _talk_with(nxt, moments=None):
    from services import coaching_relationship as cr

    async def _next(*_a, **_k):
        return nxt

    async def _read(*_a, **_k):
        return list(moments or [])

    was_read, was_next = p2.read_moments, cr.next_conversation
    p2.read_moments, cr.next_conversation = _read, _next
    try:
        return asyncio.run(h2.talk(_Db(), "u1"))
    finally:
        p2.read_moments, cr.next_conversation = was_read, was_next


def test_the_talk_is_about_the_move_the_read_picked():
    got = _talk_with({"pick": "objective_moment", "moment": _newest(), "topic": {"key": "piece_safety"}})
    assert got["id"] == "mine:g1:7"
    assert got["topic_key"] == "piece_safety" and got["pick"] == "objective_moment"


def test_an_unfinished_talk_is_found_again_by_its_move():
    one = _newest()
    got = _talk_with({"pick": "unfinished", "moment": {"game_id": "g1", "ply": 7}}, [one])
    assert got["id"] == "mine:g1:7" and got["turns"][1]["fen"]


def test_no_moment_means_no_talk_and_none_is_made_up():
    for pick in ("look_back", "teach_new", "practice_waiting"):
        assert _talk_with({"pick": pick, "moment": None}, [_newest()]) is None


def test_a_good_decision_talks_about_the_good_move_itself():
    # The praise talk (coordinator, 14 Dec): no longer the miss after it.
    good = {"praise": True, "kind": "punished_opponent_blunder", "topic_key": "missed_tactic",
            "game_id": "g9", "ply": 35,
            "fen": "1rbq1rk1/p2p1pbp/2nQ2p1/1pP1P1B1/3P4/8/PP3PPP/R3K2R w KQ - 3 18",
            "played": {"uci": "g5d8", "san": "Bxd8"}, "orientation": "white",
            "why": "They left their queen on d8 where it could be won, and you took it with Bxd8.",
            "habit": "Before each move, look at every capture you have, and see which one leaves you ahead."}
    got = _talk_with({"pick": "good_decision", "moment": good, "also": _newest(),
                      "topic": {"key": "missed_tactic"}})
    assert got["id"] == "mine:g9:35" and got["pick"] == "good_decision"
    assert good["why"] in str(got["turns"]) and got["lesson"] == "The captures you have"


# -- a day with no move to talk about names today's step (day_talk) --------
STEPS = [
    {"slot": "fix", "title": "Find the better move in one of your games.", "url": "/game/g1?move=24"},
    {"slot": "new", "title": "Fork", "url": "/training/theme/theme-fork?count=6&from=today"},
    {"slot": "look_back", "title": "Pins", "url": "/training/theme/theme-pin?from=today"},
    {"slot": "play", "title": "Play a game against your coach.", "url": "/play-with-coach"},
]


def _said_and_button(talk):
    line = talk["turns"][0]["lines"][0]
    go = next((t for t in talk["turns"] if t.get("input") == "go"), None)
    return line, (go["choices"][0] if go else None)


def test_teach_new_names_the_new_idea_and_leads_to_it():
    talk = h2.day_talk({"pick": "teach_new", "evidence": {"new_games": 3}}, STEPS)
    line, button = _said_and_button(talk)
    assert line == "Today I would like to show you something new: Fork."
    assert button == {"id": "go", "label": "Start", "href": STEPS[1]["url"]}
    assert talk["slot"] == "new" and not talk["mine"]


def test_look_back_names_the_step():
    line, button = _said_and_button(h2.day_talk({"pick": "look_back", "topic_key": "pin"}, STEPS))
    assert line == "Today, let us look back at Pins, to check it has stuck."
    assert button["href"] == STEPS[2]["url"]


def test_waiting_practice_leads_to_its_lesson_game():
    line, button = _said_and_button(h2.day_talk({"pick": "practice_waiting", "topic_key": "piece_safety"}, STEPS))
    assert line == "Your practice game on keeping each piece safe where it lands is still waiting for you."
    assert button["href"] == "/play-with-coach-2?lesson=piece"


def test_games_still_being_read_claim_nothing_about_them():
    talk = h2.day_talk({"pick": "teach_new", "evidence": {"still_being_read": 2, "new_games": 0}}, STEPS)
    line, button = _said_and_button(talk)
    assert line.startswith("I am still reading your games. I will tell you what I see")
    assert "Fork" in line and button["href"] == STEPS[1]["url"]
    alone = h2.day_talk({"pick": "teach_new", "evidence": {"still_being_read": 2}}, [])
    assert _said_and_button(alone)[1] is None


def test_no_step_means_no_line_about_nothing():
    assert h2.day_talk({"pick": "teach_new", "evidence": {"new_games": 3}}, []) is None


def test_a_page_with_steps_gets_the_pick_back_when_there_is_no_move():
    got = _talk_with({"pick": "teach_new", "moment": {}, "topic": None,
                      "evidence": {"new_games": 3}})
    assert got is None                                   # Home 2: unchanged

    from services import coaching_relationship as cr
    seen = {}

    async def _next(*_a, **k):
        seen.update(k)
        return {"pick": "teach_new", "moment": {}, "topic": None, "evidence": {"new_games": 3}}

    was = cr.next_conversation
    cr.next_conversation = _next
    try:
        day = asyncio.run(h2.talk(_Db(), "u1", write=False, with_day=True))
    finally:
        cr.next_conversation = was
    assert day == {"day": True, "pick": "teach_new", "topic_key": None, "evidence": {"new_games": 3}}
    assert seen.get("write") is False                    # view-as writes nothing


def test_follow_up_applied_talks_about_the_miss():
    got = _talk_with({"pick": "follow_up_applied",
                      "moment": {"game_id": "g9", "ply": 3, "outcome": "handled"},
                      "also": _newest()})
    assert got["id"] == "mine:g1:7"


def test_where_the_step_is_already_a_card_the_line_has_no_button():
    talk = h2.day_talk({"pick": "teach_new", "evidence": {"new_games": 3}}, STEPS, with_button=False)
    assert talk["turns"] == [{"id": "d0", "kind": "say",
                              "lines": ["Today I would like to show you something new: Fork."]}]
