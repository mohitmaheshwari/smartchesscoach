"""`all` means everyone on the personal-curriculum and page-2 gates too.

Both now read the list through focus_bridge._role_matches (caece677a), the
helper the coaching-context rollout already uses, so "everyone" is spelled
the same way on every gate. Defaults are unchanged: nothing opens on its own.
"""
from services.personal_curriculum import (
    FEATURE_FLAG,
    ROLLOUT_ROLES_ENV,
    personal_curriculum_eligible,
)
from services.page_two import page_two_on_for_email


def _env(roles=None):
    env = {FEATURE_FLAG: "true"}
    if roles is not None:
        env[ROLLOUT_ROLES_ENV] = roles
    return env


def test_default_curriculum_roles_are_unchanged():
    assert personal_curriculum_eligible("admin", _env()) is True
    assert personal_curriculum_eligible("super_admin", _env()) is True
    assert personal_curriculum_eligible("user", _env()) is False
    assert personal_curriculum_eligible("student", _env()) is False
    assert personal_curriculum_eligible(None, _env()) is False


def test_all_opens_the_curriculum_to_every_student():
    for role in ("user", "student", "admin", None, ""):
        assert personal_curriculum_eligible(role, _env("all")) is True


def test_all_never_overrides_the_feature_flag():
    assert personal_curriculum_eligible("user", {ROLLOUT_ROLES_ENV: "all"}) is False


def test_curriculum_role_list_is_read_lower_cased():
    assert personal_curriculum_eligible("admin", _env("Admin,User")) is True
    assert personal_curriculum_eligible("user", _env("Admin,User")) is True


def test_default_page_two_list_is_unchanged(monkeypatch):
    monkeypatch.delenv("PAGE_TWO_EMAILS", raising=False)
    assert page_two_on_for_email("coach-test@chessguru.ai") is True
    assert page_two_on_for_email("someone.else@example.com") is False
    assert page_two_on_for_email(None) is False


def test_all_opens_page_two_to_every_account(monkeypatch):
    monkeypatch.setenv("PAGE_TWO_EMAILS", "all")
    assert page_two_on_for_email("someone.else@example.com") is True
    assert page_two_on_for_email("Coach-Test@ChessGuru.ai") is True
