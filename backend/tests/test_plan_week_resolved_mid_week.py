"""R148: a habit that becomes "resolved" mid-week says so (plan updates live).

Game Review's case: last week's piece-safety step had too few games when this
week's row was made, so the card said "too few games". Seven games then
finish being read: six handled, the last three clean. The verdict refreshes
to kept ("resolved"), with words that do not promise a new step mid-week, and
the stored step does not change. Scope: FOUNDATION/m9/plan_week_resolved_note.md."""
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


def test_the_refresh_takes_kept_and_marks_it_mid_week():
    new = ppw.refreshed_verdict(ROW, PREV, GAMES, {}, [], CHANCES)
    assert new["status"] == "kept" and new["mid_week"] is True
    assert new["measured"]["verdict"] == "resolved"
    words = ppw.verdict_words({**ROW, "verdict": new})
    assert words == ppw.KEPT_MID_WEEK_WORDS
    assert words != ppw.HABIT_TOO_FEW_WORDS and "next one" not in words
    assert not re.search(r"\d", words)
    # A kept verdict made at the week's turn keeps its old words.
    assert ppw.verdict_words({**ROW, "verdict": {"status": "kept"}}) == ppw.VERDICT_WORDS["kept"]


def test_still_too_few_changes_nothing():
    assert ppw.refreshed_verdict(ROW, PREV, GAMES[:1], {}, [], CHANCES[:1]) is None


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


def test_the_stored_step_stays_and_only_the_verdict_changes():
    weeks = _Coll([dict(PREV), dict(ROW)])
    db = {ppw.COLLECTION: weeks, "move_observations": _Coll(list(CHANCES))}

    class _Db(dict):
        def __getattr__(self, name):
            return self[name]

    out = ppw.ensure_week_sync(_Db(db), "u1", THIS, None, GAMES, {}, [], None,
                               now=datetime(2026, 12, 17, 8, 0, tzinfo=timezone.utc))
    assert out["verdict"]["status"] == "kept" and out["verdict"]["mid_week"] is True
    stored = weeks.find_one({"user_id": "u1", "week_start": THIS})
    assert stored["step_key"] == STEP and stored["step"] == ROW["step"]
    assert stored["verdict"]["mid_week"] is True and "verdict_refreshed_at" in stored
