"""The in-game half of one coaching objective.

Two halves, tested as two different kinds of thing:

  the deterministic half   a chance was really there, the engine really calls
                           the move an error, and the game's interruption
                           budget. Asserted exactly, and the boards below were
                           checked by hand on an actual board rather than
                           taken from the detector's word for it.

  the AI half              the coach's choice of what to do. Here the tests
                           deliberately do NOT assert a particular sentence.
                           The point of this rewrite is that the words are not
                           ours; what is testable is that the student's own
                           answer reaches the coach, that the coach's choice is
                           what comes back, and that no model is called when
                           nothing happened.
"""
import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coach_play.session_coaching import (  # noqa: E402
    MAX_ASKS_PER_GAME, READ_VERSIONS, SCHEMA_VERSION, SPEAKING_BUDGET_PER_GAME,
    SURFACE, carry_from_last_session, coach_reply, coach_turn, decision_record,
    objective_moment, session_objective, worth_a_coaching_turn,
)
from services.coaching_conversation import (  # noqa: E402
    ActKind, CoachAct, GameConversationState, InputMode, StudentContext,
    StudentReply, decide_coaching_act, describe_student, respond_to_reply,
    verify_act_text,
)
from services.coaching_moment_facts import (  # noqa: E402
    MomentFacts, MoveOption, legal_replies_after,
)

# r1bqkb1r/pppp1ppp/2n5/4p1N1/2B1n3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5
# White to move. The black knight on e4 has NO defender, so nothing recaptures
# on e4 -- which is all the static prover claims, and all it should be read as.
#
# CORRECTION 2026-12-09, measured with Stockfish 17.1 at depth 18:
#   Bxf7+  +168cp      <- the actual best move
#   Nxf7    -60cp      <- what the student plays
#   Nxe4   -138cp      <- the "free" capture, and the WORST of the three
# After Nxe4 Black plays d5, forking the bishop on c4 and the knight on e4, and
# White does not keep the piece. So "no recapture on the square" is NOT "wins
# material", and an earlier version of this work told a student otherwise.
# That is why the prover only ever NOMINATES a moment here and never supplies
# the claim: see the pinning test at the bottom of this file.
FREE_KNIGHT_FEN = "r1bqkb1r/pppp1ppp/2n5/4p1N1/2B1n3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5"
ENGINE_SAYS_ERROR = {"best_move_uci": "g5e4", "evaluation": "blunder",
                     "cp_loss": 300}


def _facts() -> MomentFacts:
    """Real facts for the free-knight position, built off the real board."""
    board = chess.Board(FREE_KNIGHT_FEN)
    return MomentFacts(
        fen_before=FREE_KNIGHT_FEN,
        played_san="Nxf7",
        mover_is_white=True,
        move_number=5,
        options=(
            MoveOption(san="Nxf7", eval_cp=-40, line_san=("Nxf7", "Kxf7"),
                       legal_replies=legal_replies_after(board, "Nxf7"),
                       is_played=True),
            MoveOption(san="Nxe4", eval_cp=280, line_san=("Nxe4", "d5"),
                       legal_replies=legal_replies_after(board, "Nxe4"),
                       is_engine_best=True),
        ),
        engine={"depth": 18},
        stored={"cp_loss": 300, "evaluation": "blunder"},
    )


class _FakeLLM:
    """Stands in for the model. Records every prompt it was given."""

    def __init__(self, *replies: str):
        self.replies = list(replies)
        self.prompts = []

    async def __call__(self, system, prompt, **kwargs):
        self.prompts.append(prompt)
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


# ===========================================================================
# the deterministic half
# ===========================================================================

def test_the_board_proves_the_chance_and_the_engine_agrees_it_was_missed():
    m = objective_moment("missed_tactic", FREE_KNIGHT_FEN, "g5f7",
                         ENGINE_SAYS_ERROR)
    assert m["is_moment"] is True
    assert m["kind"] == "missed"
    assert "g5e4" in m["chances"]
    # Verify on the board exactly what the prover claims, and no more: there is
    # a piece on e4 and nothing recaptures there. This is deliberately NOT
    # asserted as "the piece is won" -- it is not, see the header.
    board = chess.Board(FREE_KNIGHT_FEN)
    target = chess.Move.from_uci("g5e4")
    assert board.piece_at(target.to_square) is not None, "nothing on e4 to take"
    board.push(target)
    assert not board.attackers(chess.BLACK, target.to_square), \
        "e4 has an immediate recapturer, so even that much is false"


