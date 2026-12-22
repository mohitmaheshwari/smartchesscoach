"""The Reflect reply says why, says back what he said, and says what his answer
changed (22 Dec, Mohit: "my coach took up my reflection, but what does it do
with it?").

  a  the practice change, only when read_explanation really changed the method;
     a reload says it again
  b  the habit stays when nothing else in the reply says why
  c  the better move only with what it does, proved; never bare
  d  "I did not see my bishop could be taken" is said back with the board's pieces
"""
import asyncio
import sys
from pathlib import Path
from unittest import mock

import chess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import card_reason  # noqa: E402
from services import coaching_relationship as cr  # noqa: E402
from services import home_two_student as h2  # noqa: E402
from services import moment_reason as mr  # noqa: E402
from services.coaching_objective import METHOD_REASONS  # noqa: E402

# A board like Mohit's: Be6+ puts the bishop where the knight on d4 takes it.
FEN = "r2q1rk1/ppp1b1pp/3p1n2/4p3/3nP3/2P2N1B/PP3PPP/R1BQ1RK1 w - - 0 10"
THEM = {"from": "d4", "to": "e6", "theirs": "knight", "his": "bishop", "fen": FEN,
        "orientation": "white", "side_to_move": "black", "last_move": ["h3", "e6"]}


def _said(turns):
    return [line for t in turns if t.get("kind") == "say" for line in t.get("lines") or []]


def _one(reason=None, method=None, talked_before=None):
    return {"game_id": "g1", "ply": 19, "fen": FEN, "orientation": "white",
            "played": {"san": "Be6+", "uci": "h3e6"}, "pattern": "piece_safety",
            "reason": reason, "method": method, "talked_before": talked_before}


BARE = {"kind": "reply_wins", "said": "Bg5 was better.", "best_san": "Bg5", "best_uci": "c1g5",
        "better_words": "Bg5 was better.", "better_why": "", "line": ["Bg5"], "arrows": [],
        "habit": mr.PIECE_HABIT}
WHY = {**BARE, "better_why": "it pins the knight on f6 to their queen"}


def _missed(one):
    with mock.patch.object(h2, "taker", return_value=THEM):
        return h2._reply(one, {"turn_id": h2.ASK, "choice": "missed"})


# -- d: what he said, said back -------------------------------------------
def test_missed_is_said_back_with_the_pieces_the_board_names():
    turns = _missed(_one(BARE))
    assert _said(turns)[0] == ("You did not see that their knight could take your bishop. "
                               "That happens to all of us.")


def test_no_pieces_no_echo():
    assert h2.missed_heard({}) == h2.HEARD["missed"]


# -- c: never a bare better move -------------------------------------------
def test_better_is_never_bare():
    assert h2.better(_one(BARE)) == ""
    assert h2.better(_one(WHY)) == "Bg5 was better: it pins the knight on f6 to their queen."
    trade = {**BARE, "better_words": "Qxf2+ was better: it trades queens, and Kxf2 takes back."}
    assert h2.better(_one(trade)) == trade["better_words"]


def test_missed_with_nothing_proved_about_the_better_move_says_the_habit():
    said = _said(_missed(_one(BARE)))
    assert not any("was better" in line for line in said)
    assert h2.habit(_one(BARE)) in said


def test_missed_with_the_better_move_proved_says_it():
    said = _said(_missed(_one(WHY)))
    assert "Bg5 was better: it pins the knight on f6 to their queen." in said


def test_the_prover_can_be_asked_for_the_better_move_only():
    """only_better skips the reasons about his move and returns one about the
    better move, or None."""
    b = chess.Board(FEN)
    got = card_reason.proved_reason(FEN, "Be6+", "Bg5", ["Nxe6", "Qb3"], ["Nxf3+", "Qxf3"],
                                    only_better=True)
    assert got is None or (got.get("better") and not got.get("played"))
    assert b.is_valid()


# -- b: the habit stays when nothing else says why -------------------------
def test_training_game_keeps_the_habit_when_nothing_else_says_why():
    said = _said(_missed(_one(BARE, "training_game", 1)))
    assert h2.habit(_one(BARE)) in said
    assert said[-1] == "We have looked at this once. This time, let us try it in a game."


