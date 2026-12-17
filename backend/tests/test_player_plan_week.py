"""The plan's week: the Sunday verdict on last week's step and the next step.
services/player_plan_week.py. Pure functions, no database."""
import re
from datetime import datetime, timedelta, timezone

from services import player_plan_week as ppw

MODERN = "rnbqk1nr/ppp1ppbp/3p2p1/8/2BPP3/5N2/PPP2PPP/RNBQK2R b KQkq - 1 4"
KEY = "opening:black:g6 Bg7:Bg4"


def _rows(with_habit):
    rows = [{"move": "g6", "fen_before": "x b - - 0 1"}, {"move": "Bg7", "fen_before": "x b - - 0 2"}]
    rows.append({"move": "Bg4" if with_habit else "Nf6", "fen_before": MODERN})
    return rows


def test_opening_verdict_is_exact():
    games = [{"game_id": f"g{i}", "user_color": "black"} for i in range(3)]
    clean = {g["game_id"]: _rows(False) for g in games}
    assert ppw.opening_verdict(KEY, games, clean)["status"] == "kept"
    slipped = {**clean, "g1": _rows(True)}
    assert ppw.opening_verdict(KEY, games, slipped)["status"] == "not_yet"
    # Reaching the line once is not enough to call it kept.
    assert ppw.opening_verdict(KEY, games[:1], clean)["status"] == "no_chance"
    # White games and other lines do not count as chances.
    white = [{"game_id": "w", "user_color": "white"}]
    assert ppw.opening_verdict(KEY, white, {"w": _rows(False)})["measured"]["reached"] == 0


def test_habit_verdict_needs_evidence_since_the_step_started():
    qid = "gap:missed_tactic:missed_fork"
    games = [{"game_id": f"g{i}"} for i in range(20)]
    base = {"rate": 0.5, "hit_games": 8}
    assert ppw.habit_verdict(f"habit:{qid}", None, base, games, [])["status"] == "kept"
    few = ppw.habit_verdict(f"habit:{qid}", None, base, games[:3], [])
    assert few["status"] == "no_chance"   # too few games to tell
    hits = [{"game_id": f"g{i}", "missed_pattern": "missed_tactic", "subtype": "missed_fork"} for i in range(10)]
    assert ppw.habit_verdict(f"habit:{qid}", None, base, games, hits)["status"] == "not_yet"


def test_decide_moves_on_only_after_kept():
    steps = [{"key": "a"}, {"key": "b"}, {"key": "c"}]
    prev = {"step_key": "a", "step": {"key": "a"}}
    assert ppw.decide(prev, {"status": "not_yet"}, steps, [])["key"] == "a"
    assert ppw.decide(prev, {"status": "no_chance"}, steps, [])["key"] == "a"
    assert ppw.decide(prev, {"status": "kept"}, steps, ["a"])["key"] == "b"
    # A kept step is skipped later too.
    assert ppw.decide(prev, {"status": "kept"}, steps, ["a", "b"])["key"] == "c"
    # A repeated step that fell out of the top three still comes back from its snapshot.
    assert ppw.decide({"step_key": "z", "step": {"key": "z", "title": "old"}}, {"status": "not_yet"}, steps, [])["title"] == "old"
    assert ppw.decide(None, None, steps, [])["key"] == "a"


