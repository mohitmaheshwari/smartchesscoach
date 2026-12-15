"""Home 3: the greeting, the strip and the day by size (combined_home_step1.md)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import home_three as h3  # noqa: E402

FIX = {"id": "fix:find:g1:24", "slot": "fix", "kind": "fix", "action": "open",
       "title": "Find the better move in one of your games.", "url": "/game/g1?move=24",
       "ref": "g1:24", "step_key": "s1"}
NEW = {"id": "theme:fork", "slot": "new", "kind": "theme", "action": "puzzles",
       "title": "Forks", "url": "/training/theme/theme-fork"}
LOOK = {"id": "look:theme:pin:2026-12-14", "slot": "look_back", "kind": "theme",
        "action": "puzzles", "title": "Look back: pins."}
PLAY = {"id": "play:coach", "slot": "play", "kind": "play", "action": "open",
        "title": "Play a game against your coach.", "url": "/play-with-coach"}
TASKS = [FIX, NEW, LOOK, PLAY]
FILE = {"plan": {"steps": [{"key": "s1", "title": "Checks they get", "this_week": True,
                            "work": {"play": [{"ref": "g2:30", "fen": "8/8/8/8/8/8/8/K6k w - - 0 1",
                                               "user_color": "white", "source_game_id": "g2"}]}}]}}


def _slots(acts):
    return [a["slot"] for a in acts]


# -- the greeting (section 6; correction b) ----------------------------------
def test_a_first_visit_says_nothing_about_since():
    assert h3.since_line(False, 3, 3, True) is None


def test_read_games_are_said_to_be_read():
    assert h3.since_line(True, 3, 3, False) == (
        "You have played three games since we last spoke. I have been through all of them.")
    assert h3.since_line(True, 1, 1, False) == (
        "You have played a game since we last spoke. I have been through it.")


def test_games_still_in_the_queue_are_never_said_to_be_read():
    line = h3.since_line(True, 3, 2, False)
    assert line == "You have played three games since we last spoke."
    assert "been through" not in line


def test_no_games_but_something_new():
    assert "something new" in h3.since_line(True, 0, 0, True)
    assert h3.since_line(True, 0, 0, False) == "You have not played since we last spoke."


def test_player_text_has_no_counts_as_digits():
    assert h3.since_line(True, 14, 14, False).startswith("You have played more than ten games")


# -- the strip and the goal (section 7) --------------------------------------
def test_no_goal_stored_means_no_aiming_for():
    assert h3.strip(1180, None, "checks they get") == {"rating": 1180, "working_on": "checks they get"}


def test_a_goal_below_the_rating_is_not_shown():
    assert "goal" not in h3.strip(1500, 1400, None)
    assert h3.strip(1180, 1400, None)["goal"] == 1400


def test_goals_offered_are_round_and_above_the_rating():
    assert h3.goal_choices(1180) == [1300, 1500, 1700]
    assert h3.goal_choices(None) == []


def test_only_a_sensible_goal_is_stored():
    assert h3.valid_goal("1400") == 1400
    for bad in (None, "", "abc", 399, 3001, "1e9"):
        assert h3.valid_goal(bad) is None


# -- the day by size (sections 9 and 10) --------------------------------------
def test_short_is_the_talk_and_one_more():
    acts = h3.activities(TASKS, "short", [], True, FILE)
    assert _slots(acts) == ["reflect", "new"]             # tied: New first
    assert acts[0]["kind"] == "talk" and "then" not in acts[0]


def test_short_picks_whichever_was_done_less_recently():
    history = [{"day": "2026-12-13", "tasks": [{"slot": "new", "done_at": 1}]},
               {"day": "2026-12-10", "tasks": [{"slot": "play", "done_at": 1}]}]
    assert _slots(h3.activities(TASKS, "short", history, True, FILE)) == ["reflect", "play"]


def test_normal_beside_another_topic_takes_the_look_back_due_today():
    acts = h3.activities(TASKS, "normal", [], True, FILE)
    assert _slots(acts) == ["reflect", "fix", "look_back"]
    assert acts[1]["id"] == FIX["id"] and "then" not in acts[0]


def test_normal_beside_another_topic_with_no_look_back_due_takes_new():
    acts = h3.activities([FIX, NEW, PLAY], "normal", [], True, FILE)
    assert _slots(acts) == ["reflect", "fix", "new"]


def test_normal_with_nothing_beside_the_talk_looks_back():
    acts = h3.activities([NEW, LOOK, PLAY], "normal", [], True, FILE)
    assert _slots(acts) == ["reflect", "new", "look_back"]


def test_normal_without_a_look_back_applies_instead():
    acts = h3.activities([NEW, PLAY], "normal", [], True, FILE)
    assert _slots(acts) == ["reflect", "new", "play"]


def test_long_has_all_five_and_goes_deeper():
    acts = h3.activities(TASKS, "long", [], True, FILE)
    assert _slots(acts) == ["reflect", "fix", "new", "look_back", "play"]
    deeper = acts[-1]
    assert deeper["action"] == "play_position" and deeper["position"]["source_game_id"] == "g2"
    assert deeper["id"] == PLAY["id"]                     # ticking it marks Apply done
    assert [a["label"] for a in acts] == ["Reflect", "Fix", "New", "Look back", "Apply"]


# -- REFLECT and FIX on one topic are one row (scope piece 2) ----------------
SAFE_FIX = {**FIX, "step_key": "habit:gap:piece_safety:destination_safety_exact"}


def test_same_topic_is_one_row_and_the_practice_is_not_listed_again():
    for size in ("short", "normal", "long"):
        acts = h3.activities([SAFE_FIX, NEW, LOOK, PLAY], size, [], True, FILE, talk_topic="piece_safety")
        assert acts[0]["slot"] == "reflect" and acts[0]["label"] == "Reflect and fix"
        assert SAFE_FIX["id"] not in [a.get("id") for a in acts]
    normal = h3.activities([SAFE_FIX, NEW, LOOK, PLAY], "normal", [], True, FILE, talk_topic="piece_safety")
    assert _slots(normal) == ["reflect", "new", "look_back"]


def test_topics_match_in_their_counted_names():
    fork_fix = {**FIX, "step_key": "habit:gap:missed_tactic:fork"}
    assert h3.same_topic("fork", fork_fix)                # fork is counted as missed_tactic
    assert not h3.same_topic("king_safety", fork_fix)
    assert not h3.same_topic(None, fork_fix)
    assert not h3.same_topic("piece_safety", {**FIX, "step_key": "opening:italian"})
    assert not h3.same_topic("lesson:fork", fork_fix)


def test_short_with_another_topic_keeps_two_items():
    acts = h3.activities(TASKS, "short", [], True, FILE, talk_topic="king_safety")
    assert _slots(acts) == ["reflect", "new"]


def test_long_uses_the_practice_position_when_the_practice_is_not_shown():
    only = {"plan": {"steps": [{"this_week": True, "key": "habit:x", "work": {"play": [
        {"ref": FIX["ref"], "fen": "8/8/8/8/8/8/8/K6k w - - 0 1", "user_color": "white", "source_game_id": "g1"}]}}]}}
    # The practice shown beside a talk on another topic: not the same position twice.
    with_talk = h3.activities(TASKS, "long", [], True, only)
    assert with_talk[1]["id"] == FIX["id"] and with_talk[-1].get("action") != "play_position"
    # Behind a talk on its own topic the practice is not shown: Apply plays it.
    on_topic = {"plan": {"steps": [{**only["plan"]["steps"][0], "key": "habit:gap:piece_safety:x"}]}}
    merged = h3.activities([{**FIX, "step_key": "habit:gap:piece_safety:x"}, NEW, LOOK, PLAY], "long", [],
                           True, on_topic, talk_topic="piece_safety")
    assert merged[-1]["action"] == "play_position"
    without_talk = h3.activities(TASKS, "long", [], False, only)
    assert without_talk[0]["id"] == FIX["id"] and without_talk[-1]["id"] == PLAY["id"]
    assert without_talk[-1].get("action") != "play_position"   # not the same position twice


def test_sizes_change_what_appears_not_only_how_many():
    short, normal, long_ = (h3.activities(TASKS, s, [], True, FILE) for s in ("short", "normal", "long"))
    assert len(short) < len(normal) < len(long_)
    assert long_[-1]["action"] == "play_position" and normal[-1]["slot"] == "look_back"


def test_without_a_talk_fix_is_the_plan_task():
    acts = h3.activities(TASKS, "normal", [], False, FILE)
    assert acts[0]["id"] == FIX["id"]


def test_the_stored_tasks_are_not_changed():
    before = [dict(t) for t in TASKS]
    h3.activities(TASKS, "long", [], True, FILE)
    assert TASKS == before


def test_a_new_student_gets_the_way_into_learning_the_moves():
    # New to chess: learning the moves IS today, not a day of tactics.
    assert h3.learns_the_moves({"self_assessed_level": "learning_moves"}, {"no_games": False}) == "instead"
    # No games but knows the rules: the day stays, the way in sits under it.
    assert h3.learns_the_moves({}, {"no_games": True}) == "offer"
    assert h3.learns_the_moves({"self_assessed_level": "plays_regularly"}, {"no_games": False}) is None


# -- one lesson on the page (tester, 14 Dec) ---------------------------------
def _today():
    return {"activities": [{"slot": s, "title": t} for s, t in
                           (("reflect", "Talk"), ("new", "Fork"), ("look_back", "Pins"), ("play", "Play"))],
            "working_on": "leaving a piece where it can be taken"}


def test_a_move_talk_leads_with_reflect_and_its_game():
    today = _today()
    h3.lead_on_page(today, {"id": "mine:g1:7", "lesson": "Keeping each piece safe where it lands"})
    assert [a["slot"] for a in today["activities"] if a["lead"]] == ["reflect", "play"]
    assert h3.lesson_of_the_day({"lesson": "Keeping each piece safe where it lands"}, today) == \
        "keeping each piece safe where it lands"


def test_a_day_talk_leads_with_the_step_it_names():
    today = _today()
    talk = {"day": True, "pick": "teach_new", "slot": "new"}
    h3.lead_on_page(today, talk)
    assert [a["slot"] for a in today["activities"] if a["lead"]] == ["new"]
    # The card leads; the strip keeps this week's step (tester, 14 Dec: one
    # page said two different things were being worked on).
    assert h3.lesson_of_the_day(talk, today) == "leaving a piece where it can be taken"


def test_with_no_talk_the_first_activity_leads():
    today = _today()
    h3.lead_on_page(today, None)
    assert [a["slot"] for a in today["activities"] if a["lead"]] == ["reflect"]
    assert h3.lesson_of_the_day(None, today) == "leaving a piece where it can be taken"
