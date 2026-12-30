"""The coach may say anything true, and nothing else.

2026-12-08. These tests protect the three properties that make it safe to let a
model be the coach rather than the copywriter:

  1. Every sentence a student would see is checked on the board, questions
     included, and a claim that fails twice is withheld rather than softened.
  2. The coach may only name moves that were actually evaluated at this moment.
  3. Silence is reachable, and the product's conversation budget is not the
     model's to overrule.

No network and no engine: the model and the engine are both injected.

Run: python3 -m pytest backend/tests/test_coaching_conversation.py
"""
import asyncio
import json
import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.coaching_conversation import (  # noqa: E402
    ActKind,
    CoachAct,
    GameConversationState,
    InputMode,
    StudentContext,
    StudentReply,
    decide_coaching_act,
    describe_facts,
    parse_act_payload,
    respond_to_reply,
    verified_move_vocabulary,
    verify_act_text,
)
from services.coaching_moment_facts import build_moment_facts  # noqa: E402

MISTAKE_FEN = "r1b2rk1/ppp1n3/4p1p1/5nQR/2B1q3/2P5/PBPP1PP1/2KR4 w - - 1 17"
QUIET_FEN = "r2q1rk1/1pp2pp1/p1p1b2p/2b5/6n1/2NP2B1/PPP2PPP/R2QKB1R w KQ - 0 11"


class FakeEngine:
    def __init__(self, rows, fallback_cp=None):
        self._rows = rows
        self._fallback_cp = fallback_cp

    def get_candidate_lines(self, board, num=8, depth=18, pv_length=8):
        return list(self._rows)

    @property
    def engine(self):
        outer = self

        class _Raw:
            def analyse(self, board, limit, **kw):
                if outer._fallback_cp is None:
                    raise RuntimeError("unscored")
                return {"score": chess.engine.PovScore(
                    chess.engine.Cp(outer._fallback_cp), board.turn)}

        return _Raw()


def mistake_facts():
    return build_moment_facts(
        fen_before=MISTAKE_FEN, played_san="Rh8+", move_number=17,
        stored={"cp_loss": 807, "evaluation": "blunder", "best_move": "Bd3",
                "threat": "Kxh8"},
        engine=FakeEngine([
            {"move_san": "Bd3", "move_uci": "c4d3", "eval_cp": 912,
             "line_san": ["Bd3", "Qc6", "Rdh1"]},
            {"move_san": "Bb5", "move_uci": "c4b5", "eval_cp": 681,
             "line_san": ["Bb5", "Ng7"]},
        ], fallback_cp=317))


def quiet_facts():
    return build_moment_facts(
        fen_before=QUIET_FEN, played_san="Be2", move_number=11,
        stored={"cp_loss": 13, "evaluation": "good"},
        engine=FakeEngine([
            {"move_san": "h3", "move_uci": "h2h3", "eval_cp": -13, "line_san": ["h3"]},
            {"move_san": "Be2", "move_uci": "f1e2", "eval_cp": -17, "line_san": ["Be2"]},
            {"move_san": "Qd2", "move_uci": "d1d2", "eval_cp": -20, "line_san": ["Qd2"]},
        ]))


def scripted(*answers):
    """A model that returns each answer in turn, and records the prompts."""
    state = {"i": 0, "prompts": []}

    def call(system, user, model=None, max_tokens=None):
        async def _run():
            state["prompts"].append(user)
            index = min(state["i"], len(answers) - 1)
            state["i"] += 1
            payload = answers[index]
            return payload if isinstance(payload, str) else json.dumps(payload)

        return _run()

    call.state = state
    return call


def act(**kw):
    base = {"kind": "ask", "text": "x", "input_mode": "text", "options": [],
            "if_skipped": "", "focus_san": "Rh8+", "rationale": "r", "remember": {}}
    base.update(kw)
    return base


# ---------------------------------------------------------------- facts in words

def test_the_coach_is_told_the_reply_is_not_forced():
    body = describe_facts(mistake_facts())
    assert "3 legal" in body and "NOT forced" in body
    assert "Kf7" in body and "Kg7" in body and "Kxh8" in body


def test_the_coach_is_told_why_the_best_move_looks_wrong():
    """Bd3 is attacked by the queen on e4 and defended by the c2 PAWN.

    So Qxd3 is answered by cxd3 and taking the bishop costs Black the queen.
    Bd3 is an offer, not a giveaway, and the scope document's first prose said
    the opposite. Verified on the board 2026-12-08.
    """
    body = describe_facts(mistake_facts())
    assert "Qxd3" in body, body
    assert "appears to win the piece" in body
    assert "loses material once it is taken back" in body
    # The giveaway wording must NOT appear: nothing is given away here.
    assert "taken for nothing" not in body