def test_a_too_few_games_verdict_is_judged_again_once_the_games_are_analysed():
    # 2026-11-16, Mohit: row written at 08:43 UTC with analysis paused -> four
    # games counted, "no_chance"; more were analysed later and one showed the
    # slip. Live, this step is judged on its chance rows (coach memory's
    # counter, _chance_rows), so that is the path tested here.
    qid = "gap:piece_safety:destination_safety_exact"
    key = f"habit:{qid}"
    started = datetime(2026, 11, 13, 10, 13, tzinfo=timezone.utc)
    prev = {"week_start": "2026-11-09", "step_key": key, "step_started": started,
            "baseline": {"rate": 0.27, "hit_games": 8}}
    row = {"week_start": "2026-11-16", "step_key": key, "previous_step_key": key,
           "verdict": {"status": "no_chance", "measured": {"games_since": 4}}}

    def game(i, analysed=True):
        return {"game_id": f"g{i}", "is_analyzed": analysed, "user_color": "white",
                "played_at_utc": started + timedelta(hours=i)}

    def chances(n, missed=()):
        return [{"game_id": f"g{i}", "ply": 21, "move_number": 11,
                 "destination_safety_exact": {"eligible": True,
                                              "outcome": "miss" if i in missed else "handled"}}
                for i in range(n)]

    # Four analysed, each chance handled: still too few to tell. Nothing changes.
    few = [game(i) for i in range(4)] + [game(i, False) for i in range(4, 8)]
    assert ppw.refreshed_verdict(row, prev, few, {}, [], chances(4)) is None
    # Seven analysed, the latest shows the slip: the step showed up again
    # (same step, so allowed mid-week).
    more = [game(i) for i in range(7)] + [game(7, False)]
    new = ppw.refreshed_verdict(row, prev, more, {}, [], chances(7, missed={6}))
    assert new and new["status"] == "not_yet" and new["measured"]["games_since"] == 7
    assert new["measured"]["missed"] == 1
    # A different step this week, or a replaced verdict, is never touched.
    hits = chances(7, missed={6})
    assert ppw.refreshed_verdict({**row, "step_key": "habit:other"}, prev, more, {}, [], hits) is None
    assert ppw.refreshed_verdict({**row, "verdict": {"status": "no_chance", "replaced": True}},
                                 prev, more, {}, [], hits) is None


def test_the_old_rate_test_waits_when_seven_games_cannot_show_a_change():
    # The fallback when the chance rows cannot be read (chance_rows=None).
    # Since 43665c29e (27 Nov) one slip in seven games against a 27% rate is
    # "waiting", not "same": seven games cannot show a change at that rate.
    # So the refresh keeps "too few games". This replaced the 16 Nov
    # expectation of "not_yet", which the rule change made stale.
    key = "habit:gap:piece_safety:destination_safety_exact"
    started = datetime(2026, 11, 13, 10, 13, tzinfo=timezone.utc)
    prev = {"week_start": "2026-11-09", "step_key": key, "step_started": started,
            "baseline": {"rate": 0.27, "hit_games": 8}}
    row = {"week_start": "2026-11-16", "step_key": key, "previous_step_key": key,
           "verdict": {"status": "no_chance", "measured": {"games_since": 4}}}
    more = [{"game_id": f"g{i}", "is_analyzed": True, "played_at_utc": started + timedelta(hours=i)}
            for i in range(7)]
    hit = [{"game_id": "g2", "missed_pattern": "piece_safety", "subtype": "destination_safety_exact"}]
    assert ppw.habit_verdict(key, started, prev["baseline"], more, hit)["measured"]["state"] == "waiting"
    assert ppw.refreshed_verdict(row, prev, more, {}, hit) is None


def test_a_habit_step_short_of_games_says_games_not_chances():
    row = {"previous_step_key": "habit:gap:x", "verdict": {"status": "no_chance"}}
    assert ppw.verdict_words(row) == ppw.HABIT_TOO_FEW_WORDS
    assert "chances" not in ppw.HABIT_TOO_FEW_WORDS and not re.search(r"\d", ppw.HABIT_TOO_FEW_WORDS)
    # An opening step does count chances (games that reached the line).
    assert ppw.verdict_words({"previous_step_key": KEY, "verdict": {"status": "no_chance"}}) == ppw.VERDICT_WORDS["no_chance"]