def test_training_game_drops_the_habit_when_the_better_move_says_why():
    said = _said(_missed(_one(WHY, "training_game", 1)))
    assert h2.habit(_one(WHY)) not in said
    assert "Bg5 was better: it pins the knight on f6 to their queen." in said


# -- a: what his answer changed, said to him --------------------------------
def test_the_practice_change_is_said_before_the_game_line():
    turns = h2.with_method_line(_missed(_one(BARE, "training_game", 1)), "did_not_see")
    said = _said(turns)
    assert said[-2:] == [METHOD_REASONS["did_not_see"],
                         "We have looked at this once. This time, let us try it in a game."]
    assert turns[-1]["text"] == "Shall we put it to work?"


def test_no_change_nothing_said():
    turns = _missed(_one(BARE))
    for method in (None, "", "clock", "explain_idea"):
        assert h2.with_method_line(turns, method) == turns


def test_said_once_even_when_applied_twice():
    turns = _missed(_one(BARE))
    twice = h2.with_method_line(h2.with_method_line(turns, "did_not_see"), "did_not_see")
    assert _said(twice).count(METHOD_REASONS["did_not_see"]) == 1


def test_a_reply_that_ends_on_a_question_says_it_before_the_question():
    with mock.patch.object(h2, "taker", return_value=THEM):
        turns = h2._reply(_one(BARE), {"turn_id": h2.ASK, "choice": "saw"})
    out = h2.with_method_line(turns, "miscalculated")
    assert out[-1]["kind"] == "ask" and out[-1]["id"] == h2.AGAIN
    assert out[-2] == {"id": "s1m", "kind": "say", "lines": [METHOD_REASONS["miscalculated"]]}


def test_a_reload_says_it_again():
    payload = {"turn_id": h2.ASK, "choice": "missed", h2.METHOD_CHANGED: "did_not_see"}
    with mock.patch.object(h2, "taker", return_value=THEM):
        assert METHOD_REASONS["did_not_see"] in _said(h2._reply(_one(BARE), payload))
        assert METHOD_REASONS["did_not_see"] not in _said(
            h2._reply(_one(BARE), {"turn_id": h2.ASK, "choice": "missed"}))


def test_no_digits_in_what_is_new():
    for line in (h2.missed_heard(THEM), *(METHOD_REASONS[m] for m in h2.SAID_METHODS)):
        assert not any(ch.isdigit() for ch in line), line


# -- a: the answer endpoint learns what changed and keeps it ----------------
class _Rows:
    def __init__(self):
        self.sets = []

    async def update_one(self, query, update, *a, **k):
        self.sets.append((query, update))


class _DB:
    def __init__(self):
        self.reflection_sessions = _Rows()


def _answered(reading):
    db = _DB()
    payload = {"conversation_id": "c1", "turn_id": h2.ASK, "choice": "missed"}
    turns = [{"id": "s1r", "kind": "say", "lines": ["x"]}]

    async def run():
        with mock.patch.object(cr, "home_move_of", return_value=("g1", 19)), \
                mock.patch.object(cr, "topic_for_move", mock.AsyncMock(return_value="piece_safety")), \
                mock.patch.object(cr, "_ensure_discovered", mock.AsyncMock()), \
                mock.patch.object(cr, "record", mock.AsyncMock()), \
                mock.patch.object(cr, "record_once", mock.AsyncMock()), \
                mock.patch("services.objective_reading.read_explanation",
                           mock.AsyncMock(return_value=reading)):
            return await cr.home_answered(db, "u1", payload, turns)
    return asyncio.run(run()), db.reflection_sessions.sets


def test_home_answered_returns_the_method_it_changed_and_keeps_it_on_the_row():
    changed, sets = _answered({"code": "did_not_see", "clock_record": None,
                               "method_changed": [{"topic_key": "piece_safety", "method": "did_not_see",
                                                   "on": "lead"}]})
    assert changed == "did_not_see"
    fields = sets[-1][1]["$set"]
    assert fields["payload.method_changed"] == "did_not_see"
    assert fields["coaching.explanation"]["code"] == "did_not_see"


