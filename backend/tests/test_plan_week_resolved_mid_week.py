"""R148: a habit kept mid-week moves the plan on at once (Mohit, 17 Dec).

Game Review's case: last week's piece-safety step had too few games when this
week's row was made, so the card said "too few games". Seven games then
finish being read: six handled, the last three clean. The verdict refreshes
to kept ("resolved"), the next step is picked at once by the same picker as
Sunday, the old step stays kept in the history, and the new step is judged
only on games after the switch. Scope: FOUNDATION/m9/plan_week_resolved_note.md.
"""
import re
from datetime import datetime, timedelta, timezone

from services import player_plan_week as ppw

STEP = ppw.PIECE_SAFETY_STEP
STARTED = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)      # a Monday, inside last week
LAST, THIS = "2026-12-08", "2026-12-15"


def _game(i):
    return {"game_id": f"g{i}", "is_analyzed": True, "user_color": "white", "platform": "lichess",
            "played_at_utc": STARTED + timedelta(hours=6 * (i + 1))}


def _chance(i, handled):
    return {"user_id": "u1", "game_id": f"g{i}", "ply": 11, "color": "white",
            "destination_safety_exact": {"eligible": True, "outcome": "handled" if handled else "miss"}}


GAMES = [_game(i) for i in range(7)]
# Six handled; the one miss is game 3, so the last three are clean.
CHANCES = [_chance(i, i != 3) for i in range(7)]
PREV = {"user_id": "u1", "week_start": LAST, "step_key": STEP, "step_started": STARTED,
        "step": {"key": STEP, "title": "Keep the moved piece safe"}}
ROW = {"user_id": "u1", "week_start": THIS, "step_key": STEP, "previous_step_key": STEP,
       "step": {"key": STEP, "title": "Keep the moved piece safe"},
       "verdict": {"status": "no_chance", "measured": {"games_since": 1}}}


def test_game_reviews_case_is_resolved_and_kept():
    v = ppw.piece_safety_verdict(GAMES, [], CHANCES)
    assert v["measured"]["verdict"] == "resolved" and v["status"] == "kept"


FORK = "habit:gap:missed_tactic:missed_fork"
PIN = "habit:gap:missed_tactic:missed_pin"
PLAN = {"steps": [{"key": STEP, "title": "Keep the moved piece safe"},
                  {"key": FORK, "title": "Look for forks"},
                  {"key": PIN, "title": "Look for pins"}]}
WEDNESDAY = datetime(2026, 12, 17, 8, 0, tzinfo=timezone.utc)
BASELINE = {"rate": 0.4, "hit_games": 4}


class _Coll:
    def __init__(self, docs):
        self.docs = docs

    @staticmethod
    def _match(d, q):
        for k, v in q.items():
            if isinstance(v, dict) and "$lt" in v:
                if not d.get(k) < v["$lt"]:
                    return False
            elif isinstance(v, dict) and "$in" in v:
                if d.get(k) not in v["$in"]:
                    return False
            elif k == "destination_safety_exact.eligible":
                if (d.get("destination_safety_exact") or {}).get("eligible") is not v:
                    return False
            elif d.get(k) != v:
                return False
        return True

    def find_one(self, q, proj=None, sort=None):
        hits = [d for d in self.docs if self._match(d, q)]
        if sort:
            key, direction = sort[0]
            hits.sort(key=lambda d: d.get(key), reverse=direction < 0)
        return dict(hits[0]) if hits else None

    def find(self, q, proj=None):
        return [dict(d) for d in self.docs if self._match(d, q)]

    def update_one(self, q, update, upsert=False):
        for d in self.docs:
            if self._match(d, q):
                d.update(update.get("$set") or {})


class _Db(dict):
    def __getattr__(self, name):
        return self[name]


def _wednesday(plan=PLAN):
    weeks = _Coll([dict(PREV), dict(ROW)])
    db = _Db({ppw.COLLECTION: weeks, "move_observations": _Coll(list(CHANCES))})
    out = ppw.ensure_week_sync(db, "u1", THIS, plan, GAMES, {}, [], BASELINE, now=WEDNESDAY)
    return out, weeks


def test_the_refresh_takes_kept():
    new = ppw.refreshed_verdict(ROW, PREV, GAMES, {}, [], CHANCES)
    assert new["status"] == "kept" and new["measured"]["verdict"] == "resolved"
    assert "mid_week" not in new


def test_still_too_few_changes_nothing():
    assert ppw.refreshed_verdict(ROW, PREV, GAMES[:1], {}, [], CHANCES[:1]) is None


