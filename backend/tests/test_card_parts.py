"""The note and the tag agree with the caption (services/card_parts.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.card_parts import note_that_agrees, tags_that_disagree  # noqa: E402

QG3 = ("Qg3+ was a big mistake. Qxf6 was better \u2014 it takes the bishop on f6, "
       "and they can't take back.")
REPLY_NOTE = {
    "narrative": "You didn't calculate the opponent's response.",
    "plan": "Before each move, look at their best reply first. There's a rook you can win back.",
    "question": "After Qg3+, what is their strongest reply?", "hint": "h"}
GENERIC = {
    "narrative": "This was a mistake \u2014 there was a stronger move available.",
    "plan": "Before each move, list 2-3 candidate moves and compare them. "
            "There's a rook you can win back.",
    "question": "Which other moves did you look at before Rd3?", "hint": "h"}


def note(caption, n, played="Qg3+", best="Qxf6"):
    return note_that_agrees(caption, n, played_san=played, best_san=best)


def test_a_missed_free_bishop_is_not_about_their_reply():
    assert note(QG3, REPLY_NOTE) is None


def test_the_fork_tag_goes_when_the_caption_names_no_fork():
    assert "missed_fork" in tags_that_disagree(QG3, "Qg3+")
    assert "simple_hang" in tags_that_disagree(QG3, "Qg3+")


def test_the_fork_tag_stays_when_the_caption_is_about_the_fork():
    said = ("You missed a fork: with Qxd4, your queen attacks their queen on d2 and attacks "
            "their bishop on f4 at once.")
    assert "missed_fork" not in tags_that_disagree(said, "Nf6")


def test_the_reply_note_stays_when_the_caption_is_about_their_reply():
    said = "Qd1+ lets Qf1 attack the queen on d1. Rxb6 was better \u2014 it wins the queen on b5."
    kept = note(said, REPLY_NOTE, "Qd1+", "Rxb6")
    assert kept["narrative"] == REPLY_NOTE["narrative"]
    assert kept["plan"] == "Before each move, look at their best reply first."
    assert "overlooked_immediate_reply" not in tags_that_disagree(said, "Qd1+")


def test_nothing_to_win_back_when_nothing_was_lost():
    kept = note("Rd3 was a mistake. Rfb3 was better \u2014 it puts both your rooks on the b-file.",
                GENERIC, "Rd3", "Rfb3")
    assert "win back" not in kept["plan"] and kept["question"] == GENERIC["question"]


def test_something_to_win_back_when_a_piece_was_lost():
    said = "Re4 lets Nxe4 win your rook on e4. Rad1 was better."
    assert note(said, GENERIC, "Re4", "Rad1") == GENERIC
    assert "simple_hang" not in tags_that_disagree(said, "Re4")


def test_a_note_about_another_loose_piece_goes():
    said = ("Rh2+ allows a free piece: your rook on h2 has nothing guarding it, and their king "
            "takes it. Qh6 was better.")
    other = {"narrative": "Good idea, but your queen on d2 is now undefended.",
             "plan": "p", "question": "What defends your queen on d2 now?", "hint": ""}
    assert note(said, other, "Rh2+", "Qh6") is None
    assert note(said.replace("h2", "d2"), other, "Rd2+", "Qh6") == other


def test_a_card_with_no_reason_is_left_alone():
    said = "Qf3 was a mistake. Qe2 was better."
    assert note(said, REPLY_NOTE, "Qf3", "Qe2") == REPLY_NOTE
    assert tags_that_disagree(said, "Qf3") == []