def test_an_opening_step_whose_habit_vanished_is_not_carried_or_shown():
    # 2026-11-16 live: the stricter opening rule removed habits that weekly
    # rows still pointed at; the week re-locked them from last week's copy.
    gone_key = "opening:white:d4 Nf3:Be2"
    plan = {"steps": [{"key": "habit:k", "this_week": True}, {"key": "habit:p"}], "opening_keys": []}
    prev = {"week_start": "2026-11-09", "step_key": gone_key, "step": {"key": gone_key, "title": "old"}}
    assert ppw.gone_step(plan, gone_key) and not ppw.gone_step(plan, "habit:z")
    assert ppw.decide(prev, {"status": "not_yet"}, plan["steps"], [], prev_gone=True)["key"] == "habit:k"
    # A habit that only fell out of the top three still comes back (unchanged rule).
    assert not ppw.gone_step(plan, "habit:z")
    # A plan written before opening_keys existed says nothing is gone.
    assert not ppw.gone_step({"steps": []}, gone_key)
    # A row already written for the gone step is ignored by apply_week.
    out = ppw.apply_week(dict(plan), {"step_key": gone_key, "step": prev["step"], "verdict": {"status": "not_yet"}})
    assert [s["key"] for s in out["steps"]] == ["habit:k", "habit:p"] and not out.get("last_week")


def test_build_row_moves_on_from_a_vanished_opening_and_says_so():
    now = datetime(2026, 11, 16, 9, tzinfo=timezone.utc)
    started = datetime(2026, 11, 9, tzinfo=timezone.utc)
    prev = {"week_start": "2026-11-09", "step_key": KEY, "step": {"key": KEY}, "step_started": started, "baseline": None}
    games = [{"game_id": "g1", "user_color": "black", "is_analyzed": True, "played_at_utc": started + timedelta(days=2)}]
    plan = {"steps": [{"key": "habit:x", "title": "A habit"}], "opening_keys": []}
    row = ppw.build_row("u", "2026-11-16", plan, prev, [], games, {"g1": _rows(True)}, [], None, now)
    assert row["step_key"] == "habit:x" and row["step_started"] == now
    assert row["verdict"]["replaced"] is True
    out = ppw.apply_week({"steps": [{"key": "habit:x"}], "opening_keys": []}, row)
    assert out["last_week"]["words"] == ppw.REPLACED_WORDS
    assert not re.search(r"\d", ppw.REPLACED_WORDS)


def test_apply_week_fixes_the_step_first_and_says_last_week_in_words():
    plan = {"steps": [{"key": "a", "this_week": True}, {"key": "b"}, {"key": "c"}]}
    row = {"step_key": "b", "step": {"key": "b"}, "verdict": {"status": "kept"}}
    out = ppw.apply_week(plan, row)
    assert [s["key"] for s in out["steps"]] == ["b", "a", "c"]
    assert out["steps"][0]["this_week"] and not out["steps"][1].get("this_week")
    assert out["last_week"]["status"] == "kept" and not re.search(r"\d", out["last_week"]["words"])


def test_build_row_carries_the_start_and_baseline_while_repeating():
    now = datetime(2026, 11, 16, 9, tzinfo=timezone.utc)
    started = datetime(2026, 11, 9, tzinfo=timezone.utc)
    prev = {"week_start": "2026-11-09", "step_key": KEY, "step": {"key": KEY}, "step_started": started, "baseline": None}
    games = [{"game_id": "g1", "user_color": "black", "is_analyzed": True,
              "played_at_utc": started + timedelta(days=2)}]
    plan = {"steps": [{"key": KEY, "title": "Your opening as Black"}, {"key": "habit:x"}]}
    row = ppw.build_row("u", "2026-11-16", plan, prev, [], games, {"g1": _rows(True)}, [], None, now)
    assert row["verdict"]["status"] == "not_yet" and row["step_key"] == KEY and row["step_started"] == started
    nothing = ppw.build_row("u", "2026-11-16", {"steps": []}, prev, [], games, {}, [], None, now)
    assert nothing is None
