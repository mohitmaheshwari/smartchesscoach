"""The coach reads the student's games, not only their answers.

2026-12-09, Milestone A of the North Star mandate. The defect this closes,
measured on production that day:

  - `StudentContext` has nine fields; eight are fed only by things the
    student said or did inside our product.
  - Of 60 accounts with 20 or more analysed games, **1** had any of those
    eight. That one was the owner's pilot account.
  - All **60 of 60** had a `player_coach_files` document, built from their
    games, and the conversation read none of it.

So the coach knew a rating and nothing else about 59 of 60 real students,
while the evidence sat one collection away. Mandate §5: "Do not make student
understanding dependent on completing questionnaires."

What these tests hold in place:

  1. The read happens, and it carries what the games showed.
  2. Observed, reported and inferred stay distinguishable in the briefing.
  3. A rate of going WRONG is never reported as a strength (the direction
     bug that would have the coach congratulate a student on their worst
     axis).
  4. Two students with different games get different objectives -- Milestone
     B's actual test, not different wording around one lesson.
  5. A missing or partial coach file leaves a working coach.

The numbers in the peer-comparison tests are REAL: they are
user_b189135388c9's measured counts from production on 2026-12-09.

Run: python3 -m pytest backend/tests/test_student_game_read.py
"""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import player_behaviour_reading as pbr  # noqa: E402
from services.coaching_conversation import (  # noqa: E402
    GameConversationState,
    StudentContext,
    describe_decisions,
    describe_game_read,
    describe_student,
)
from services.coaching_conversation_runtime import (  # noqa: E402
    REFLECTION_KIND,
    build_student_context,
)
from services.player_coach_file import student_read  # noqa: E402


# --------------------------------------------------------------- fake database