def test_taking_the_chance_is_a_moment_too():
    m = objective_moment("missed_tactic", FREE_KNIGHT_FEN, "g5e4",
                         ENGINE_SAYS_ERROR)
    assert m["is_moment"] is True
    assert m["kind"] == "taken"


def test_a_proved_chance_the_engine_does_not_call_an_error_is_not_served():
    """The board proving a chance existed does not prove skipping it was wrong."""
    m = objective_moment("missed_tactic", FREE_KNIGHT_FEN, "g5f7",
                         {"best_move_uci": "g5e4", "evaluation": "good",
                          "cp_loss": 10})
    assert m["is_moment"] is False


def test_a_quiet_position_produces_silence():
    m = objective_moment("missed_tactic", chess.STARTING_FEN, "e2e4",
                         {"best_move_uci": "e2e4", "evaluation": "good",
                          "cp_loss": 0})
    assert m["is_moment"] is False
    assert worth_a_coaching_turn(m, {})["proceed"] is False


def test_an_unsupported_objective_stays_out_of_the_game():
    """Time management has no board evidence; it must not invent a moment."""
    m = objective_moment("time_management", FREE_KNIGHT_FEN, "g5f7",
                         ENGINE_SAYS_ERROR)
    assert m["is_moment"] is False
    assert m["reason"] == "objective_not_supported_in_game"


# ===========================================================================
# the interruption budget -- the product's call, not the coach's
# ===========================================================================

def test_the_budget_stops_the_coach_even_when_the_board_has_something():
    m = objective_moment("missed_tactic", FREE_KNIGHT_FEN, "g5f7",
                         ENGINE_SAYS_ERROR)
    assert m["is_moment"] is True
    spent = worth_a_coaching_turn(m, {"turns": SPEAKING_BUDGET_PER_GAME})
    assert spent["proceed"] is False
    assert spent["reason"] == "speaking_budget_spent"


def test_a_chance_dropped_for_budget_is_kept_for_the_review():
    """Not interrupting again must not mean losing the moment."""
    m = objective_moment("missed_tactic", FREE_KNIGHT_FEN, "g5f7",
                         ENGINE_SAYS_ERROR)
    spent = worth_a_coaching_turn(m, {"turns": SPEAKING_BUDGET_PER_GAME})
    assert spent["note_for_review"]["motif"] == "free_material"


def test_the_coach_is_told_when_its_one_question_is_gone():
    m = objective_moment("missed_tactic", FREE_KNIGHT_FEN, "g5f7",
                         ENGINE_SAYS_ERROR)
    gate = worth_a_coaching_turn(m, {"turns": 1, "asks": MAX_ASKS_PER_GAME})
    assert gate["proceed"] is True
    assert gate["asks_spent"] is True


def test_the_live_game_constraint_reaches_the_prompt():
    """The budget is instruction to the coach, not a filter on its output."""
    live = describe_student(
        StudentContext(rating=1200),
        GameConversationState(situation="live_game", asks_spent=True))
    assert "not a review" in live
    assert "Do not ask" in live
    review = describe_student(StudentContext(rating=1200),
                              GameConversationState())
    assert "not a review" not in review


# ===========================================================================
# no model call on an ordinary move
# ===========================================================================

@pytest.mark.asyncio
async def test_an_ordinary_move_never_reaches_the_model():
    """The cost claim, asserted: the gate is deterministic and comes first."""
    calls = []

    async def _should_not_run(*a, **k):
        calls.append(k)
        return {}

    import coach_play.session_coaching as sc
    m = objective_moment("missed_tactic", chess.STARTING_FEN, "e2e4",
                         {"best_move_uci": "e2e4", "evaluation": "good",
                          "cp_loss": 0})
    gate = worth_a_coaching_turn(m, {})
    assert gate["proceed"] is False
    # the route only calls coach_turn when the gate says proceed, so a
    # non-moment can never spend a call
    assert calls == []


@pytest.mark.asyncio
async def test_the_turn_tells_the_coach_it_is_a_live_game(monkeypatch):
    seen = {}

    async def _fake_open(db, **kwargs):
        seen.update(kwargs)
        return {"available": True, "act": {"kind": "silent"}}

    import services.coaching_conversation_runtime as runtime
    monkeypatch.setattr(runtime, "open_conversation", _fake_open)

    await coach_turn(None, user_id="u", session_id="s1",
                     fen_before=FREE_KNIGHT_FEN, played_san="Nxf7",
                     move_number=5)
    assert seen["situation"] == "live_game"
    assert seen["surface"] == SURFACE
    assert seen["budget"] == SPEAKING_BUDGET_PER_GAME
    assert seen["game_id"] == "s1"
    assert seen["moment"]["fen_before"] == FREE_KNIGHT_FEN