def test_home_answered_says_nothing_changed_when_nothing_did():
    changed, sets = _answered({"code": "did_not_see", "clock_record": None, "method_changed": []})
    assert changed is None
    assert "payload.method_changed" not in sets[-1][1]["$set"]


# -- follow-up 1: the lesson board's note is never a bare better move -------
def test_the_lesson_board_ends_on_the_proved_why_or_the_talks_rule():
    their = "After your Be6+, their knight takes your bishop on e6."
    bare = {**BARE, "their_said": their, "said": f"{their} {mr.PIECE_HABIT}"}
    with mock.patch.object(h2, "taker", return_value=THEM):
        turns = h2._reply(_one(bare), {"turn_id": h2.ASK, "choice": "considered"})
    board = next(t for t in turns if t.get("id") == h2.LESSON)
    assert board["note"] == f"{their} {h2.habit(_one(bare))}"
    assert "was better" not in board["note"]
    # The rule is on the board, so the closing words do not say it again.
    assert h2.habit(_one(bare)) not in _said(turns)
    why = {**WHY, "their_said": their}
    with mock.patch.object(h2, "taker", return_value=THEM):
        turns = h2._reply(_one(why), {"turn_id": h2.ASK, "choice": "considered"})
    board = next(t for t in turns if t.get("id") == h2.LESSON)
    assert board["note"] == f"{their} Bg5 was better: it pins the knight on f6 to their queen."


def test_reason_for_never_ends_on_a_bare_better_move():
    from datetime import datetime, timezone
    from services import progress_two as p2
    fen = FEN
    game = {"game_id": "g1", "user_color": "white", "platform": "lichess",
            "played_at_utc": datetime(2026, 12, 22, 9, tzinfo=timezone.utc)}
    row = {"game_id": "g1", "ply": 19, "move_number": 10, "color": "white", "fen_before": fen,
           "move_uci": "h3e6", "missed_pattern": "piece_safety", "subtype": "destination_safety_exact",
           "severity": "critical", "cp_loss": 300}
    one = p2.moments_from([game], [row], most=1, order="age")[0]
    entry = {"fen_before": fen, "move": "Be6+", "best_move": "Bg5", "cp_loss": 300,
             "pv_after_played": ["Nxe6", "Qb3", "Kh8", "Qxb7"],
             "pv_after_best": ["Nxf3+", "Qxf3", "c6", "Rad1"]}
    reason = mr.reason_for(one, entry)
    assert reason and reason["their_said"]
    assert not reason["said"].endswith("Bg5 was better.")
    assert one["played_at"].startswith("2026-12-22")


# -- follow-up 2: the day in words, never a date -----------------------------
def test_the_day_is_said_in_words():
    now = "2026-12-22T18:00:00+00:00"
    assert h2.day_words("2026-12-22T09:00:00+00:00", None, now) == "today"
    assert h2.day_words("2026-12-21T09:00:00+00:00", None, now) == "yesterday"
    assert h2.day_words("2026-12-18T09:00:00+00:00", None, now) == "a few days ago"
    assert h2.day_words("2026-12-12T09:00:00+00:00", None, now) == "last week"
    assert h2.day_words("2026-11-01T09:00:00+00:00", None, now) == "a while ago"
    assert h2.day_words(None, None, now) is None
    # In his own day: 22:00 UTC on the 21st is the 22nd in India.
    assert h2.day_words("2026-12-21T22:00:00+00:00", "Asia/Kolkata", now) == "today"
    assert h2.day_words("2026-12-21T22:00:00+00:00", "Not/AZone", now) == "yesterday"


def test_the_opening_names_no_date():
    from datetime import datetime, timedelta, timezone
    played = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    line = h2.game_line({"played_at": played, "when": "22 December"})
    assert line in ("I have just been through the game you played today.",
                    "I have just been through the game you played yesterday.")
    with_me = h2.game_line({"played_at": played, "with_me": True})
    assert with_me in ("I have just been through the game you played with me today.",
                       "I have just been through the game you played with me yesterday.")
    assert not any(ch.isdigit() for ch in line)
    assert h2.game_line({"when": "22 December"}) == "I have just been through your newest game."