def test_kept_on_wednesday_gives_the_next_step_on_wednesday():
    out, weeks = _wednesday()
    stored = weeks.find_one({"user_id": "u1", "week_start": THIS})
    assert stored["step_key"] == FORK and stored["step"] == PLAN["steps"][1]
    assert stored["step_started"] == WEDNESDAY and stored["baseline"] == BASELINE
    assert stored["replaced_mid_week"] == {"step_key": STEP, "at": WEDNESDAY}
    # The verdict stays the verdict on the old step, so the card says it moved on.
    assert stored["verdict"]["status"] == "kept" and stored["previous_step_key"] == STEP
    assert ppw.verdict_words(stored) == ppw.VERDICT_WORDS["kept"]
    assert out["step_key"] == FORK
    # Judged once: the row is no longer "too few games", so a reload changes nothing.
    again = ppw.ensure_week_sync(_Db({ppw.COLLECTION: weeks, "move_observations": _Coll(list(CHANCES))}),
                                 "u1", THIS, PLAN, GAMES, {}, [], BASELINE,
                                 now=WEDNESDAY + timedelta(hours=3))
    assert again["step_started"] == WEDNESDAY


def test_sunday_keeps_the_old_step_kept_and_judges_the_new_one_after_wednesday():
    _, weeks = _wednesday()
    this_row = weeks.find_one({"user_id": "u1", "week_start": THIS})
    history = [ppw._as_history(h) for h in weeks.find({"user_id": "u1"})]
    assert ppw.kept_keys(history, None, None) == [STEP]          # the old step, kept
    # Three fork games before Wednesday (all slips) and five clean after.
    def game(gid, when):
        return {"game_id": gid, "is_analyzed": True, "user_color": "white", "played_at_utc": when}
    before = [game(f"b{i}", WEDNESDAY - timedelta(hours=10 - i)) for i in range(3)]
    after = [game(f"a{i}", WEDNESDAY + timedelta(hours=5 + i)) for i in range(5)]
    slips = [{"game_id": g["game_id"], "missed_pattern": "missed_tactic", "subtype": "missed_fork"} for g in before]
    nxt = ppw.build_row("u1", "2026-12-22", PLAN, this_row, history, before + after, {}, slips,
                        BASELINE, now=datetime(2026, 12, 22, 7, 0, tzinfo=timezone.utc))
    assert nxt["verdict"]["measured"]["games_since"] == 5        # only games after the switch
    assert nxt["verdict"]["measured"]["hit_games"] == 0
    # Both kept now: the next step is the third, never the old one again.
    assert nxt["verdict"]["status"] == "kept" and nxt["step_key"] == PIN


def test_with_no_other_step_the_step_stays_and_promises_nothing():
    out, weeks = _wednesday(plan={"steps": [{"key": STEP, "title": "Keep the moved piece safe"}]})
    stored = weeks.find_one({"user_id": "u1", "week_start": THIS})
    assert stored["step_key"] == STEP and stored.get("step_started") == ROW.get("step_started")
    assert stored["verdict"]["no_next"] is True and "replaced_mid_week" not in stored
    words = ppw.verdict_words(stored)
    assert words == ppw.KEPT_NO_NEXT_WORDS and "next" not in words and not re.search(r"\d", words)


def test_an_opening_step_counts_only_games_after_it_was_set():
    key = "opening:black:g6 Bg7:Bg4"
    modern = "rnbqk1nr/ppp1ppbp/3p2p1/8/2BPP3/5N2/PPP2PPP/RNBQK2R b KQkq - 1 4"

    def rows(slip):
        return [{"move": "g6", "fen_before": "x b - - 0 1"}, {"move": "Bg7", "fen_before": "x b - - 0 2"},
                {"move": "Bg4" if slip else "Nf6", "fen_before": modern}]
    games = [{"game_id": f"o{i}", "is_analyzed": True, "user_color": "black",
              "played_at_utc": WEDNESDAY + timedelta(hours=(-30 if i < 2 else 5) + i)} for i in range(4)]
    first = {"o0": rows(True), "o1": rows(True), "o2": rows(False), "o3": rows(False)}
    prev = {"week_start": THIS, "step_key": key, "step_started": WEDNESDAY}
    v = ppw._verdict_for(prev, games, first, [])
    assert v["status"] == "kept" and v["measured"]["reached"] == 2   # the two slips came before the step
    # A step carried over keeps its first start: the whole week counts.
    carried = ppw._verdict_for({**prev, "step_started": datetime(2026, 12, 1, tzinfo=timezone.utc)},
                               games, first, [])
    assert carried["status"] == "not_yet"