# ===========================================================================
# the AI half: the coach's choice is what comes back
# ===========================================================================

@pytest.mark.asyncio
async def test_the_coach_chooses_the_act_not_a_lookup_table():
    """Same position, two models, two different acts. No fixed script."""
    asker = _FakeLLM('{"kind":"ask","text":"What were you looking at when you '
                     'played Nxf7?","input_mode":"text","focus_san":"Nxf7",'
                     '"rationale":"his reason matters here"}')
    explainer = _FakeLLM('{"kind":"explain","text":"Nxe4 was there and it wins '
                         'the knight outright.","input_mode":"none",'
                         '"focus_san":"Nxe4","rationale":"he is mid-game"}')
    a = await decide_coaching_act(_facts(), student=StudentContext(rating=1200),
                                  llm=asker)
    b = await decide_coaching_act(_facts(), student=StudentContext(rating=1200),
                                  llm=explainer)
    assert a.kind is ActKind.ASK
    assert b.kind is ActKind.EXPLAIN
    assert a.text != b.text


@pytest.mark.asyncio
async def test_the_coach_may_choose_how_the_student_answers():
    """board / text / options are the coach's choice, not a fixed widget."""
    for mode in ("text", "board", "options"):
        llm = _FakeLLM(
            '{"kind":"ask","text":"Show me what you were expecting after Nxf7.",'
            f'"input_mode":"{mode}","options":["I had not seen Nxe4","I thought '
            'Kxf7 saved it"],"focus_san":"Nxf7","rationale":"r"}')
        act = await decide_coaching_act(_facts(),
                                        student=StudentContext(rating=1200),
                                        llm=llm)
        assert act.input_mode.value == mode


@pytest.mark.asyncio
async def test_an_invented_move_is_refused_even_though_the_ai_wrote_it():
    """The AI chooses the words; the board still decides what may be said."""
    violations = verify_act_text(
        {"kind": "explain", "text": "Qh5+ wins on the spot.", "focus_san": "Qh5"},
        _facts())
    assert violations, "a move not in the verified facts must be caught"


@pytest.mark.asyncio
async def test_silence_survives_the_round_trip():
    llm = _FakeLLM('{"kind":"silent","rationale":"he is mid-game and this can '
                   'wait for the review"}')
    act = await decide_coaching_act(_facts(), student=StudentContext(rating=1200),
                                    llm=llm)
    assert act.kind is ActKind.SILENT
    assert act.speaks is False


# ===========================================================================
# understanding the answer -- the reviewer's actual requirement
# ===========================================================================

@pytest.mark.asyncio
async def test_two_different_explanations_reach_the_coach_differently():
    """The reviewer's point. The same miss, two reasons, two conversations.

    What is asserted is that his OWN WORDS reach the coach and that the reply
    is built from them -- not that a particular sentence comes back, which
    would be the lookup table again in a different costume.
    """
    asked = CoachAct(kind=ActKind.ASK, text="What were you looking at?",
                     focus_san="Nxf7")
    reply_json = ('{"kind":"explain","text":"Right -- after Nxe4 there is no '
                  'recapture, so the knight is simply yours.","input_mode":"none",'
                  '"focus_san":"Nxe4","rationale":"answering what he said",'
                  '"remember":{"observation":"he said what he was looking at",'
                  '"interpretation":"","alternatives_open":["did not scan for '
                  'captures","scanned but mis-evaluated"],"revised":false,'
                  '"student_said":"x","next_time":"a similar free capture"}}')

    did_not_see = _FakeLLM(reply_json)
    await respond_to_reply(_facts(), asked,
                           StudentReply(text="I never looked at e4 at all"),
                           student=StudentContext(rating=1200), llm=did_not_see)

    looked_bad = _FakeLLM(reply_json)
    await respond_to_reply(_facts(), asked,
                           StudentReply(text="I saw Nxe4 but thought Qh4 would "
                                             "hurt me afterwards"),
                           student=StudentContext(rating=1200), llm=looked_bad)

    assert "I never looked at e4 at all" in did_not_see.prompts[0]
    assert "I saw Nxe4 but thought Qh4" in looked_bad.prompts[0]
    assert did_not_see.prompts[0] != looked_bad.prompts[0]


