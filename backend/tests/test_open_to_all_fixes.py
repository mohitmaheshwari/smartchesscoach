"""Two faults the gated-pages test found (FOUNDATION/m6/open_to_all_test).

1. A stored time written as ISO text with no zone came back naive from
   focus_bridge._to_dt, and subtracting it from an aware time threw: Home's
   coach conversation returned 500 and the PWC practice suggestion said
   focus_unavailable. Text with no zone is UTC, as a datetime with no zone is.
2. build_player_curriculum read the raw DB role, empty for a plain student,
   while the auth model (routes/auth.py User.role) defaults it to "user", so
   one student passed the lesson gate and failed the curriculum gate."""
import asyncio
from datetime import datetime, timezone

from services import focus_bridge, mirror_engagement
from services.personal_curriculum import build_player_curriculum
from tests.test_personal_curriculum_adapter import ENABLED, NOW, FakeCollection, FakeDB

AWARE = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


def test_focus_time_text_with_no_zone_is_utc():
    dt = focus_bridge._to_dt("2026-12-10T12:00:00")
    assert dt == datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    # The call that threw on Home and in the PWC practice suggestion.
    assert focus_bridge._days_between(AWARE, "2026-12-10T12:00:00") == 6
    assert focus_bridge._days_between("2026-12-16T12:00:00", AWARE) == 0
    # Text that carries a zone keeps it.
    assert focus_bridge._to_dt("2026-12-10T12:00:00+05:30").utcoffset().total_seconds() == 19800
    assert focus_bridge._to_dt("2026-12-10T12:00:00Z") == datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    assert focus_bridge._to_dt("not a date") is None


def test_mirror_window_time_text_with_no_zone_is_utc():
    dt = mirror_engagement._to_dt("2026-12-10T12:00:00")
    assert dt is not None and dt.tzinfo is not None
    assert AWARE - dt  # no TypeError


def _run(coro):
    # Its own loop, closed after: asyncio.run would leave no current loop and
    # break later files that call asyncio.get_event_loop().
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _no_role_db():
    db = FakeDB(analyzed_games=3)
    db.users = FakeCollection([{"user_id": "u1"}])   # a plain student: no role field
    return db


def test_a_student_with_no_role_is_read_as_user_like_the_auth_model():
    env = dict(ENABLED, PERSONAL_CURRICULUM_ROLES="admin,super_admin,user")
    result = _run(build_player_curriculum(_no_role_db(), "u1", generated_at=NOW, env=env))
    assert result["enabled"] is True


def test_default_roles_still_keep_a_no_role_student_out():
    # The default PERSONAL_CURRICULUM_ROLES is admin,super_admin: reading a
    # missing role as "user" opens nothing by itself.
    result = _run(build_player_curriculum(_no_role_db(), "u1", generated_at=NOW, env=ENABLED))
    assert result["enabled"] is False