def test_the_coach_is_told_when_nothing_happened():
    assert "Nothing happened here" in describe_facts(quiet_facts())


# ------------------------------------------------------------------ the verifier

def test_a_false_premise_in_a_question_is_a_violation():
    facts = mistake_facts()
    found = verify_act_text(
        act(text="After Rh8+, Kxh8 is forced - his only legal move. What did you see?"),
        facts)
    assert [v["check"] for v in found] == ["forced_reply"]
    assert "Kf7" in found[0]["detail"]


def test_a_move_that_was_never_evaluated_may_not_be_named():
    """The defect this check was written for, caught on the first real run."""
    facts = build_moment_facts(
        fen_before="r2qk2r/2pb1pp1/p1n5/1pbNp2p/1P6/2P5/P1BP1PPP/R1BQ1RK1 b kq - 0 15",
        played_san="Ba7", move_number=15, stored={"threat": "h3", "best_move": "Bg4"},
        engine=FakeEngine([
            {"move_san": "Bg4", "move_uci": "d7g4", "eval_cp": -51, "line_san": ["Bg4"]},
            {"move_san": "Ba7", "move_uci": "c5a7", "eval_cp": -93, "line_san": ["Ba7"]},
        ]))
    found = verify_act_text(
        act(text="Ba7 lets him threaten you with h3 and Bxh3."), facts)
    assert any(v["check"] == "unverified_move_name" for v in found)
    assert "Bxh3" in next(v for v in found
                          if v["check"] == "unverified_move_name")["detail"]
    # h3 came from the stored analysis, so naming it is legitimate.
    assert "h3" in verified_move_vocabulary(facts)
    assert "Bxh3" not in verified_move_vocabulary(facts)


def test_a_square_name_is_not_a_move_claim():
    facts = mistake_facts()
    assert verify_act_text(act(text="Nothing of yours covers h8."), facts) == []


def test_centipawn_numbers_never_reach_the_student():
    facts = mistake_facts()
    found = verify_act_text(
        act(text="Rh8+ leaves you at -289, while Bd3 was +879."), facts)
    assert any(v["check"] == "engine_numbers_in_student_text" for v in found)
    assert verify_act_text(act(text="Bd3 kept you winning; Rh8+ gave it away."),
                           facts) == []


def test_the_skip_line_and_the_options_are_checked_too():
    facts = mistake_facts()
    found = verify_act_text(
        act(text="What were you going for?",
            if_skipped="Kxh8 is forced, so always check it.",
            options=["I thought Bxh3 was coming"]), facts)
    wheres = {v["where"] for v in found}
    assert wheres == {"if_skipped", "options"}, found


# --------------------------------------------------------------- the act decision

def test_a_persistent_false_claim_is_held_and_never_shown():
    llm = scripted(act(text="Kxh8 is his only legal move, agreed?"),
                   act(text="Kxh8 is his only legal move, really."))
    result = asyncio.run(decide_coaching_act(
        mistake_facts(), student=StudentContext(), llm=llm))
    assert result.kind is ActKind.SILENT
    assert result.held is True and result.speaks is False
    assert result.verified is False
    assert [v["check"] for v in result.violations] == ["forced_reply"]


def test_the_board_truth_is_handed_back_for_self_correction():
    llm = scripted(act(text="Kxh8 is his only legal move, agreed?"),
                   act(text="You were winning. What were you going for after Rh8+?"))
    result = asyncio.run(decide_coaching_act(
        mistake_facts(), student=StudentContext(), llm=llm))
    assert result.kind is ActKind.ASK and result.attempts == 2
    second_prompt = llm.state["prompts"][1]
    assert "3 legal replies" in second_prompt and "Kf7" in second_prompt


def test_silence_is_reachable():
    llm = scripted({"kind": "silent", "text": "", "rationale": "nothing happened"})
    result = asyncio.run(decide_coaching_act(
        quiet_facts(), student=StudentContext(), llm=llm))
    assert result.kind is ActKind.SILENT
    assert result.held is False and result.verified is True


def test_an_empty_text_is_silence_whatever_the_model_called_it():
    llm = scripted(act(kind="explain", text="   "))
    result = asyncio.run(decide_coaching_act(
        quiet_facts(), student=StudentContext(), llm=llm))
    assert result.kind is ActKind.SILENT


