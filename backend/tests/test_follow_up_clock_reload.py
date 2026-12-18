"""A time_management follow-up read again on a reload (9G, coordinator 17 Dec).

Its chance is judged by the clock habit the coach gave (9F, clock_note): with
keep_a_third the chance is at move 30 and this game kept a third, so it is
"handled"; read with no habit the same game is a "missed" chance at move 25.
So a reload that forgot the habit could not find the move again and fell back
to a bare pointer."""
from datetime import timedelta

import pytest

from services import coaching_relationship as cr
from test_clock_note import game as clock_game
from test_coaching_relationship_read import T0, UID, _DB, stubs  # noqa: F401  (stubs is a fixture)


def _clock_game(gid, played):
    g = clock_game(gid=gid, me=lambda n: 600 - 12 * n, them=lambda n: 600 - 2 * n)
    return {**g, "user_id": UID, "is_analyzed": True, "platform": "lichess", "rated": True,
            "played_at_utc": played, "analyzed_at": played + timedelta(minutes=5)}


@pytest.mark.asyncio
async def test_a_clock_follow_up_reload_keeps_its_move(stubs):  # noqa: F811
    db = _DB()
    await cr.record(db, UID, "time_management", "advice_given", "home", now=T0, habit="keep_a_third")
    g = _clock_game("a", T0 + timedelta(days=1))
    db["games"].docs.append(g)
    # Only the habit makes this game a chance: without one the clock gap is
    # shown, never scored (Mohit, 17 Dec, 9F Q5; clock-note 278b75950). So a
    # reload that forgot the habit would find no move to show.
    with_habit = cr.chances("time_management", [g], [], "keep_a_third")
    without = cr.chances("time_management", [g], [])
    assert [c["outcome"] for c in with_habit] == ["handled"]
    assert without == []

    later = T0 + timedelta(days=2)
    first = await cr.next_conversation(db, UID, now=later)
    assert first["pick"] == "follow_up_applied" and first["topic"]["key"] == "time_management"
    assert first["moment"]["outcome"] == "handled"
    again = await cr.next_conversation(db, UID, now=later + timedelta(minutes=5))
    assert again["same_visit"] and again["pick"] == "follow_up_applied"
    assert again["moment"] == first["moment"]          # not the bare {game_id, ply}