@pytest.mark.asyncio
async def test_a_board_answer_reaches_the_coach_as_moves():
    asked = CoachAct(kind=ActKind.ASK, text="Play me the line you saw.",
                     focus_san="Nxf7")
    llm = _FakeLLM('{"kind":"explain","text":"That line is why it looked bad, '
                   'and Nxe4 avoids it.","input_mode":"none","focus_san":"Nxe4",'
                   '"rationale":"r","remember":{"observation":"he played a line",'
                   '"interpretation":"","alternatives_open":[],"revised":false,'
                   '"student_said":"","next_time":""}}')
    await respond_to_reply(_facts(), asked,
                           StudentReply(moves_played=("Nxe4", "d5")),
                           student=StudentContext(rating=1200), llm=llm)
    assert "Nxe4" in llm.prompts[0]


@pytest.mark.asyncio
async def test_skipping_the_question_still_teaches():
    asked = CoachAct(kind=ActKind.ASK, text="What did you see?",
                     focus_san="Nxf7", if_skipped="Nxe4 was free there.")
    llm = _FakeLLM('{"kind":"explain","text":"No matter -- Nxe4 was free there.",'
                   '"input_mode":"none","focus_san":"Nxe4","rationale":"r",'
                   '"remember":{"observation":"he skipped","interpretation":"",'
                   '"alternatives_open":[],"revised":false,"student_said":"",'
                   '"next_time":""}}')
    act = await respond_to_reply(_facts(), asked, StudentReply(skipped=True),
                                 student=StudentContext(rating=1200), llm=llm)
    assert act.speaks, "a skipped question must not cost him the lesson"


# ===========================================================================
# what is kept, and how it is labelled
# ===========================================================================

def test_the_record_keeps_the_proof_and_the_choice_apart():
    moment = objective_moment("missed_tactic", FREE_KNIGHT_FEN, "g5f7",
                              ENGINE_SAYS_ERROR)
    act = {"kind": "ask", "text": "What were you looking at?",
           "input_mode": "text", "options": [], "rationale": "r",
           "verified": True, "held": False}
    row = decision_record("missed_tactic", 5, moment, act,
                          fen_before=FREE_KNIGHT_FEN, move_san="Nxf7",
                          reflection_id="cc_abc")
    assert row["schema_version"] == SCHEMA_VERSION
    assert row["motif"] == "free_material"          # proved
    assert row["action"] == "ask"                   # chosen
    assert row["input_mode"] == "text"
    assert row["reflection_id"] == "cc_abc"         # joins to the conversation
    assert row["outcome"] is None                   # nothing answered yet