def test_provenance_names_the_model_that_actually_answered():
    """The field whose only job is to say which model wrote this.

    It recorded the module default instead of the configured model, so every
    turn a gpt-6-luna pilot produced was stamped gpt-4o-mini. Caught on the
    first real game: the route passed the override and the record denied it.
    """
    llm = scripted(act(text="What were you trying to do with Rh8+ here? "
                            "Tell me what you expected him to play."))
    result = asyncio.run(decide_coaching_act(
        mistake_facts(), student=StudentContext(), llm=llm,
        model="a-specific-model-nobody-defaults-to"))
    assert result.speaks
    assert "model:a-specific-model-nobody-defaults-to" in result.provenance


def test_the_budget_is_not_the_models_to_overrule():
    llm = scripted(act(text="You were winning. What were you going for?"))
    result = asyncio.run(decide_coaching_act(
        mistake_facts(), student=StudentContext(),
        state=GameConversationState(conversations_so_far=1, budget=1), llm=llm))
    assert result.kind is ActKind.SILENT
    assert "budget" in result.rationale
    assert llm.state["i"] == 0, "the model is not even asked once the budget is spent"


def test_a_model_outage_is_silence_not_a_guess():
    def broken(system, user, model=None, max_tokens=None):
        async def _run():
            raise RuntimeError("502")
        return _run()

    result = asyncio.run(decide_coaching_act(
        mistake_facts(), student=StudentContext(), llm=broken))
    assert result.kind is ActKind.SILENT and "model unavailable" in result.rationale


def test_unparseable_json_is_retried_then_held():
    llm = scripted("I think he should have played Bd3.", "still not json")
    result = asyncio.run(decide_coaching_act(
        mistake_facts(), student=StudentContext(), llm=llm))
    assert result.kind is ActKind.SILENT and result.held is True


def test_parse_act_payload_reads_a_fenced_block():
    assert parse_act_payload('```json\n{"kind": "silent"}\n```') == {"kind": "silent"}
    assert parse_act_payload("no json here") is None


# ------------------------------------------------------- appreciation and history

def test_appreciation_is_offered_only_through_his_own_words():
    """§6: not is_brilliant, not Maia rarity -- his own stated difficulty."""
    good = build_moment_facts(
        fen_before="r1b2rk1/6pp/1pp2q2/p2pN3/1b1Pp3/1Q2P1P1/PP2KPBP/R4R2 w - - 0 17",
        played_san="Bxe4", move_number=17, stored={"cp_loss": 0},
        engine=FakeEngine([
            {"move_san": "Bxe4", "move_uci": "g2e4", "eval_cp": -18,
             "line_san": ["Bxe4", "Qxe4"]},
            {"move_san": "f4", "move_uci": "f2f4", "eval_cp": -83, "line_san": ["f4"]},
        ]))
    llm = scripted(act(kind="appreciate", text="You found the capture.",
                       input_mode="none", focus_san="Bxe4"))
    with_history = StudentContext(difficulty_tags=("misses_captures",))
    asyncio.run(decide_coaching_act(good, student=with_history, llm=llm))
    assert "IS a capture" in llm.state["prompts"][0]

    llm2 = scripted(act(kind="appreciate", text="You found the capture.",
                        input_mode="none", focus_san="Bxe4"))
    asyncio.run(decide_coaching_act(good, student=StudentContext(), llm=llm2))
    assert "IS a capture" not in llm2.state["prompts"][0], (
        "with no stated difficulty there is nothing to connect it to")


def test_a_correction_he_made_is_put_in_front_of_the_coach():
    student = StudentContext(open_interpretations=(
        {"claim": "He does not notice when his pieces are attacked.",
         "corrected_by_student": True},))
    llm = scripted(act(text="What were you solving with this move?"))
    asyncio.run(decide_coaching_act(mistake_facts(), student=student, llm=llm))
    prompt = llm.state["prompts"][0]
    assert "HE DISAGREED" in prompt
    assert "Do not ask him to confirm it again" in prompt


# ----------------------------------------------------------------- the reply path

def _asked_with_a_takeaway():
    """A question that already carries verified teaching for this position."""
    return asyncio.run(decide_coaching_act(
        mistake_facts(), student=StudentContext(),
        llm=scripted(act(
            text="What were you going for after Rh8+?",
            if_skipped="Rh8+ gives the rook away; Kxh8 is one of three replies."))))


