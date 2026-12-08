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