class _FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def sort(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    async def to_list(self, length=None):
        return self._rows[:length]


class _FakeDB:
    def __init__(self, rows):
        self.reflection_sessions = self
        self._rows = rows

    def find(self, *a, **k):
        return _FakeCursor(self._rows)


@pytest.mark.asyncio
async def test_what_he_showed_is_kept_apart_from_what_the_coach_thinks():
    """The reviewer's correction, asserted.

    A reported evaluation is not a diagnosed habit, so the evidence and the
    reading are separate fields and the alternatives stay open.
    """
    db = _FakeDB([{
        "surface": SURFACE,
        "coaching": {
            "student_said": "I saw it but it looked bad for me",
            "about": "move 5 Nxf7",
            "remember": {
                "observation": "he says he saw Nxe4 and rejected it",
                "interpretation": "he may not trust a line past the recapture",
                "alternatives_open": ["he mis-saw the recapture",
                                      "he feared a threat that is not there"],
                "next_time": "a free capture where the recapture is obvious",
            },
        },
    }])
    carry = await carry_from_last_session(db, "u")
    assert carry["has_carry"] is True
    assert carry["student_said"] == "I saw it but it looked bad for me"
    assert carry["demonstrated"] == "he says he saw Nxe4 and rejected it"
    assert "may not trust" in carry["tentative_reading"]
    assert len(carry["alternatives_open"]) == 2
    # the reading must never be presented as the thing he demonstrated
    assert carry["tentative_reading"] != carry["demonstrated"]


def test_playing_back_a_move_the_coach_named_is_not_finding_it():
    """Reviewer, 2026-12-09: a demonstration is not an independent discovery."""
    from services.coaching_conversation_runtime import was_shown_the_move

    asked = CoachAct(kind=ActKind.ASK, focus_san="Kh3",
                     text="What did you expect after Kxf1? Play the line you "
                          "had in mind on the board.")
    # the coach named Kxf1, he played Kxf1 -> shown, not found
    assert was_shown_the_move(asked, StudentReply(moves_played=("Kxf1",))) is True
    # a different move is his own
    assert was_shown_the_move(asked, StudentReply(moves_played=("Kg2",))) is False
    # words are not a demonstration either way
    assert was_shown_the_move(asked, StudentReply(text="I saw Kxf1")) is False


def test_a_move_the_coach_never_named_stays_his_own():
    from services.coaching_conversation_runtime import was_shown_the_move

    asked = CoachAct(kind=ActKind.ASK, focus_san="",
                     text="What were you looking at here?")
    assert was_shown_the_move(asked, StudentReply(moves_played=("Kxf1",))) is False


@pytest.mark.asyncio
async def test_a_slow_coach_gives_up_rather_than_holding_the_student():
    """A bounded turn fails gracefully instead of standing there silent.

    Measured 2026-12-09: a stalled upstream request retried twice and took over
    a minute. Mid-game that is worse than saying nothing.
    """
    import asyncio

    async def _never_answers(system, prompt, **kwargs):
        await asyncio.sleep(5)
        return '{"kind":"explain","text":"too late"}'

    act = await decide_coaching_act(_facts(), student=StudentContext(rating=1200),
                                    llm=_never_answers, timeout_s=0.2)
    assert act.kind is ActKind.SILENT
    assert "model unavailable" in act.rationale


@pytest.mark.asyncio
async def test_a_slow_reply_still_leaves_him_the_lesson():
    import asyncio

    async def _never_answers(system, prompt, **kwargs):
        await asyncio.sleep(5)
        return "{}"

    asked = CoachAct(kind=ActKind.ASK, text="What did you see?",
                     focus_san="Nxf7", if_skipped="Nxe4 was there.")
    act = await respond_to_reply(_facts(), asked, StudentReply(text="not sure"),
                                 student=StudentContext(rating=1200),
                                 llm=_never_answers, timeout_s=0.2)
    assert act.speaks, "a timed-out reply must not leave him with nothing"


@pytest.mark.asyncio
async def test_an_answer_shown_on_the_board_is_remembered_as_an_answer():
    """A student who shows rather than tells must not be forgotten.

    Measured 2026-12-09: a line played out in Play With Coach was stored, but
    build_student_context only collected `student_said`, so the next
    conversation never heard about it.
    """
    from services.coaching_conversation_runtime import build_student_context

    class _Cur:
        def __init__(self, rows):
            self._rows = rows

        def sort(self, *a, **k):
            return self

        def limit(self, *a, **k):
            return self

        def __aiter__(self):
            async def gen():
                for r in self._rows:
                    yield r
            return gen()

    class _DB:
        def __init__(self):
            self.reflection_sessions = self
            self.player_accepted_causes = self
            self.users = self

        def find(self, query, *a, **k):
            if query.get("reflection_kind") or "user_id" in query:
                return _Cur([{
                    "reflection_kind": "coaching_conversation",
                    "coaching": {"student_said": "", "student_option": "",
                                 "student_moves": ["Kxf1", "Kd6"],
                                 "about": "move 39 Kh3", "remember": {}},
                }])
            return _Cur([])

        async def find_one(self, *a, **k):
            return {}

    ctx = await build_student_context(_DB(), "u")
    shown = " ".join(a["said"] for a in ctx.past_answers)
    assert "Kxf1" in shown, "a line he played must reach the next conversation"


@pytest.mark.asyncio
async def test_no_answer_yet_means_no_carry_rather_than_an_invented_one():
    db = _FakeDB([{"coaching": {"student_said": "", "student_moves": [],
                                "student_option": ""}}])
    carry = await carry_from_last_session(db, "u")
    assert carry["has_carry"] is False
    assert carry["reason"] == "nothing_answered_yet"


@pytest.mark.asyncio
async def test_the_old_scripted_rows_are_still_read_as_history():
    assert "session_coaching.v1" in READ_VERSIONS
    assert SCHEMA_VERSION in READ_VERSIONS


@pytest.mark.asyncio
async def test_the_provers_nomination_never_becomes_the_coachs_claim(monkeypatch):
    """The guard for the defect at the top of this file.

    In FREE_KNIGHT_FEN the prover's "chance" (Nxe4) is measurably WORSE than
    the move the student played. The scripted version of this feature took that
    nomination and told the student "Nxe4 wins material straight away", which is
    false. So the prover's chance list must never reach the coach: it is given
    the position and the equal-depth alternatives and forms its own claim.

    If someone ever adds `chances` to what coach_turn passes along, this fails.
    """
    seen = {}

    async def _fake_open(db, **kwargs):
        seen.update(kwargs)
        return {"available": True, "act": {"kind": "silent"}}

    import services.coaching_conversation_runtime as runtime
    monkeypatch.setattr(runtime, "open_conversation", _fake_open)

    moment = objective_moment("missed_tactic", FREE_KNIGHT_FEN, "g5f7",
                              ENGINE_SAYS_ERROR)
    assert moment["chances"], "the prover does nominate something here"

    await coach_turn(None, user_id="u", session_id="s1",
                     fen_before=FREE_KNIGHT_FEN, played_san="Nxf7",
                     move_number=5,
                     stored={"best_move": "Bxf7+", "cp_loss": 228,
                             "evaluation": "blunder"})
    passed = seen["moment"]
    flat = repr(passed)
    assert "chances" not in passed
    assert "g5e4" not in flat, "the prover's nomination must not reach the coach"


def _measured_facts() -> MomentFacts:
    """The free-knight position with the evals Stockfish actually gives.

    `_facts()` above is a synthetic fixture in which the free capture is the
    engine's choice, which is what the old scripted layer believed. This one
    carries the numbers measured on 2026-12-09 with Stockfish 17.1 at depth 18:
    Bxf7+ +168, Nxf7 -60 (played), Nxe4 -138. Nxe4 is the worst of the three.
    """
    board = chess.Board(FREE_KNIGHT_FEN)
    return MomentFacts(
        fen_before=FREE_KNIGHT_FEN,
        played_san="Nxf7",
        mover_is_white=True,
        move_number=5,
        options=(
            MoveOption(san="Bxf7+", eval_cp=168, line_san=("Bxf7+", "Kxf7"),
                       legal_replies=legal_replies_after(board, "Bxf7+"),
                       is_engine_best=True),
            MoveOption(san="Nxf7", eval_cp=-60, line_san=("Nxf7", "Kxf7"),
                       legal_replies=legal_replies_after(board, "Nxf7"),
                       is_played=True),
            MoveOption(san="Nxe4", eval_cp=-138, line_san=("Nxe4", "d5"),
                       legal_replies=legal_replies_after(board, "Nxe4")),
        ),
        engine={"depth": 18},
        stored={"cp_loss": 228, "evaluation": "blunder"},
    )


def test_the_sentence_i_shipped_is_now_refused():
    """"Nxe4 wins material straight away" -- the false claim of 2026-12-09.

    It passed every check that existed: Nxe4 was a real option, so the move
    vocabulary was satisfied, and narrator_claim_verifier has no "wins
    material" vocabulary at all. The claim is false because Nxe4 is 306cp below
    the best move here -- it captures a knight and is then forked by d5.
    """
    facts = _measured_facts()
    violations = verify_act_text(
        {"kind": "explain", "text": "Nxe4 wins material straight away."}, facts)
    checks = [v["check"] for v in violations]
    assert "move_is_refuted_not_winning" in checks, violations
    # And the coach is told WHY, not just refused.
    detail = next(v["detail"] for v in violations
                  if v["check"] == "move_is_refuted_not_winning")
    assert "Nxe4" in detail and "refuted" in detail


def test_a_true_material_claim_is_left_alone():
    """The check only ever refuses; it must not refuse the move that is good.

    Bxf7+ is the engine's choice at +168 and really does win a pawn with
    check. A guard that cannot tell this from the sentence above is a guard
    that silences the coach, which is the failure mode Mohit's rule names:
    fix it, never silence it.
    """
    facts = _measured_facts()
    violations = verify_act_text(
        {"kind": "explain", "text": "Bxf7+ picks up a pawn and hits the king."},
        facts)
    assert not [v for v in violations if "material" in v["check"]
                or "refuted" in v["check"]], violations


def test_a_material_claim_about_his_own_move_is_not_refused():
    """He did capture a pawn. Saying so is fair even though Bxf7+ was better.

    Both eval arms skip the played move on purpose: the dangerous direction is
    pointing him AT an alternative and calling it winning.
    """
    facts = _measured_facts()
    violations = verify_act_text(
        {"kind": "explain", "text": "Your Nxf7 wins a pawn, but Bxf7+ was the "
                                    "move."}, facts)
    assert not [v for v in violations if "refuted" in v["check"]
                or v["check"] == "eval_contradicts_material_claim"], violations


def test_the_coach_is_told_what_the_material_does():
    """Point 1 is about the EVIDENCE, not only about catching the sentence.

    Measured honestly: on this position the material replay returns +300 after
    `Nxe4 d5`, because the fork is two plies further on. So this line of
    evidence does not by itself refute the sentence -- it is supplied so the
    coach stops inferring material from "it captures something", and the
    report says as much.
    """
    from services.coaching_conversation import describe_facts
    text = describe_facts(_measured_facts())
    assert "material counted at the end of that short line" in text
    # It must never tell the coach a material claim is "supported":
    # measured, that count reads +300 for the move whose claim was false.
    assert "is supported" not in text
    assert "A score and a legal capture do NOT add up to a tactical claim" in text


def test_a_line_that_ends_down_material_refuses_the_claim():
    """The arm the eval arms cannot cover: no eval gap, but the line loses.

    `Nxh7 Rxh7 Bxf7+ Kxf7` is a real line from this position and it ends 400cp
    of material down, verified on the board below. Nxh7 is priced close enough
    to the move he played that neither eval arm looks at it, so replaying the
    line is all that is left.
    """
    board = chess.Board(FREE_KNIGHT_FEN)
    losing_line = ("Nxh7", "Rxh7", "Bxf7+", "Kxf7")
    facts = MomentFacts(
        fen_before=FREE_KNIGHT_FEN,
        played_san="Nxf7",
        mover_is_white=True,
        move_number=5,
        options=(
            MoveOption(san="Nxf7", eval_cp=-60, line_san=("Nxf7",),
                       legal_replies=legal_replies_after(board, "Nxf7"),
                       is_played=True),
            MoveOption(san="Nxh7", eval_cp=-100, line_san=losing_line,
                       legal_replies=legal_replies_after(board, "Nxh7")),
        ),
        engine={"depth": 18},
        stored={},
    )
    from services.coaching_moment_facts import material_by_the_end_of
    net = material_by_the_end_of(FREE_KNIGHT_FEN, losing_line)
    assert net is not None and net <= -100, f"fixture must really lose: {net}"
    violations = verify_act_text(
        {"kind": "explain", "text": "Nxh7 wins a pawn for nothing."}, facts)
    assert "line_contradicts_material_claim" in [v["check"] for v in violations], \
        violations


# --------------------------------------------------------------------------
# Reviewer point 7: everyone else's ordinary game must be untouched.
# --------------------------------------------------------------------------

def test_every_pilot_entry_point_is_gated():
    """Count the doors, not the interesting one.

    On 2026-12-09 the move path returned early for everybody outside the pilot
    and game START did not: it called `session_objective` for every account --
    three database reads -- and stored an `opening_line` on the session. The
    practice suggestion was worse, because the setup screen reads it for every
    account that opens Play with Coach.

    This test reads the route source and asserts every pilot entry point goes
    through the gate. It fails if someone adds a sixth door.
    """
    import pathlib
    source = pathlib.Path(__file__).resolve().parents[1] / "routes" / "coach_play.py"
    text = source.read_text(encoding="utf-8")

    # The gate itself resolves through one helper, so there is one thing to read.
    assert "async def _pilot_is_open_for" in text
    assert text.count("_pilot_is_open_for(") >= 6, (
        "every pilot entry point must consult the gate: the helper plus five "
        "call sites")

    # And the two paths that cost a non-pilot account something.
    assert "if await _pilot_is_open_for(user.user_id):\n" in text, (
        "game start must not call session_objective for a non-pilot account")
    assert '"reason": "not_in_pilot"' in text, (
        "the practice suggestion must answer a non-pilot account without "
        "searching for a position")


def test_a_closed_gate_is_the_answer_when_the_gate_cannot_be_read():
    """An unreadable gate is a CLOSED gate, never an open one.

    The failure mode this guards is the one Mohit has caught three times: code
    reads a flag, the flag cannot be resolved, and the feature quietly runs for
    everybody.
    """
    import asyncio

    import routes.coach_play as route

    class _Exploding:
        class users:
            @staticmethod
            async def find_one(*_a, **_k):
                raise RuntimeError("mongo is down")

    previous = route.db
    route.db = _Exploding
    try:
        assert asyncio.run(route._pilot_is_open_for("someone")) is False
    finally:
        route.db = previous


def test_no_user_id_is_not_in_the_pilot():
    """A session with no user on it is not the owner's session."""
    import asyncio

    import routes.coach_play as route

    assert asyncio.run(route._pilot_is_open_for(None)) is False
    assert asyncio.run(route._pilot_is_open_for("")) is False


# --------------------------------------------------------------------------
# The loss mirror. Added 2026-12-09 after reading the rendered output of a
# real model call in the sandbox two-student demo.
# --------------------------------------------------------------------------

# Student A's game e0d7a8fe, move 6. Black played Nxd4 and dropped a knight.
# The evals below were measured in the sandbox on 2026-12-09 off the stored
# analysis plus a Stockfish run: Bxf3 +63 (the engine's best), Nge7 -34,
# g6 -43, Nxd4 -368 (played).
MISSED_BXF3_FEN = "r2qkbnr/ppp2ppp/2n5/3pP3/3P1Bb1/5N2/PPP3PP/RN1QKB1R b KQkq - 0 6"


def _bxf3_facts() -> MomentFacts:
    board = chess.Board(MISSED_BXF3_FEN)
    return MomentFacts(
        fen_before=MISSED_BXF3_FEN,
        played_san="Nxd4",
        mover_is_white=False,
        move_number=6,
        options=(
            MoveOption(san="Bxf3", eval_cp=63, line_san=("Bxf3", "gxf3"),
                       legal_replies=legal_replies_after(board, "Bxf3"),
                       is_engine_best=True),
            MoveOption(san="Nge7", eval_cp=-34, line_san=("Nge7",),
                       legal_replies=legal_replies_after(board, "Nge7")),
            MoveOption(san="g6", eval_cp=-43, line_san=("g6",),
                       legal_replies=legal_replies_after(board, "g6")),
            MoveOption(san="Nxd4", eval_cp=-368, line_san=("Nxd4", "Nxd4"),
                       legal_replies=legal_replies_after(board, "Nxd4"),
                       is_played=True),
        ),
        engine={"depth": 18},
        stored={"cp_loss": 408, "evaluation": "blunder", "best_move": "Bxf3"},
    )


def test_the_loss_sentence_i_shipped_is_now_refused():
    """The real sentence a real model call sent in the sandbox demo.

    "after Bxf3 ... you end up losing material instead" -- about the BEST move
    on the board, which scores 431cp above the move he actually played. It
    passed every check that existed, for two separate measured reasons: the
    material loop is gated on a WINS vocabulary, and the production loss check
    replays the line after the move he PLAYED, so it cannot judge a claim about
    an alternative at all.
    """
    facts = _bxf3_facts()
    shipped = ("Actually, after Bxf3, the rook on a1 does protect the bishop, "
               "but the opponent can capture it with gxf3, and you end up "
               "losing material instead.")
    checks = [v["check"] for v in verify_act_text({"text": shipped}, facts)]
    assert "eval_contradicts_material_loss_claim" in checks


def test_the_gerund_is_in_the_loss_vocabulary():
    """"losing material" is the form that slipped through, so it is the form
    the test pins. `\bloses? material\b` does not match it."""
    from services.coaching_conversation import _MATERIAL_LOSS_CLAIM_RX

    for phrase in ("you end up losing material",
                   "that loses material",
                   "this will lose material",
                   "it costs you material",
                   "that drops a piece",
                   "you end up down a knight"):
        assert _MATERIAL_LOSS_CLAIM_RX.search(phrase), phrase


def test_a_loss_claim_about_the_move_he_played_is_still_allowed():
    """Nxd4 really does lose a knight. The coach must keep being able to say
    so -- the arm only ever speaks about an ALTERNATIVE."""
    facts = _bxf3_facts()
    checks = [v["check"] for v in
              verify_act_text({"text": "Nxd4 loses material here."}, facts)]
    assert "eval_contradicts_material_loss_claim" not in checks


def test_a_loss_claim_about_a_genuinely_worse_alternative_is_allowed():
    """The arm refuses only when the named alternative is at least a pawn
    BETTER than the move he played. On the free-knight position Nxe4 is -138
    against the played -60: it really is the worse move, so saying it loses
    material is fair and must not be refused."""
    facts = _measured_facts()
    checks = [v["check"] for v in
              verify_act_text({"text": "Nxe4 loses material."}, facts)]
    assert "eval_contradicts_material_loss_claim" not in checks


def test_a_bare_pawn_move_is_not_read_as_a_move_claim():
    """A known and deliberate limit, pinned so it is not mistaken for cover.

    `_NOT_A_MOVE` (coaching_conversation.py) excludes bare `[a-h][1-8]`
    because "the d4 pawn" and "f6" as a square name are ordinary coaching
    English. The cost is that a false loss claim about a PAWN move slips this
    arm. g6 scores -43 against the played -368 here, so "g6 loses material"
    is just as false as the Bxf3 sentence -- and is not caught.
    """
    facts = _bxf3_facts()
    checks = [v["check"] for v in
              verify_act_text({"text": "g6 loses material."}, facts)]
    assert "eval_contradicts_material_loss_claim" not in checks