def test_the_coach_never_goes_silent_on_a_student_who_answered():
    """§2. Observed on one of three pilot runs: he typed a thoughtful answer
    and the coach said nothing at all, which reads as walking away."""
    facts = mistake_facts()
    asked = _asked_with_a_takeaway()
    follow = asyncio.run(respond_to_reply(
        facts, asked, StudentReply(text="I thought he had to take it."),
        student=StudentContext(),
        llm=scripted(act(kind="silent", text="", rationale="nothing more"))))
    assert follow.speaks is True, "an answered question must get an answer"
    assert follow.text == asked.if_skipped
    assert follow.kind is ActKind.EXPLAIN
    assert follow.input_mode is InputMode.NONE


def test_a_held_reply_still_closes_the_moment_in_words():
    """Held means the model's sentence was not board-true, not that the student
    gets nothing. The closing line was verified when the question was written."""
    facts = mistake_facts()
    asked = _asked_with_a_takeaway()
    follow = asyncio.run(respond_to_reply(
        facts, asked, StudentReply(text="I had calculated it all."),
        student=StudentContext(),
        llm=scripted(
            act(kind="explain", text="Kxh8 was his only legal move."),
            act(kind="explain", text="Kxh8 was still forced there."))))
    assert follow.speaks is True
    assert follow.text == asked.if_skipped
    assert follow.held is True, "the held finding is kept on the record"


def test_a_model_outage_after_he_answered_still_says_something():
    def broken(system, user, model=None, max_tokens=None):
        async def _run():
            raise RuntimeError("502")
        return _run()

    follow = asyncio.run(respond_to_reply(
        mistake_facts(), _asked_with_a_takeaway(),
        StudentReply(text="I expected the king to run."),
        student=StudentContext(), llm=broken))
    assert follow.speaks is True


def test_a_skip_is_not_engagement_so_silence_stays_available():
    """The panel already shows the same teaching under 'Still worth knowing',
    so inventing a reply to a question he declined would be noise."""
    follow = asyncio.run(respond_to_reply(
        mistake_facts(), _asked_with_a_takeaway(), StudentReply(skipped=True),
        student=StudentContext(),
        llm=scripted(act(kind="silent", text="", rationale="he skipped"))))
    assert follow.speaks is False


def test_his_answer_is_kept_verbatim_with_the_position():
    facts = mistake_facts()
    asked = asyncio.run(decide_coaching_act(
        facts, student=StudentContext(),
        llm=scripted(act(text="What were you going for after Rh8+?"))))
    reply = StudentReply(moves_played=("Rh8+", "Kg7"),
                         text="I thought he had to move the king away.")
    follow = asyncio.run(respond_to_reply(
        facts, asked, reply, student=StudentContext(),
        llm=scripted(act(kind="explain",
                         text="He could also take with Kxh8, and he would.",
                         input_mode="none"))))
    assert follow.remember["student_said"] == "I thought he had to move the king away."
    assert follow.remember["position_fen"] == facts.fen_before
    assert follow.remember["about"] == "move 17 Rh8+"
    assert follow.remember["skipped"] is False


def test_a_skip_is_recorded_as_a_skip_and_still_answered():
    facts = mistake_facts()
    asked = asyncio.run(decide_coaching_act(
        facts, student=StudentContext(),
        llm=scripted(act(text="What were you going for?",
                         if_skipped="Assume he takes the rook."))))
    follow = asyncio.run(respond_to_reply(
        facts, asked, StudentReply(skipped=True), student=StudentContext(),
        llm=scripted(act(kind="explain", text="Assume he takes it, then count.",
                         input_mode="none"))))
    assert follow.remember["skipped"] is True
    assert follow.speaks is True


def test_the_coachs_reply_is_verified_but_his_answer_is_not():
    """He is allowed to be wrong. That is the point of asking him."""
    facts = mistake_facts()
    asked = asyncio.run(decide_coaching_act(
        facts, student=StudentContext(), llm=scripted(act(text="What did you see?"))))
    wrong_reply = StudentReply(text="Kxh8 was his only legal move, so I was fine.")
    follow = asyncio.run(respond_to_reply(
        facts, asked, wrong_reply, student=StudentContext(),
        llm=scripted(act(kind="explain",
                         text="He had Kf7 and Kg7 as well, but taking is best for him.",
                         input_mode="none"))))
    assert follow.speaks is True and follow.held is False


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))


# ------------------------------------------------- the switch has to be passed

