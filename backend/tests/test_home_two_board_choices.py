"""The first question's answers are built from the board (sections 22 and 23).

Every answer offered must rest on something the position shows. When the
board proves nothing, the three plain answers stay.
"""
import chess

from services import home_two_student as hts


def _one(moves_before, uci, **extra):
    board = chess.Board()
    for san in moves_before:
        board.push_san(san)
    move = chess.Move.from_uci(uci)
    one = {"fen": board.fen(), "played": {"uci": uci, "san": board.san(move)},
           "game_id": "g1", "ply": len(moves_before) + 1, "orientation": "white"}
    one.update(extra)
    return one


# 3.Nxe5 takes a pawn and is taken back by the knight on c6.
NXE5 = _one(["e4", "e5", "Nf3", "Nc6"], "f3e5")
# 3.Bxf7+ takes a pawn with check; the king takes it back.
BXF7 = _one(["e4", "e5", "Bc4", "Nc6"], "c4f7")
# Nf3 attacks a queen on h4 that it did not attack from g1.
NF3 = _one(["e4", "e5", "Nc3", "Qh4"], "g1f3")
# 3.d3: nothing taken, no check, nothing attacked, nothing brought out.
D3 = _one(["e4", "e5", "Nf3", "Nc6"], "d2d3")
# 1...d5 attacks the loose pawn on e4. 2.a3 ignores it, 2.e5 moves it,
# 2.Nc3 protects it (and brings the knight out).
A3 = _one(["e4", "d5"], "a2a3")
E5 = _one(["e4", "d5"], "e4e5")
NC3 = _one(["e4", "d5"], "b1c3")


def _ids(one):
    return [c["id"] for c in hts.choices_for(one)]


def test_a_capture_and_the_loose_piece_are_both_offered():
    choices = hts.choices_for(NXE5)
    assert [c["label"] for c in choices] == [
        "I was taking their pawn",
        "I did not see my knight could be taken",
        "I saw it could be taken, but went ahead",
        "I am not sure",
    ]


def test_a_capture_with_check_gives_both_reasons():
    assert _ids(BXF7) == ["aim_take", "missed", "aim_check", "unsure"]
    assert "I did not see my bishop could be taken" in [c["label"] for c in hts.choices_for(BXF7)]


def test_a_new_attack_on_a_bigger_piece_is_offered():
    labels = [c["label"] for c in hts.choices_for(NF3)]
    # Nothing of his is loose, so nothing about being taken is offered.
    assert labels == ["I wanted to attack their queen on h4", "I was bringing my knight out", "I am not sure"]


def test_taking_the_attacker_is_said_as_that_not_as_protecting():
    # Demo game, 4...Nxe5: the pawn on e5 attacked the knight on f6.
    one = {"fen": "r1bqkb1r/pp1ppppp/2n2n2/2p1P3/8/2N2N2/PPPP1PPP/R1BQKB1R b KQkq - 0 4",
           "played": {"uci": "c6e5", "san": "Nxe5"}, "orientation": "black"}
    labels = [c["label"] for c in hts.choices_for(one)]
    assert labels[0] == "I was taking the pawn that attacked my knight"
    assert not any("protecting" in x for x in labels)


def test_their_threat_ignored_moved_away_or_protected():
    assert [c["label"] for c in hts.choices_for(A3)][:1] == ["I did not see their pawn was attacking my pawn"]
    assert _ids(E5)[0] == "aim_escape"
    assert [c["label"] for c in hts.choices_for(NC3)][:2] == [
        "I was protecting my pawn on e4", "I was bringing my knight out"]


def test_the_ignored_threat_is_shown_on_the_board():
    turns = hts.reply_turns(A3, "missed_threat", "")
    board = next(t for t in turns if t.get("id") == hts.BOARD)
    assert board["arrows"] == [["d5", "e4", "red"]]
    assert board["note"] == "Their pawn on d5 can take your pawn."


def test_the_better_move_he_may_have_weighed_is_offered_only_when_proved():
    # The shape moment_reason.reason_for returns when the prover stands behind it.
    proved = dict(D3, reason={"kind": "better", "said": "Nc3 was better.", "best_san": "Nc3",
                              "best_uci": "b1c3", "line": ["Nc3"], "arrows": [], "habit": ""})
    labels = [c["label"] for c in hts.choices_for(proved)]
    assert labels[0] == "I thought about Nc3, but chose d3"
    turns = hts.reply_turns(proved, "considered", "")
    assert "Then you were close. Nc3 was the one to choose." in str(turns)


def test_nothing_proved_keeps_the_plain_answers(caplog):
    import logging
    with caplog.at_level(logging.INFO):
        assert hts.choices_for(D3) == [dict(c) for c in hts.CHOICES]
    assert "plain set used" in caplog.text