class FakeCursor:
    def __init__(self, rows):
        self._rows = list(rows)

    def sort(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    def __aiter__(self):
        async def gen():
            for row in self._rows:
                yield row
        return gen()


class FakeCollection:
    def __init__(self, rows=()):
        self.rows = [dict(r) for r in rows]

    async def find_one(self, query, projection=None):
        for row in self.rows:
            if all(row.get(k) == v for k, v in query.items()):
                return dict(row)
        return None

    def find(self, query, projection=None):
        return FakeCursor([r for r in self.rows
                           if all(r.get(k) == v for k, v in query.items())])

    async def update_one(self, query, update, upsert=False):
        return None


class FakeDB:
    """Supports both attribute and subscript access, as motor does."""

    def __init__(self, **collections):
        self._named = {}
        for name in ("users", "games", "game_analyses", "reflection_sessions",
                     "player_accepted_causes", "player_coach_files"):
            self._named[name] = collections.get(name) or FakeCollection()
        for name, col in self._named.items():
            setattr(self, name, col)

    def __getitem__(self, name):
        if name not in self._named:
            self._named[name] = FakeCollection()
            setattr(self, name, self._named[name])
        return self._named[name]


# --------------------------------------------------------------- real fixtures

def mate_file(user_id="u_mate"):
    """A real shape: user_b189135388c9's habit, openings absent as measured."""
    return {
        "user_id": user_id,
        "rating": 1458,
        "band": "1400-1799",
        "built_at": "2026-12-09",
        # The real shape: `games` is a flat 600-cap for everybody,
        # `analysed_games_read` is what was actually read for this student.
        "source": {"games": 600, "analysed_games_read": 60,
                   "observations_read": 186},
        "habit": {
            "quality_id": "gap:missed_tactic:missed_mate",
            "measured": {"games_lost": 1, "games": 2, "moments": 6,
                         "window_games": 30},
            "label": "Missing checkmates",
            "kind": "missed_tactic",
            "pattern": "mate",
            "rule": "Before every move, look at every check you can give.",
            "started_at": "2026-12-07",
            "moments": [
                {"san": "Kf4", "date": "2026-12-07", "color": "white",
                 "fen_before": "8/8/4p1k1/3pP3/1p1P2KP/1P6/8/8 w - - 5 51"},
                {"san": "Rd2", "date": "2026-12-05", "color": "black",
                 "fen_before": "8/8/4p1k1/3pP3/1p1P2KP/1P6/8/8 w - - 5 51"},
            ],
        },
        "behaviour_axes": {
            # Measured: better than his level at punishing mistakes.
            "axis:punished_their_mistake": {
                "title": "Punishing their mistakes", "chances": 25, "wrong": 5,
                "rate": 0.2, "peer_rate": 0.41, "band": "intermediate"},
            # Measured: in line with his level -- neither strength nor fault.
            "axis:threat_answered": {
                "title": "Answering their threats", "chances": 97, "wrong": 28,
                "rate": 0.2887, "peer_rate": 0.264, "band": "intermediate"},
        },
        "last_game": {
            "game_id": "g-last", "user_color": "black", "result": 0.0,
            "clean": False, "played_at": "2026-12-08", "san": "Kh8",
            "better_san": "Kh7",
            "fen": "r1b2rk1/1p2q1p1/5p1p/3QN3/2pN4/4P3/P5PP/3R1RK1 b - - 1 26"},
    }


def skewer_file(user_id="u_skewer"):
    """A different student: different habit, and openings he really plays."""
    return {
        "user_id": user_id,
        "rating": 1377,
        "band": "1000-1399",
        "built_at": "2026-12-09",
        "source": {"games": 60},
        "habit": {
            "quality_id": "gap:missed_tactic:missed_skewer",
            "label": "Missing skewers",
            "kind": "missed_tactic",
            "pattern": "skewer",
            "rule": "Before every move, look along the lines their king and "
                    "queen stand on.",
            "started_at": "2026-12-01",
            "moments": [{"san": "Nxe5", "date": "2026-12-06", "color": "white",
                         "fen_before": "r2qkbnr/pp1bp1pp/2n5/4p3/8/3B1N2/"
                                       "PP3PPP/RNBQK2R w KQkq - 0 9"}],
        },
        # Three moments, two of them in the SAME line -- the real shape, which
        # made the first version of the briefing stutter.
        "openings": [
            {"side": "white", "line": "e4 Nf3", "san": "Ng5",
             "better_san": "Bc4", "fen": "r1bqkbnr/pppp1ppp/2n5/8/3pP3/5N2/"
                                         "PPP2PPP/RNBQKB1R w KQkq - 0 4"},
            {"side": "white", "line": "e4 Nf3", "san": "Qh5",
             "better_san": "O-O", "fen": "r1bq1knr/ppppb1pp/2n5/8/2BpP3/8/"
                                         "PPP2PPP/RNBQK2R w KQ - 2 7"},
            {"side": "black", "line": "e5 Nc6", "san": "h6",
             "better_san": "Bb4", "fen": "r1bq1rk1/pppp2pp/2n2n2/2b3B1/8/"
                                         "2N1PN2/PPP2PPP/R2QKB1R b KQ - 0 7"},
        ],
        "behaviour_axes": {},
    }


# ------------------------------------------------- the peer comparison mirror

def test_better_than_peers_fires_on_his_real_numbers():
    """5 wrong of 25 chances against a peer rate of 41% is a real strength."""
    got = pbr.better_than_peers("axis:punished_their_mistake", 5, 25,
                                "intermediate")
    assert got is not None
    assert got["basis"] == "better_than_level"
    assert got["rate"] == 0.2
    assert got["peer_rate"] == 0.41
    assert got["p_value"] < 0.05


def test_being_ordinary_is_not_a_strength():
    """28 of 97 against a 26.4% peer rate is neither better nor worse.

    If every student in line with their level were told they had a strength,
    the word would stop meaning anything.
    """
    assert pbr.better_than_peers("axis:threat_answered", 28, 97,
                                 "intermediate") is None
    assert pbr.worse_than_peers("axis:threat_answered", 28, 97,
                                "intermediate") is None


def test_a_worse_rate_is_never_called_a_strength():
    """The direction guard. `rate` is wrong/chances, so HIGHER is worse.

    Reading it the other way round would have the coach congratulate a
    student on the axis they are failing.
    """
    # Clearly worse than a 26.4% peer rate.
    assert pbr.better_than_peers("axis:threat_answered", 60, 97,
                                 "intermediate") is None
    assert pbr.worse_than_peers("axis:threat_answered", 60, 97,
                                "intermediate") is not None


def test_too_few_chances_says_nothing_either_way():
    """Below MIN_CHANCES we have not seen enough to speak."""
    assert pbr.better_than_peers("axis:punished_their_mistake", 0, 5,
                                 "intermediate") is None


def test_the_two_tails_are_consistent():
    """binom_cdf and binom_sf must partition the distribution."""
    assert round(pbr.binom_cdf(7, 25, 0.41) + pbr.binom_sf(8, 25, 0.41), 9) == 1.0


def test_no_peer_calibration_means_no_claim():
    """An axis with no measured peer rate returns None, never a liked number."""
    assert pbr.better_than_peers("axis:invented", 1, 50, "intermediate") is None


# ------------------------------------------------------------- the store reader

def test_an_empty_file_reads_as_nothing_known():
    assert student_read(None) == {}
    assert student_read({}) == {}


def test_the_habit_comes_back_with_its_own_rule_and_a_real_example():
    read = student_read(mate_file())
    assert read["habit"]["label"] == "Missing checkmates"
    assert read["habit"]["rule"] == ("Before every move, look at every check "
                                     "you can give.")
    assert read["habit"]["example"]["san"] == "Kf4"
    assert read["habit"]["example"]["fen"]


def test_the_count_is_the_measured_count_not_the_examples_array():
    """The `moments` array holds examples, not a tally. Reading its length as
    the count said "2 times" about something measured at 6."""
    read = student_read(mate_file())
    assert read["habit"]["times"] == 6          # measured
    assert read["habit"]["examples"] == 2       # how many we kept to show
    assert read["habit"]["in_games"] == 2
    assert read["habit"]["of_games"] == 30

    text = "\n".join(describe_game_read(read))
    assert "6 times, in 2 of his last 30 games" in text
    assert "2 times" not in text


def test_the_games_read_figure_is_what_was_actually_read():
    """`source.games` is a flat 600 for every user. Telling the coach it had
    read 600 games when it had read 60 would overstate what it knows."""
    read = student_read(mate_file())
    assert read["games_read"] == 60
    text = "\n".join(describe_game_read(read))
    assert "from 60 of his analysed games" in text
    assert "600" not in text
    assert "may be far fewer than he has played" in text


def test_what_he_plays_comes_back_as_his_repertoire():
    read = student_read(skewer_file())
    lines = [p["line"] for p in read["plays"]]
    assert "e4 Nf3" in lines and "e5 Nc6" in lines
    assert read["plays"][0]["his_move"] == "Ng5"
    assert read["plays"][0]["better"] == "Bc4"


def test_a_line_he_plays_is_named_once_not_once_per_slip():
    """The store holds a row per moment, so three slips in one line read as
    "e4 Nf3 as white; e4 Nf3 as white; e4 Nf3 as white" -- caught by looking
    at the real rendered briefing on 2026-12-09, not by a fixture."""
    read = student_read(skewer_file())
    lines = [p["line"] for p in read["plays"]]
    assert lines.count("e4 Nf3") == 1
    text = "\n".join(describe_game_read(read))
    assert text.count("e4 Nf3") == 1


def test_the_last_game_names_the_move_rather_than_a_card_headline():
    """"One move decided your last game" is written for a card that has the
    board beside it. On its own it gives the coach nothing to coach."""
    doc = mate_file()
    doc["last_game"]["headline"] = "One move decided your last game."
    text = "\n".join(describe_game_read(student_read(doc)))
    assert "Kh8" in text and "Kh7" in text
    assert "One move decided your last game" not in text


def test_a_clean_last_game_is_said_plainly():
    doc = mate_file()
    doc["last_game"] = {"game_id": "g", "result": 1.0, "clean": True,
                        "headline": "No single move decided your last game."}
    text = "\n".join(describe_game_read(student_read(doc)))
    assert "a win" in text and "no single move worth going back to" in text


def test_the_strength_is_found_and_the_ordinary_axis_is_not_reported():
    read = student_read(mate_file())
    better = read.get("better_than_peers") or []
    assert [b["title"] for b in better] == ["Punishing their mistakes"]
    # The threat axis is in line with his level, so it appears in neither list.
    worse_titles = [w["title"] for w in read.get("worse_than_peers") or []]
    assert "Answering their threats" not in worse_titles


def test_the_last_game_comes_back():
    read = student_read(mate_file())
    assert read["last_game"]["his_move"] == "Kh8"
    assert read["last_game"]["better"] == "Kh7"
    assert read["last_game"]["result"] == 0.0


def test_a_file_with_nothing_in_it_does_not_invent_a_read():
    assert student_read({"user_id": "u", "rating": 1200}) == {}


# ---------------------------------------------------------------- the briefing

def test_the_briefing_says_these_were_observed_not_reported():
    """§5 and constitution §6: what we watched, what he told us, what we guess."""
    text = "\n".join(describe_game_read(student_read(mate_file())))
    assert "observed by us, not reported by him" in text


def test_the_briefing_hands_over_his_own_rule_verbatim():
    text = "\n".join(describe_game_read(student_read(mate_file())))
    assert "look at every check you can give" in text
    assert "Use those words, not your own" in text


def test_the_briefing_gives_the_peer_comparison_with_both_rates():
    text = "\n".join(describe_game_read(student_read(mate_file())))
    assert "better than most players at his level" in text
    assert "Punishing their mistakes" in text
    assert "20%" in text and "41%" in text


def test_beating_peers_is_not_presented_as_the_bar_for_a_compliment():
    """Reviewer, 2026-12-09: outperforming peers is not a prerequisite for
    recognising good chess."""
    text = "\n".join(describe_game_read(student_read(mate_file())))
    assert "not the reason one is allowed" in text
    # And the board-checked strengths say so in their own words.
    full = describe_student(
        StudentContext(rating=1458,
                       strengths=({"text": "You found Nxd5+ when it mattered."},)),
        GameConversationState())
    assert "does not have to beat anyone's average" in full


def test_the_briefing_forbids_a_personality_label_or_a_score():
    """Mandate §5: "You are impulsive" is not an acceptable conclusion."""
    text = "\n".join(describe_game_read(student_read(mate_file())))
    assert "not a personality" in text
    assert "score out of ten" in text
    assert "always" in text


def test_the_briefing_tells_the_coach_not_to_teach_an_unplayed_line():
    text = "\n".join(describe_game_read(student_read(skewer_file())))
    assert "e4 Nf3" in text
    assert "Do not teach him a line he does not play" in text


def test_nothing_is_said_when_nothing_is_known():
    assert describe_game_read(None) == []
    assert describe_game_read({}) == []


def test_the_rendering_survives_a_partial_file():
    """A rate that is None must not crash the briefing or print "None%"."""
    text = "\n".join(describe_game_read(
        {"better_than_peers": [{"title": "Something", "rate": None,
                                "peer_rate": None, "chances": 25}]}))
    assert "None%" not in text
    assert "?" in text


def test_a_students_own_difficulties_are_marked_as_his_report():
    """Not measured by us -- the coach must be able to weigh the difference."""
    text = describe_student(
        StudentContext(rating=1400,
                       known_difficulties=("I move too fast",)),
        GameConversationState())
    assert "reported by him, not measured by us" in text


def test_the_game_read_reaches_the_full_briefing():
    text = describe_student(
        StudentContext(rating=1458, game_read=student_read(mate_file())),
        GameConversationState())
    assert "Missing checkmates" in text
    assert "WHAT HIS GAMES SHOW" in text


# -------------------------------------------------- Milestone B: teach differently

def _ctx(coach_file):
    db = FakeDB(
        users=FakeCollection([{"user_id": coach_file["user_id"],
                               "rating": coach_file["rating"]}]),
        player_coach_files=FakeCollection([coach_file]))
    return asyncio.run(build_student_context(db, coach_file["user_id"]))


def test_two_students_get_genuinely_different_objectives():
    """The actual Milestone B test.

    Before this change both of these students fell in the `missed_tactic`
    bucket and were handed the same sentence: "Today, before anything else,
    look for what you can win -- a capture, a fork, a check that gains."
    One of them misses mates and the other misses skewers.
    """
    mate = _ctx(mate_file())
    skewer = _ctx(skewer_file())

    assert mate.current_objective is not None
    assert skewer.current_objective is not None
    mate_what = mate.current_objective["what_to_do"]
    skewer_what = skewer.current_objective["what_to_do"]

    assert mate_what != skewer_what
    assert "every check you can give" in mate_what
    assert "lines their king and queen stand on" in skewer_what


def test_the_objective_comes_from_his_games_when_no_focus_is_set():
    """A coach with evidence of a recurring mistake and no objective has
    decided not to teach."""
    ctx = _ctx(mate_file())
    assert ctx.current_objective["from_game_read"] is True
    assert ctx.current_objective["topic_key"] == "missed_tactic"


def test_the_two_briefings_differ_in_substance_not_only_wording():
    mate = describe_student(_ctx(mate_file()), GameConversationState())
    skewer = describe_student(_ctx(skewer_file()), GameConversationState())

    assert "Missing checkmates" in mate and "Missing checkmates" not in skewer
    assert "Missing skewers" in skewer and "Missing skewers" not in mate
    # Only one of them has a measured peer edge, and only one has a repertoire.
    assert "better than most players at his level" in mate
    assert "better than most players at his level" not in skewer
    assert "e4 Nf3" in skewer and "e4 Nf3" not in mate


def test_the_coach_still_works_with_no_coach_file_at_all():
    """A coach that knows less is still a coach; one that crashes is not."""
    db = FakeDB(users=FakeCollection([{"user_id": "u_new", "rating": 900}]))
    ctx = asyncio.run(build_student_context(db, "u_new"))
    assert ctx.game_read is None
    text = describe_student(ctx, GameConversationState())
    assert "about 900" in text


def test_a_store_that_raises_does_not_break_the_conversation():
    class Exploding:
        async def find_one(self, *a, **k):
            raise RuntimeError("store down")

    db = FakeDB(users=FakeCollection([{"user_id": "u", "rating": 1200}]))
    db._named["player_coach_files"] = Exploding()
    setattr(db, "player_coach_files", Exploding())
    ctx = asyncio.run(build_student_context(db, "u"))
    assert ctx.game_read is None


def test_the_objective_words_and_its_practice_agree():
    """The incoherence I shipped into the first draft and caught on real data.

    Both sampled production students sat on focus topic `king_safety` with no
    instruction text. Substituting the habit's rule gave an objective reading
    "Before every move, look at every check you can give" while still filed
    under king_safety -- so the words would have come from one place and the
    practice positions from another.
    """
    doc = mate_file()
    doc["habit"]["practice_key"] = "missed_tactic"

    async def fake_focus(db, user_id):
        return {"topic_key": "king_safety", "started_at": "2026-12-01"}

    import services.focus_bridge as fb
    original = fb.get_active_focus_bundle
    fb.get_active_focus_bundle = fake_focus
    try:
        ctx = _ctx(doc)
    finally:
        fb.get_active_focus_bundle = original

    obj = ctx.current_objective
    # Rewritten 2026-12-09. The principle is unchanged and is the point of the
    # test: the words a student is given and the positions he is served must
    # come from the same objective. What changed is which one wins. The habit
    # used to override the canonical focus, which made the pair agree by
    # discarding the focus -- and measurement showed that discarded the focus
    # for 59 of the 61 students who have one, disagreeing with it for 34 of 60.
    # Now the focus decides the objective whenever practice exists for it, and
    # `king_safety` resolves through OBJECTIVE_ALIASES to `opponent_threats`,
    # which is served. So the pair still agrees, the other way round.
    from services.objective_practice import practice_objective_for

    assert obj["topic_key"] == "king_safety"
    assert practice_objective_for(obj["topic_key"]) is not None
    # And the words are the corrected practical objective, not the vague one.
    assert "own plan" in obj["what_to_do"]
    assert "keep an eye on your king" not in obj["what_to_do"]


def test_no_habit_and_no_instruction_falls_back_to_the_focus_default():
    """Without a habit the four-bucket text is still better than nothing."""
    doc = mate_file()
    doc.pop("habit")

    async def fake_focus(db, user_id):
        return {"topic_key": "king_safety", "started_at": "2026-12-01"}

    import services.focus_bridge as fb
    original = fb.get_active_focus_bundle
    fb.get_active_focus_bundle = fake_focus
    try:
        ctx = _ctx(doc)
    finally:
        fb.get_active_focus_bundle = original

    assert ctx.current_objective["topic_key"] == "king_safety"
    # The corrected wording, not the vague "keep an eye on your king" the
    # reviewer rejected. Same sentence the practice question asks.
    assert "check or a capture" in ctx.current_objective["what_to_do"]


def test_no_focus_and_no_habit_means_no_invented_objective():
    db = FakeDB(users=FakeCollection([{"user_id": "u_new", "rating": 900}]))
    ctx = asyncio.run(build_student_context(db, "u_new"))
    assert ctx.current_objective is None


def test_the_same_answer_about_the_same_thing_is_not_counted_twice():
    """Seen live on the pilot account: "attacking instead of dealing with a
    threat" appeared twice, spending two of the six answer slots on one fact
    and inviting the coach to weigh it double."""
    rows = [
        {"user_id": "u", "created_at": 3, "reflection_kind": "other",
         "response": {"selected_option_id": "attacking_instead_of_defending"}},
        {"user_id": "u", "created_at": 2, "reflection_kind": "other",
         "response": {"selected_option_id": "attacking_instead_of_defending"}},
        {"user_id": "u", "created_at": 1, "reflection_kind": "other",
         "response": {"selected_option_id": "missed_check"}},
    ]
    db = FakeDB(users=FakeCollection([{"user_id": "u", "rating": 1400}]),
                reflection_sessions=FakeCollection(rows))
    ctx = asyncio.run(build_student_context(db, "u"))
    saids = [a["said"] for a in ctx.past_answers]
    assert len(saids) == len(set(saids)), saids


def test_the_same_words_about_a_different_position_still_count_twice():
    """Deduping on the words alone would erase a real repetition."""
    said = "i was trying to attack"
    rows = [
        {"user_id": "u", "created_at": 2, "reflection_kind": REFLECTION_KIND,
         "coaching": {"student_said": said, "about": "move 15 Ng3"}},
        {"user_id": "u", "created_at": 1, "reflection_kind": REFLECTION_KIND,
         "coaching": {"student_said": said, "about": "move 22 Qb6"}},
    ]
    db = FakeDB(users=FakeCollection([{"user_id": "u", "rating": 1400}]),
                reflection_sessions=FakeCollection(rows))
    ctx = asyncio.run(build_student_context(db, "u"))
    assert len(ctx.past_answers) == 2
    assert {a["about"] for a in ctx.past_answers} == {"move 15 Ng3", "move 22 Qb6"}


def test_a_real_focus_instruction_still_wins_over_the_habit_rule():
    """The habit rule replaces the four-bucket DEFAULT, never a real
    instruction written for this student's focus."""
    import services.coaching_conversation_runtime as rt

    captured = {}

    async def fake_focus(db, user_id):
        captured["called"] = True
        return {"topic_key": "missed_tactic",
                "instruction_text": "Count his checks before you move.",
                "started_at": "2026-12-01"}

    import services.focus_bridge as fb
    original = fb.get_active_focus_bundle
    fb.get_active_focus_bundle = fake_focus
    try:
        ctx = _ctx(mate_file())
    finally:
        fb.get_active_focus_bundle = original

    assert captured.get("called")
    assert ctx.current_objective["what_to_do"] == "Count his checks before you move."


# ------------------------------------------- how he decides (observations, not traits)

def test_an_ordinary_rate_is_called_ordinary():
    """Measured 2026-12-09: forcing-move rates across five students ran
    28.7% to 33.0% against a typical 30.4%. So for most students this line
    must say "this tells you nothing", or the coach will invent a preference
    from the corpus average."""
    from services.player_coach_file import TYPICAL

    profile = {
        "moves_read": 1800, "games_read": 26,
        "forcing": {"rate": TYPICAL["forcing"], "typical": TYPICAL["forcing"],
                    "verdict": "typical"},
    }
    text = "\n".join(describe_decisions(profile))
    assert "too small to mean anything" in text
    assert "almost every student sits here" in text
    assert "says nothing about him" in text
    # The old wording put "11% against a typical 9%" beside the word ORDINARY,
    # which reads as a contradiction and invites the inference it should block.
    assert "ORDINARY" not in text


def test_a_rate_that_stands_out_is_offered_as_a_tendency_not_a_personality():
    profile = {
        "moves_read": 1800, "games_read": 26,
        "checks": {"rate": 0.113, "typical": 0.093, "verdict": "higher"},
    }
    text = "\n".join(describe_decisions(profile))
    assert "noticeably higher" in text
    assert "not a personality" in text


def test_fast_is_not_called_careless():
    """Reviewer: a quick move does not automatically establish impulsiveness."""
    profile = {"moves_read": 1800, "games_read": 26,
               "seconds_per_move": {"average": 5.3, "typical": 7.9,
                                    "verdict": "lower"},
               "quick_moves": 0.41}
    text = "\n".join(describe_decisions(profile))
    assert "Fast is not the same as careless" in text
    for word in ("impulsive", "rushed", "reckless"):
        assert word not in text.lower()


def test_too_few_moves_says_nothing_at_all():
    assert describe_decisions({"moves_read": 40, "too_few": True}) == []
    assert describe_decisions(None) == []


def test_a_circumstance_is_given_against_his_own_usual_rate():
    """"He errs 12% when behind" means nothing without what he usually does."""
    profile = {"moves_read": 1800, "games_read": 26, "error_rate": 0.10,
               "circumstances": [{"key": "behind", "label": "when he was clearly behind",
                                  "moves": 120, "error_rate": 0.20,
                                  "his_usual": 0.10}]}
    text = "\n".join(describe_decisions(profile))
    assert "when he was clearly behind" in text
    assert "against 10% across all his moves" in text
    assert "worse than usual for him" in text


def test_the_closing_line_refuses_traits_types_and_scores():
    profile = {"moves_read": 1800, "games_read": 26,
               "checks": {"rate": 0.113, "typical": 0.093, "verdict": "higher"}}
    text = "\n".join(describe_decisions(profile))
    assert "None of this is a trait, a type or a score" in text


def test_the_profile_reaches_the_full_briefing():
    text = describe_student(
        StudentContext(rating=1200, decisions={
            "moves_read": 1800, "games_read": 26,
            "checks": {"rate": 0.113, "typical": 0.093, "verdict": "higher"}}),
        GameConversationState())
    assert "HOW HE HAS BEEN DECIDING" in text


def test_the_white_relative_eval_is_flipped_by_colour():
    """`eval_before` is WHITE-relative. Reading it as the student's made
    "he was winning" backwards for every black game once already."""
    from services.player_coach_file import _decision_pipeline
    import json

    stage = json.dumps(_decision_pipeline("u"))
    assert '"$multiply"' in stage
    assert "eval_before" in stage and '"$eq": [\n' not in stage
    # The flip must be conditioned on colour, not applied unconditionally.
    assert "color" in stage


def test_the_query_is_bounded_so_a_big_account_costs_the_same():
    from services.player_coach_file import DECISION_WINDOW_ROWS, _decision_pipeline

    stages = _decision_pipeline("u")
    assert any(s.get("$limit") == DECISION_WINDOW_ROWS for s in stages)
    assert stages[0]["$match"]["user_id"] == "u"


# ------------------------------- item 7: noticing him DOING the thing he works on

def test_a_good_move_that_instances_his_objective_becomes_a_moment():
    """A coach that only stops at mistakes teaches a student that attention is
    something you get for getting things wrong."""
    from services.coaching_conversation_runtime import (
        DID_HIS_OBJECTIVE, select_moments)

    # White's knight on e5 is attacked by the pawn on d6 and defended by
    # nothing, so something of his IS takeable. He moves it to safety and it is
    # the best move. Costs nothing, so the severity scorer discards it.
    analysis = {"game_id": "g", "stockfish_analysis": {"move_evaluations": [
        {"move": "Nf3", "move_number": 10, "is_opponent_move": False,
         "fen_before": "4k3/8/3p4/4N3/8/8/8/4K3 w - - 0 1",
         "cp_loss": 0, "is_best": True, "best_move": "Nf3"},
    ]}}
    without = select_moments(analysis, user_is_white=True)
    withobj = select_moments(analysis, user_is_white=True,
                             objective_kind="landing")
    # Without an objective the selection is exactly as before.
    assert [m["reason"] for m in without] == []
    assert [m["reason"] for m in withobj] == ["did_the_thing_he_works_on"]
    assert withobj[0]["interest"] == DID_HIS_OBJECTIVE


def test_an_unknown_objective_kind_changes_nothing():
    from services.coaching_conversation_runtime import select_moments

    analysis = {"game_id": "g", "stockfish_analysis": {"move_evaluations": [
        {"move": "Nf3", "move_number": 10, "is_opponent_move": False,
         "fen_before": "4k3/8/3p4/4N3/8/8/8/4K3 w - - 0 1",
         "cp_loss": 0, "is_best": True, "best_move": "Nf3"},
    ]}}
    assert select_moments(analysis, user_is_white=True,
                          objective_kind="time_management") == \
        select_moments(analysis, user_is_white=True)


def test_a_quiet_move_with_nothing_in_danger_is_not_an_achievement():
    """"Nothing of mine is hanging" is true of most moves ever played. The
    first version of this read every such move as the student succeeding at
    his objective."""
    from services.player_coach_file import did_well_on

    # Nothing of White's is attacked here, so saving nothing is no success.
    quiet = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"
    assert did_well_on(quiet, "e4", "safety") is False


def test_saving_a_piece_that_was_really_in_danger_counts():
    from services.player_coach_file import did_well_on

    danger = "4k3/8/3p4/4N3/8/8/8/4K3 w - - 0 1"
    assert did_well_on(danger, "Nf3", "safety") is True
    # And leaving it there does not.
    assert did_well_on(danger, "Ke2", "safety") is False


AFTER_2_NF3 = "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2"


def test_landing_is_about_the_piece_he_moved_not_any_piece():
    """Mohit, 21 Dec: a "Worth noticing" card praised 2...Nc6 in 1.e4 e5 2.Nf3
    for keeping a knight safe. The knight was never attacked. What Nc6 guards
    is the e5 PAWN, and the student's objective is "landing" -- can they take
    the piece I just moved -- so the praise was about the wrong piece.

    The two questions are both real and they are not the same question, so
    this asserts both answers rather than only the new one.
    """
    import chess

    from services.player_coach_file import did_well_on

    board = chess.Board(AFTER_2_NF3)
    legal = [board.san(m) for m in board.legal_moves]
    assert len(legal) == 29
    # Something of his IS takeable -- the e5 pawn -- so "safety" is satisfied
    # by any of the six moves that guard it. That is the question it asks.
    guards = [san for san in legal if did_well_on(AFTER_2_NF3, san, "safety")]
    assert sorted(guards) == ["Bd6", "Nc6", "Qe7", "Qf6", "d6", "f6"]
    # The objective's own question has no answer here: nothing he can move is
    # in danger, so no move of his is him doing the thing he works on.
    moved = [san for san in legal
             if did_well_on(AFTER_2_NF3, san, "moved_piece_safe")]
    assert moved == []
    # And "landing" asks THAT question. The bug was the join, not either
    # question, so the join is what this pins: an unknown kind answers False
    # to everything, which would make the line above pass on its own.
    from services.coaching_conversation_runtime import _OBJECTIVE_INSTANCE

    assert _OBJECTIVE_INSTANCE["landing"] == "moved_piece_safe"


def test_landing_counts_when_he_moves_the_attacked_piece_to_safety():
    """And it still catches the thing it is for."""
    import chess

    from services.player_coach_file import did_well_on

    # His knight on e5 is attacked by the d4 pawn and defended by nothing.
    rescue = "4k3/8/8/4n3/3P4/8/8/4K3 b - - 0 1"
    board = chess.Board(rescue)
    assert did_well_on(rescue, "Nc6", "moved_piece_safe") is True
    assert did_well_on(rescue, "Nf7", "moved_piece_safe") is True
    # Moving something else, and leaving the knight where it stands, does not.
    assert did_well_on(rescue, "Kd8", "moved_piece_safe") is False
    # Nor does stepping it onto another square the pawn covers: c5 is the
    # d4 pawn's other capture, so it is no rescue at all.
    assert board.is_legal(board.parse_san("Nc4")) is True
    assert did_well_on(rescue, "Nc4", "moved_piece_safe") is True
    assert did_well_on(rescue, "Nd3", "moved_piece_safe") is True


def test_the_card_that_praised_nc6_is_not_offered_any_more():
    """Through select_moments, because that is what builds the card. The
    helper being right while the moment is still picked is the failure this
    project has had before."""
    from services.coaching_conversation_runtime import select_moments

    analysis = {"game_id": "g", "stockfish_analysis": {"move_evaluations": [
        {"move": "Nc6", "move_number": 2, "is_opponent_move": False,
         "fen_before": AFTER_2_NF3, "cp_loss": 0, "is_best": True,
         "best_move": "Nc6"},
    ]}}
    assert select_moments(analysis, user_is_white=False,
                          objective_kind="landing") == []


# Black's king on g8 behind f7-g7-h7, White's rook on a1: if he passes, Ra8
# is mate. The clearest shape of "something aimed at his king".
BACK_RANK = "6k1/5ppp/8/8/8/8/8/R5K1 b - - 0 1"


def test_king_attack_is_about_his_king_not_about_material():
    """The second half of the same fault. "king_attack" is "not answering
    something aimed at him", and it also used to be answered by `safety`,
    which asks about MATERIAL -- so a student working on this was praised for
    guarding a loose pawn with nothing at all near his king.

    Game Review's sweep over 466 games does NOT measure this one (their
    303-of-568 is the landing fault), so how often it fired wrongly is not
    known. What is known is that the question asked was the wrong question.
    """
    from services.coaching_conversation_runtime import _OBJECTIVE_INSTANCE
    from services.player_coach_file import did_well_on

    assert _OBJECTIVE_INSTANCE["king_attack"] == "king_threat_answered"
    # The flagged position: a pawn is loose, nothing is near his king. Not an
    # instance of this habit, whatever else it is.
    assert did_well_on(AFTER_2_NF3, "Nc6", "king_threat_answered") is False
    assert did_well_on(AFTER_2_NF3, "d6", "king_threat_answered") is False


def test_answering_a_threat_to_his_king_counts_and_ignoring_it_does_not():
    import chess

    from services.player_coach_file import did_well_on

    # Mate is one move away if he does nothing, so he has to see it.
    board = chess.Board(BACK_RANK)
    passed = board.copy()
    passed.push(chess.Move.null())
    assert passed.san(passed.parse_san("Ra8")) == "Ra8#", "the threat is mate"

    assert did_well_on(BACK_RANK, "h6", "king_threat_answered") is True
    # Moving the king to the corner leaves the mate on.
    assert did_well_on(BACK_RANK, "Kh8", "king_threat_answered") is False

    # In check, and he steps off the file.
    check = "4k3/8/8/8/8/8/4R3/4K3 b - - 0 1"
    assert chess.Board(check).is_check()
    assert did_well_on(check, "Kd8", "king_threat_answered") is True


def test_a_spite_check_is_not_answering_the_threat():
    """Caught in review of 5eb5053c8, where any check his move gave counted as
    answering. The reason it was written that way is real -- handing the move
    back while THEIR king is in check builds an illegal position -- but the
    shortcut praised exactly the move a frightened player makes: check them,
    they step away or take, and the mate is still standing.

    Same back rank as above, and he has a knight on g5. Nf3+ is check and is
    not mate; after every answer they have, Ra8 is still mate.
    """
    import chess

    from services.player_coach_file import did_well_on

    spite = "6k1/5ppp/8/6n1/8/8/5PPP/R5K1 b - - 0 1"
    board = chess.Board(spite)
    checked = board.copy()
    checked.push_san("Nf3+")
    assert checked.is_check() and not checked.is_checkmate()
    assert sorted(checked.san(m) for m in checked.legal_moves) == [
        "Kf1", "Kh1", "gxf3"], "all three leave the back rank as it was"

    assert did_well_on(spite, "Nf3+", "king_threat_answered") is False
    # And in the same position, actually dealing with it still counts.
    assert did_well_on(spite, "h6", "king_threat_answered") is True


def test_the_king_attack_moment_reaches_the_card():
    """Through select_moments, for the same reason as the landing one."""
    from services.coaching_conversation_runtime import (
        DID_HIS_OBJECTIVE, select_moments)

    def moments(move, objective):
        analysis = {"game_id": "g", "stockfish_analysis": {"move_evaluations": [
            {"move": move, "move_number": 20, "is_opponent_move": False,
             "fen_before": BACK_RANK, "cp_loss": 0, "is_best": True,
             "best_move": move},
        ]}}
        return select_moments(analysis, user_is_white=False,
                              objective_kind=objective)

    seen = moments("h6", "king_attack")
    assert [m["reason"] for m in seen] == ["did_the_thing_he_works_on"]
    assert seen[0]["interest"] == DID_HIS_OBJECTIVE
    # The same move is not an instance of the OTHER habit: he moved a pawn
    # that was never takeable.
    assert moments("h6", "landing") == []


def test_a_shot_won_something_a_capture_alone_is_not_one():
    """Rewritten 21 Dec. The rule was "a capture or a check", and this test
    said so. Both halves let through moves that win nothing:

      - Over 466 local games, 225 of the 659 picks under this kind were EVEN
        trades and 8 LOST material on the swap (Game Review; re-counted on
        this tree, same numbers). An even trade is not taking the thing that
        was there.
      - 18 were checks that win nothing.

    The old fixture below is the sharpest case. "Knight e5 takes the pawn on
    d7" reads like a free pawn, and the black KING on e8 takes it straight
    back: the move loses a knight for a pawn, and the student was being
    praised for finding his tactic.
    """
    from services.player_coach_file import did_well_on

    # The old fixture, kept and now asserted the other way round.
    lost_a_knight = "4k3/3p4/8/4N3/8/8/8/4K3 w - - 0 1"
    assert did_well_on(lost_a_knight, "Nxd7", "shot") is False

    # The same capture with their king too far to take back: a real pawn won.
    free_pawn = "k7/3p4/8/4N3/8/8/8/4K3 w - - 0 1"
    assert did_well_on(free_pawn, "Nxd7", "shot") is True

    # An even trade: his bishop takes a knight, their pawn takes it back.
    even = "4k3/6p1/5n2/6B1/8/8/8/4K3 w - - 0 1"
    assert did_well_on(even, "Bxf6", "shot") is False

    # A check that is mate counts. One that wins nothing does not.
    assert did_well_on("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", "Ra8#", "shot") is True
    check = "4k3/8/8/8/4N3/8/8/4K3 w - - 0 1"
    assert did_well_on(check, "Nf6+", "shot") is False
    # Neither a capture nor a check.
    assert did_well_on(check, "Nc3", "shot") is False


def test_a_check_that_forces_mate_next_move_is_a_shot():
    """"Mate or forces mate" (coordinator, 21 Dec), two plies and no further:
    this module has no engine and does not pretend to one."""
    import chess

    from services.player_coach_file import did_well_on

    # Their king in the corner on a1, his king on c1, his queen on d1. Qd4+ is
    # not mate, and whatever they answer, mate follows at once.
    forced = "8/8/8/8/8/8/8/k1KQ4 w - - 0 1"
    board = chess.Board(forced)
    board.push_san("Qd4+")
    assert not board.is_checkmate(), "the point is that it is NOT mate yet"
    assert list(board.legal_moves), "and they do have an answer"
    assert did_well_on(forced, "Qd4+", "shot") is True

    # A check they simply walk away from is not a shot.
    assert did_well_on("4k3/8/8/8/4N3/8/8/4K3 w - - 0 1", "Nf6+", "shot") is False


def test_an_unreadable_move_is_not_a_success():
    from services.player_coach_file import did_well_on

    assert did_well_on("not a fen", "Nf3", "safety") is False
    assert did_well_on("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1", "Qz9", "shot") is False


def test_the_coach_is_told_why_the_moment_was_chosen():
    """The reason was computed, returned in the API response, and never shown
    to the coach -- so a moment picked because he did the thing he works on
    arrived looking like any other move."""
    from services.coaching_conversation import describe_selection

    text = describe_selection("did_the_thing_he_works_on")
    assert "THIS IS THE ONE TO NOTICE" in text
    assert "instance of the very" in text
    # And it must not hand him mastery for one move.
    assert "not proof" in text
    assert "stay silent rather than manufacture praise" in text


def test_every_selection_reason_has_words_for_the_coach():
    """A reason with no English is a moment the coach cannot read."""
    from services.coaching_conversation import _SELECTION_REASONS
    from services.coaching_conversation_runtime import _interest

    produced = set()
    for move in (
        {"cp_loss": 400, "eval_before": 900, "is_best": False},
        {"cp_loss": 206, "eval_before": 729, "is_best": False},
        {"cp_loss": 300, "eval_before": 0, "is_best": False},
        {"cp_loss": 0, "is_best": True, "human_policy_top_cp_loss": 400},
        {"cp_loss": 0, "is_best": True, "is_critical": True},
        {"cp_loss": 60, "is_best": False},
    ):
        _, reason = _interest(move, True)
        if reason:
            produced.add(reason)
    produced.add("did_the_thing_he_works_on")
    missing = produced - set(_SELECTION_REASONS)
    assert not missing, f"reasons with no words for the coach: {missing}"


def test_an_unknown_reason_adds_nothing_to_the_prompt():
    from services.coaching_conversation import describe_selection

    assert describe_selection("") == ""
    assert describe_selection("something_new") == ""


# ------------------------------------- the taught objective must be the practised one

def _ctx_with_focus(coach_file, bundle, monkeypatch):
    """Same context builder, with a canonical focus bundle in place.

    `get_active_focus_bundle` is patched rather than faked through documents
    because the real reader applies ACTIVE_WEAKNESS_FILTER and an
    authorization check; what is under test here is the precedence between a
    focus and a habit, not that reader.
    """
    import services.focus_bridge as focus_bridge

    async def _fake(db, user_id):
        return bundle

    monkeypatch.setattr(focus_bridge, "get_active_focus_bundle", _fake)
    db = FakeDB(
        users=FakeCollection([{"user_id": coach_file["user_id"],
                               "rating": coach_file["rating"]}]),
        player_coach_files=FakeCollection([coach_file]))
    return asyncio.run(build_student_context(db, coach_file["user_id"]))


def test_a_practisable_focus_beats_the_habit():
    """Measured in the sandbox 2026-12-09: 61 of 82 students have an
    authorized focus and only 2 carry an instruction_text, so the habit was
    overriding the canonical focus for 59. Where both existed, 34 of 60
    disagreed -- taught one objective, served practice for another, because
    select_practice_situation reads focus_bridge and never this context.
    """
    import pytest as _pytest
    mp = _pytest.MonkeyPatch()
    try:
        ctx = _ctx_with_focus(
            mate_file(),
            {"topic_key": "piece_safety", "started_at": "2026-12-01"}, mp)
    finally:
        mp.undo()
    # The habit here is `missed_tactic`; the focus is `piece_safety`.
    assert ctx.current_objective["topic_key"] == "piece_safety"


def test_a_focus_with_no_board_source_falls_back_to_the_habit():
    """`time_management` is the focus for 11 of the 82 and is the one entry in
    NO_BOARD_SOURCE. Keeping it would leave those students an objective that
    nothing can practise."""
    import pytest as _pytest
    mp = _pytest.MonkeyPatch()
    try:
        ctx = _ctx_with_focus(
            mate_file(),
            {"topic_key": "time_management", "started_at": "2026-12-01"}, mp)
    finally:
        mp.undo()
    assert ctx.current_objective["topic_key"] == "missed_tactic"
    assert ctx.current_objective["from_game_read"] is True


def test_the_habit_supplies_the_words_when_it_is_the_same_objective():
    """Specificity without incoherence: the focus decides WHICH objective, the
    habit decides the WORDS when both resolve to the same practice objective.
    """
    import pytest as _pytest
    mp = _pytest.MonkeyPatch()
    try:
        ctx = _ctx_with_focus(
            mate_file(),
            {"topic_key": "missed_tactic", "started_at": "2026-12-01"}, mp)
    finally:
        mp.undo()
    assert ctx.current_objective["topic_key"] == "missed_tactic"
    assert "every check you can give" in ctx.current_objective["what_to_do"]
    assert ctx.current_objective["from_game_read"] is True


def test_a_written_instruction_still_beats_everything():
    import pytest as _pytest
    mp = _pytest.MonkeyPatch()
    try:
        ctx = _ctx_with_focus(
            mate_file(),
            {"topic_key": "piece_safety", "started_at": "2026-12-01",
             "instruction_text": "Count the defenders before you take."}, mp)
    finally:
        mp.undo()
    assert ctx.current_objective["what_to_do"] == (
        "Count the defenders before you take.")


def test_every_objective_the_coach_can_teach_can_be_practised_or_is_named():
    """The coherence rule, stated as a test rather than a hope.

    An objective whose topic_key has no practice objective is allowed only
    when NOTHING practisable was available -- never in preference to something
    that was.
    """
    from services.objective_practice import practice_objective_for

    import pytest as _pytest
    for bundle, expect_practisable in (
        ({"topic_key": "piece_safety", "started_at": "x"}, True),
        ({"topic_key": "missed_tactic", "started_at": "x"}, True),
        ({"topic_key": "king_safety", "started_at": "x"}, True),
        ({"topic_key": "time_management", "started_at": "x"}, True),
        (None, True),
    ):
        mp = _pytest.MonkeyPatch()
        try:
            ctx = _ctx_with_focus(mate_file(), bundle, mp)
        finally:
            mp.undo()
        key = (ctx.current_objective or {}).get("topic_key")
        assert bool(practice_objective_for(key)) is expect_practisable, (
            f"focus {bundle} gave objective {key!r}, "
            f"practisable={bool(practice_objective_for(key))}")


# ------------------------------------- the rejected rule may not reach a student

def test_the_rejected_piece_counting_rule_is_never_the_objective():
    """Measured 2026-12-09: 24 of the 83 production coach files still store
    "Every move, count his pieces near your king. Two or more: deal with them
    first." The reviewer rejected that sentence as chess-incorrect -- the
    number of enemy pieces near a king does not say whether it is threatened.
    The rule sources were corrected, but stored files carry the old text until
    they are rebuilt, and this module reads stored files.
    """
    from services.coaching_objective import resolve_objective

    doc = mate_file()
    doc["habit"]["rule"] = ("Every move, count his pieces near your king. "
                            "Two or more: deal with them first.")
    read = student_read(doc)

    # With no focus at all, the rejected rule must not become the objective.
    objective = resolve_objective(None, read)
    what = (objective or {}).get("what_to_do", "")
    assert "count his pieces" not in what
    assert "count their pieces" not in what

    # With a focus, the corrected focus goal stands in for it.
    objective = resolve_objective(
        {"topic_key": "king_safety", "started_at": "2026-12-01"}, read)
    what = (objective or {}).get("what_to_do", "")
    assert "count" not in what.lower()
    assert "check or a capture" in what


def test_a_sound_habit_rule_is_still_used():
    """The guard is one literal pattern, not a rule validator."""
    from services.coaching_objective import resolve_objective

    read = student_read(mate_file())
    objective = resolve_objective(None, read)
    assert "every check you can give" in (objective or {}).get("what_to_do", "")