def test_both_compose_files_pass_the_pilot_switch():
    """A flag the code reads and compose never passes cannot be turned on.

    This is the fourth instance of that shape in this repo in two weeks, and it
    nearly shipped here: the backend service lists its environment explicitly
    and has no env_file, so COACHING_CONVERSATION_ENABLED in .env would have
    reached nothing. The live containers come from docker-compose.yml (verified
    2026-12-08 via the com.docker.compose.project.config_files label); the prod
    file is asserted too so it cannot drift into being the one that drops it.
    """
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[2]
    expected = (
        "COACHING_CONVERSATION_ENABLED=${COACHING_CONVERSATION_ENABLED:-false}",
        "COACHING_CONVERSATION_ROLLOUT=${COACHING_CONVERSATION_ROLLOUT:-}",
        "COACHING_CONVERSATION_MODEL=${COACHING_CONVERSATION_MODEL:-gpt-6-luna}",
        "COACHING_CONVERSATION_BUDGET=${COACHING_CONVERSATION_BUDGET:-1}",
        "COACHING_CONVERSATION_WARM=${COACHING_CONVERSATION_WARM:-1}",
    )
    for compose_name in ("docker-compose.yml", "docker-compose.prod.yml"):
        text = (repo_root / compose_name).read_text(encoding="utf-8")
        for declaration in expected:
            assert declaration in text, (
                f"{compose_name} does not pass "
                f"{declaration.split('=', 1)[0]} to the service that runs the code"
            )


def test_the_all_accounts_escape_hatch_is_not_hardcoded_on():
    """ROLLOUT=all would open the pilot to everyone from compose alone."""
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[2]
    for compose_name in ("docker-compose.yml", "docker-compose.prod.yml"):
        text = (repo_root / compose_name).read_text(encoding="utf-8")
        assert "COACHING_CONVERSATION_ROLLOUT=all" not in text
        assert "COACHING_CONVERSATION_ROLLOUT=${COACHING_CONVERSATION_ROLLOUT:-all}" \
            not in text


# ---------------------------------------------------------------------------
# Reported 30 Dec. The student was asked to play the line he had in mind, he
# played Qc6 Bb5 Qxb5 Nxc7+, and the coach answered: "Qd6 was much stronger
# than Qc6 in these comparable evaluations, even though the supplied material
# record stays level for both moves." Three faults in one sentence: our own
# note-taking words reached him, the material claim was false, and his line was
# ignored.
#
# FORK_FEN is a CONSTRUCTED position of the same shape, not his. It is here
# because the shape is what the tests need and it can be checked on the board
# from this file alone: after Qc6 Bb5 Qxb5, Nxc7+ forks the king on e8 and the
# queen on b5, and every legal reply to the check loses the queen to Nxb5.
FORK_FEN = "r3k3/2pq1ppp/8/3N4/8/8/5PPP/5BK1 b - - 0 1"
HIS_LINE = ["Qc6", "Bb5", "Qxb5", "Nxc7+"]


def fork_facts():
    """Qc6 with a TWO-move engine line, which is where the count goes wrong."""
    return build_moment_facts(
        fen_before=FORK_FEN, played_san="Qc6", move_number=12,
        stored={"cp_loss": 640, "evaluation": "blunder", "best_move": "Qd6"},
        engine=FakeEngine([
            {"move_san": "Qd6", "move_uci": "d7d6", "eval_cp": 20,
             "line_san": ["Qd6", "Nf4"]},
            {"move_san": "Qc6", "move_uci": "d7c6", "eval_cp": -620,
             "line_san": ["Qc6", "Bb5"]},
        ], fallback_cp=-620))


def test_the_short_count_and_the_board_disagree_on_this_position():
    """The premise of the whole fix, proved on the board, not assumed."""
    from services.coaching_moment_facts import material_by_the_end_of

    # Two plies of Qc6 Bb5 take nothing: the count really is level.
    assert material_by_the_end_of(FORK_FEN, ["Qc6", "Bb5"]) == 0

    # And the queen is lost anyway, one move past the end of that line.
    board = chess.Board(FORK_FEN)
    for san in HIS_LINE:
        board.push(board.parse_san(san))        # raises if the line is wrong
    queen = chess.B5
    assert board.piece_at(queen) == chess.Piece(chess.QUEEN, chess.BLACK)
    assert board.attackers(chess.WHITE, queen)
    assert not board.attackers(chess.BLACK, queen)
    replies = list(board.legal_moves)
    assert replies, "black must have a reply to the check"
    for reply in replies:
        after = board.copy()
        after.push(reply)
        assert any(m.to_square == queen for m in after.legal_moves), (
            "on this position every legal reply still loses the queen"
        )