def test_not_sure_is_always_offered():
    for one in (NXE5, BXF7, NF3, D3, A3, E5, NC3):
        assert _ids(one)[-1] == "unsure"


def test_the_question_carries_the_board_answers():
    ask = next(t for t in hts.turns_for(NXE5) if t["id"] == hts.ASK)
    assert ask["choices"] == hts.choices_for(NXE5)


def test_an_aim_is_heard_then_the_taker_is_shown():
    turns = hts.reply_turns(NXE5, "aim_take", "")
    assert turns[0]["said"] == "I was taking their pawn"
    assert turns[1]["lines"][0] == "Taking their pawn was a fair thing to want."
    board = next(t for t in turns if t.get("id") == hts.BOARD)
    assert board["arrows"] == [["c6", "e5", "red"]]
    assert turns[-1]["id"] == hts.PLAY


def test_saw_it_asks_what_he_expected():
    turns = hts.reply_turns(NXE5, "saw", "")
    assert turns[-1]["id"] == hts.AGAIN
    assert turns[-1]["text"] == "What did you expect after their knight took it?"
    # The typed answer then ends the talk at a game, as the plan answer does.
    end = hts.after_the_second_question(NXE5, hts.AGAIN, {"said": "I thought Qe2 won it back"})
    assert end[-1]["id"] == hts.PLAY


def test_different_answers_get_different_replies():
    replies = {c: str(hts.reply_turns(NXE5, c, "")) for c in _ids(NXE5)}
    assert len(set(replies.values())) == len(replies)


def test_an_aim_the_board_does_not_show_is_not_taken():
    # A forged choice id falls through to the plain reply, not the aim reply.
    turns = hts.reply_turns(D3, "aim_take", "")
    assert not any("fair thing to want" in str(t) for t in turns)


def test_the_saved_answer_reads_back_as_its_label():
    assert hts._label("aim_take", NXE5) == "I was taking their pawn"
    assert hts._label("unsure") == "I am not sure"


# 19.Nd6 left the pawn on g2 to the knight on h4.
ND6 = {"fen": "k2r3r/p4ppp/8/1N1p1b2/1Q1P3n/4B3/PPP2PPP/2KR3R w - - 3 19",
       "played": {"uci": "b5d6", "san": "Nd6"}, "orientation": "white"}


def test_not_sure_asks_about_their_earlier_threat_on_the_board():
    turns = hts.reply_turns(ND6, "unsure", "")
    board = next(t for t in turns if t.get("id") == hts.BOARD)
    assert board["input"] == "move" and board["side_to_move"] == "black"
    assert board["note"] == "Your pawn is on g2."
    assert turns[-1]["id"] == hts.BOARD_ASK


def test_finding_their_piece_on_the_board_is_judged_for_that_threat():
    right = hts.after_the_second_question(ND6, hts.BOARD_ASK, {"move": "h4g2", "move_san": "Nxg2"})
    assert "Yes, their knight can take it." in str(right)
    assert any(t.get("id") == hts.TAKEN for t in right)
    wrong = hts.after_the_second_question(ND6, hts.BOARD_ASK, {"move": "f5e4", "move_san": "Be4"})
    assert "Not that one. It is their knight on h4." in str(wrong)


def test_their_knight_on_the_pawn_is_named_when_the_bishop_wanders_off():
    # 1.e4 e5 2.Bc4 Nf6 3.Bb5: the knight on f6 attacks the loose pawn on e4.
    one = _one(["e4", "e5", "Bc4", "Nf6"], "c4b5")
    assert "I did not see their knight was attacking my pawn" in [c["label"] for c in hts.choices_for(one)]


def test_the_reply_gives_one_rule_the_one_the_board_proves():
    # Tester, 14 Dec: the reply said "look at what their last move went after"
    # and "can anything take it where it is going?" together, about a piece he
    # had not moved. The card's reason may still name the moved-piece habit.
    from services import moment_reason as mr

    one = dict(A3, pattern="piece_safety", reason={"kind": "better", "said": "Nc3 was better.", "best_san": "Nc3",
                                                   "best_uci": "b1c3", "line": ["Nc3"], "arrows": [],
                                                   "habit": mr.PIECE_HABIT})
    words = str(hts.reply_turns(one, "missed_threat", ""))
    assert hts.TEACH["opponent_threats"] in words
    assert "where it is going" not in words and "went after" not in words
    # The game it opens works on the same thing.
    assert hts.lesson_key(one) == "opponent_threats"
    # His own moved piece left loose keeps the habit about that piece.
    assert hts.habit(dict(NXE5, pattern="piece_safety")) == hts.TEACH["piece_safety"]
