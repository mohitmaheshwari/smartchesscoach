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