def test_a_level_short_count_is_never_told_to_the_coach_as_level():
    """Refuse-only, the same rule the +100 and -100 branches already follow."""
    notes = describe_facts(fork_facts())

    assert "Nothing is won or lost in material here" not in notes
    assert "level" in notes, "the count is still reported, as a count"
    assert "NOT a reason to say material is level" in notes
    assert "Say nothing about material for Qc6" in notes


def test_his_own_line_is_replayed_move_by_move():
    from services.coaching_conversation import describe_student_line

    said = "\n".join(describe_student_line(FORK_FEN, HIS_LINE))

    assert "- Qc6 (he)" in said
    assert "- Bb5 (the opponent)" in said
    assert "- Qxb5 (he) -- takes the bishop on b5" in said
    assert "- Nxc7+ (the opponent) -- takes the pawn on c7, check" in said
    # The thing worth telling him, read straight off the final position.
    # Both the queen and the rook are hanging at the end of it.
    # "his queen on b5" would be a claim about the board he is looking at, and
    # the queen only reaches b5 inside his line. See the test below.
    assert "attacks the queen he plays to b5 and his rook on a8" in said
    assert "nothing of his defends them" in said
    assert "You MAY name every move in his line" in said


def test_his_line_is_not_handed_over_as_a_material_count():
    """His line is as short as the engine's, so the same rule binds it.

    Counted to the end, Qc6 Bb5 Qxb5 Nxc7+ leaves him a bishop for a pawn UP.
    Reporting that would be the reported bug with the sign flipped.
    """
    from services.coaching_conversation import describe_student_line
    from services.coaching_moment_facts import material_by_the_end_of

    assert material_by_the_end_of(FORK_FEN, HIS_LINE) == 200     # the trap
    said = "\n".join(describe_student_line(FORK_FEN, HIS_LINE))

    assert "comes out ahead" not in said
    assert "200" not in said
    assert "a count that short cannot see the move after it" in said


def test_an_illegal_move_stops_the_replay_and_says_so():
    from services.coaching_conversation import describe_student_line

    said = "\n".join(describe_student_line(FORK_FEN, ["Qc6", "Qh8"]))

    assert "Qh8: NOT legal here" in said
    assert "do not answer as if it did" in said.lower()


def test_the_coach_may_name_the_moves_the_student_just_played():
    facts = fork_facts()
    # Qxb5 is HIS second move. It is three plies in, so it is not a legal
    # reply to Qc6 and it appears in no engine line: without his own line it
    # is a move the coach is not allowed to mention. (Nxc7 happens to be a
    # legal reply to Qc6, so it was already nameable -- checked, not assumed.)
    assert "Qxb5" not in verified_move_vocabulary(facts)
    payload = {"text": "After Qxb5 the knight comes to c7 and hits both.",
               "if_skipped": "", "options": []}

    blocked = verify_act_text(payload, facts)
    assert any(v["check"] == "unverified_move_name" for v in blocked), (
        "without his line, naming his own move was thrown out -- this is what "
        "pushed the coach back onto the engine's moves"
    )

    allowed = verify_act_text(payload, facts, student_line=HIS_LINE)
    assert not [v for v in allowed if v["check"] == "unverified_move_name"]


def test_our_own_note_taking_words_never_reach_the_student():
    """The sentence as it was actually said to him, 30 Dec."""
    facts = fork_facts()
    payload = {"text": ("Qd6 was much stronger than Qc6 in these comparable "
                        "evaluations, even though the supplied material record "
                        "stays level for both moves."),
               "if_skipped": "", "options": []}

    violations = verify_act_text(payload, facts, student_line=HIS_LINE)
    house = [v for v in violations if v["check"] == "house_words_in_student_text"]

    assert house, "the reported sentence must not be sayable"
    said = " ".join(v["detail"] for v in house)
    for word in ("comparable", "evaluations", "supplied", "material record"):
        assert word in said, f"{word} should have been caught"


def test_plain_coaching_english_still_passes():
    """The gate must not cost the coach ordinary sentences."""
    facts = fork_facts()
    payload = {"text": ("After Qxb5 the knight jumps to c7, hits your king and "
                        "your queen at once, and the queen cannot get away."),
               "if_skipped": "", "options": []}

    violations = verify_act_text(payload, facts, student_line=HIS_LINE)
    assert not violations, violations


