"""Every probe question can be answered, and its stored answer is true on
the board (coordinator, 17 Dec).

S11's Develop row served "You played Qxg2#. What is the opponent's strongest
reply?": the position is checkmate, there is no legal reply, and the page did
not offer "no reply" for this task, so 2 of his 5 questions had no answer he
could give. Those 20 items are the CG-15-06 row's controls; without them the
row abstains for everyone (detector_probe: MIN_CONTROLS_FOR_TRAIT), so they
were repaired, not dropped: "no reply" is offered on opponent_reply items, and
the prompt no longer gives it away with "#". Before the repair, 20 of the 300
items failed this test (none_answer_not_offered); after it, none.
"""
import chess
import pytest

from services.detector_probe import _move_matches, load_item_bank, public_item

BANK = load_item_bank()
MOVE_TASKS = ("board_move", "opponent_reply", "move_and_reason")


def test_the_bank_is_all_there():
    assert len(BANK) == 360


@pytest.mark.parametrize("item_id", sorted(BANK))
def test_each_question_is_answerable_and_its_answer_is_true(item_id):
    item = BANK[item_id]
    board = chess.Board(item.fen)
    assert board.is_valid(), "illegal position"
    legal = list(board.legal_moves)
    offered = public_item(item)
    if item.answer_is_none:
        # The answer "none" must be one the page offers.
        assert offered["may_answer_none"], "'none' is the answer but is not offered"
        if item.task in MOVE_TASKS:
            # ...and true: no legal move at all (mate or stalemate).
            assert not legal, "'none' is the answer but a legal move exists"
    elif item.task in MOVE_TASKS:
        assert legal, "a move is asked for but there is no legal move"
        assert item.accept, "no stored answer"
        for answer in item.accept:
            assert _move_matches(item.fen, answer, [answer]), f"stored answer {answer} is not legal"
    # The prompt never states the answer: "#" said "there is no reply".
    assert "#" not in item.prompt


def test_every_opponent_reply_question_offers_no_reply_so_it_is_not_a_clue():
    replies = [i for i in BANK.values() if i.task == "opponent_reply"]
    assert replies and all(public_item(i)["may_answer_none"] for i in replies)
    assert sum(i.answer_is_none for i in replies) == 40       # the row's controls stay