def test_the_reply_prompt_carries_his_line():
    facts = fork_facts()
    asked = CoachAct(kind=ActKind.ASK, text="Play the line you had in mind.",
                     input_mode=InputMode.BOARD)
    reply = StudentReply(moves_played=tuple(HIS_LINE))
    model = scripted(json.dumps({
        "kind": "explain",
        "text": "After Nxc7+ the knight hits your king and your queen at once.",
        "input_mode": "none", "options": [], "if_skipped": "",
        "focus_san": "Qc6", "rationale": "answer his line",
        "remember": {"observation": "he saw the pin, not the fork"},
    }))

    act = asyncio.run(
        respond_to_reply(facts, asked, reply, student=StudentContext(),
                         llm=model)
    )

    prompt = model.state["prompts"][-1]
    assert "the line he PLAYED OUT for you" in prompt
    assert "Nxc7+ (the opponent)" in prompt
    assert "the queen he plays to b5" in prompt
    assert "Do NOT count the material in his line" in prompt
    # And the answer about his own line was not thrown out.
    assert act.kind is ActKind.EXPLAIN


def test_provided_as_plain_english_is_not_refused():
    """"provided you keep the knight" is good coaching English.

    The house-word gate exists to keep our note-taking vocabulary off his
    screen, not to police a conditional. A refusal here costs him a real
    answer and buys nothing, so "provided" is caught only where it points at
    our own notes -- and "supplied", which has no board sense at all, is
    caught everywhere.
    """
    facts = fork_facts()
    fine = {"kind": "explain", "text": "You can hold this, provided you keep "
                                      "the knight on d5.",
            "input_mode": "none", "options": [], "if_skipped": "",
            "focus_san": "Qc6", "rationale": "r", "remember": {}}
    assert verify_act_text(fine, facts) == []

    for bad in ("Look at the provided facts.", "Look at the provided lines.",
                "That is the supplied best move."):
        payload = dict(fine, text=bad)
        found = [v for v in verify_act_text(payload, facts)
                 if v["check"] == "house_words_in_student_text"]
        assert found, bad


def test_his_line_is_not_handed_over_with_move_numbers():
    """The replay must not number his plies from one.

    It did, and on a real gpt-4o-mini run the coach copied those list positions
    into the student's text as move numbers -- "1. Qc6, 2. Bb5" on a game that
    was at move 7. Our ordering cue became his notation, and it was wrong.
    """
    from services.coaching_conversation import describe_student_line
    out = describe_student_line(FORK_FEN, HIS_LINE)
    body = "\n".join(out)
    for san in HIS_LINE:
        assert san in body, san
    for ordinal in ("1.", "2.", "3.", "4."):
        assert ordinal not in body, f"{ordinal} would be read as a move number"


def test_his_imagined_line_is_not_told_back_as_history():
    """"the opponent played Bb5" asserts something that never happened.

    He played Qc6 for real; Bb5, Qxb5 and Nxc7+ he played OUT on the board to
    show an idea. Naming them is fine -- they are his. Saying somebody MADE
    them is a claim about the game, and the game went another way. This is the
    sentence a real gpt-4o-mini run produced on his own position, 30 Dec.
    """
    facts = fork_facts()
    payload = {
        "kind": "explain",
        "text": ("After your move Qc6, the opponent played Bb5, attacking your "
                 "queen. When you took the bishop with Qxb5, the opponent "
                 "responded with Nxc7+."),
        "input_mode": "none", "options": [], "if_skipped": "",
        "focus_san": "Qc6", "rationale": "r", "remember": {},
    }
    found = [v for v in verify_act_text(payload, facts, student_line=HIS_LINE)
             if v["check"] == "imagined_line_told_as_history"]
    assert found, "an imagined line reported as history must not reach him"
    assert any("would play" in v["detail"] for v in found), found


def test_the_same_line_said_as_his_line_passes():
    """The fix has to leave the coach a way to say the true thing."""
    facts = fork_facts()
    for good in (
        "In your line, after Qc6 they would play Bb5 and hit your queen.",
        "If you take with Qxb5, the knight comes to c7 with check.",
        "In your line the knight lands on c7, and your queen on b5 has nothing "
        "defending it.",
    ):
        payload = {"kind": "explain", "text": good, "input_mode": "none",
                   "options": [], "if_skipped": "", "focus_san": "Qc6",
                   "rationale": "r", "remember": {}}
        found = [v for v in verify_act_text(payload, facts, student_line=HIS_LINE)
                 if v["check"] == "imagined_line_told_as_history"]
        assert not found, (good, found)


def test_his_own_move_may_still_be_spoken_of_in_the_past():
    """Qc6 he really played. Past tense about it is simply true."""
    facts = fork_facts()
    payload = {"kind": "explain", "text": "You played Qc6 and took the diagonal.",
               "input_mode": "none", "options": [], "if_skipped": "",
               "focus_san": "Qc6", "rationale": "r", "remember": {}}
    found = [v for v in verify_act_text(payload, facts, student_line=HIS_LINE)
             if v["check"] == "imagined_line_told_as_history"]
    assert not found, found


def test_a_move_really_played_in_the_game_is_not_imagined():
    """moves_played narrows it further: what the game really contains is real."""
    facts = fork_facts()
    payload = {"kind": "explain", "text": "The opponent played Bb5.",
               "input_mode": "none", "options": [], "if_skipped": "",
               "focus_san": "Qc6", "rationale": "r", "remember": {}}
    without = [v for v in verify_act_text(payload, facts, student_line=HIS_LINE)
               if v["check"] == "imagined_line_told_as_history"]
    assert without, "with no game moves, Bb5 is only his idea"
    withgame = [v for v in verify_act_text(
        payload, facts, student_line=HIS_LINE,
        moves_played={"white": ["Bb5"], "black": ["Qc6"]})
        if v["check"] == "imagined_line_told_as_history"]
    assert not withgame, "the game really contains Bb5, so it is history"


def test_describing_the_position_the_line_reaches_is_never_refused():
    """The gate must not touch what the coach is actually for.

    "attacks", "hangs", "wins" describe the position his line reaches. Only
    verbs that assert somebody MADE the move are the problem.
    """
    facts = fork_facts()
    payload = {"kind": "explain",
               "text": ("Nxc7+ forks your king and your rook on a8, and your "
                        "queen on b5 hangs."),
               "input_mode": "none", "options": [], "if_skipped": "",
               "focus_san": "Qc6", "rationale": "r", "remember": {}}
    found = [v for v in verify_act_text(payload, facts, student_line=HIS_LINE)
             if v["check"] == "imagined_line_told_as_history"]
    assert not found, found


def test_a_move_from_his_own_line_may_be_attributed_to_him():
    """Nameable was not enough: it had to be attributable.

    Qxb5 is legal only in the position his line reaches after Qc6 Bb5, which is
    not one of the engine's. The shared verifier knew Qxb5 by name but had no
    board on which he could play it, so it refused the sentence as the wrong
    side's move and the reply was held. Measured on a real gpt-4o-mini run, 30
    Dec: "gives Qxb5 to the student, but the student cannot play Qxb5 in any
    position you were given."

    Fixed in THIS module's evidence packet, not in narrator_claim_verifier,
    which every caption in the product goes through.
    """
    facts = fork_facts()
    payload = {"kind": "explain",
               "text": "If you take with Qxb5, the knight comes to c7 with check.",
               "input_mode": "none", "options": [], "if_skipped": "",
               "focus_san": "Qc6", "rationale": "r", "remember": {}}
    assert verify_act_text(payload, facts, student_line=HIS_LINE) == []
    # Without his line the packet has no such board, and it is refused.
    assert verify_act_text(payload, facts) != []


def test_his_line_reaches_the_evidence_packet():
    from services.coaching_conversation import _verifier_facts
    facts = fork_facts()
    assert list(HIS_LINE) not in _verifier_facts(facts)["evidence_lines"]
    assert list(HIS_LINE) in _verifier_facts(facts, HIS_LINE)["evidence_lines"]


def test_a_square_his_line_fills_is_not_claimed_as_the_board():
    """"queen on b5" is false of the position he is looking at.

    At the move under discussion b5 is empty; his queen only gets there after
    Qxb5, inside his own line. The shared verifier refuses the phrase, and it
    is right to -- a student looking at the board sees no queen on b5. A piece
    already on its square at the root still gets "on <square>".
    """
    from services.coaching_conversation import describe_student_line
    said = "\n".join(describe_student_line(FORK_FEN, HIS_LINE))
    assert "queen on b5" not in said
    assert "the queen he plays to b5" in said
    assert "his rook on a8" in said, "a8 really does hold his rook at the root"


def test_the_end_of_line_sentence_passes_the_shared_verifier():
    """The whole point: the coach can now say it and be allowed to."""
    facts = fork_facts()
    payload = {"kind": "explain",
               "text": ("In your line the knight lands on c7 with check, and "
                        "the queen you play to b5 has nothing defending it."),
               "input_mode": "none", "options": [], "if_skipped": "",
               "focus_san": "Qc6", "rationale": "r", "remember": {}}
    assert verify_act_text(payload, facts, student_line=HIS_LINE) == []
