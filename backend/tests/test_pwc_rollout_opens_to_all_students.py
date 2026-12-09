"""The unified Play with Coach rollout must be able to mean "everyone".

Measured against production 2026-12-09: the live container had
PWC_UNIFIED_EXPERIENCE_V1_ENABLED=true with
PWC_UNIFIED_EXPERIENCE_V1_ROLES=admin,super_admin, so Mohit (super_admin) was
on the unified experience and no student was on it at all. Enumerating roles
is what kept them out, and over the 83 accounts with a coach file there are
four different role values (78 ``user``, 2 ``student``, 2 ``super_admin``,
1 ``admin``), so any hand-written list silently excludes someone.

The same two failures that were found in services/focus_bridge.py are checked
here, because this module had both: no ``all`` sentinel, and a role list that
was lower-cased on read but compared against a value that may not be.
"""

import pytest

from services.pwc_experience import (
    LEGACY_EXPERIENCE,
    UNIFIED_V1_EXPERIENCE,
    preferred_experience_version,
    pwc_v2_shadow_eligible,
    unified_v1_eligible,
)


@pytest.fixture(autouse=True)
def _flag_on(monkeypatch):
    monkeypatch.setenv("PWC_UNIFIED_EXPERIENCE_V1_ENABLED", "true")


def test_default_rollout_is_unchanged(monkeypatch):
    """Adding the sentinel must not open anything by itself."""
    monkeypatch.delenv("PWC_UNIFIED_EXPERIENCE_V1_ROLES", raising=False)
    assert unified_v1_eligible({"role": "super_admin"}) is True
    assert unified_v1_eligible({"role": "admin"}) is True
    assert unified_v1_eligible({"role": "user"}) is False
    assert unified_v1_eligible({"role": "student"}) is False


@pytest.mark.parametrize("role", ["user", "student", "admin", "super_admin", "coach"])
def test_all_admits_every_role(monkeypatch, role):
    monkeypatch.setenv("PWC_UNIFIED_EXPERIENCE_V1_ROLES", "all")
    assert unified_v1_eligible({"role": role}) is True
    assert preferred_experience_version({"role": role}) == UNIFIED_V1_EXPERIENCE


def test_all_admits_an_account_with_no_role_at_all(monkeypatch):
    """verify@chessguru.ai has ``role: None``. A null role is an ordinary
    player, not an absent one, and must not fall outside "everyone"."""
    monkeypatch.setenv("PWC_UNIFIED_EXPERIENCE_V1_ROLES", "all")
    assert unified_v1_eligible({"role": None}) is True
    assert unified_v1_eligible({}) is True
    assert unified_v1_eligible(None) is True


def test_a_missing_role_still_reads_as_user_without_the_sentinel(monkeypatch):
    monkeypatch.setenv("PWC_UNIFIED_EXPERIENCE_V1_ROLES", "user")
    assert unified_v1_eligible({"role": None}) is True
    monkeypatch.setenv("PWC_UNIFIED_EXPERIENCE_V1_ROLES", "admin")
    assert unified_v1_eligible({"role": None}) is False


def test_rollout_list_is_case_insensitive(monkeypatch):
    """``ROLES=Admin,User`` would be set, read back, logged as set -- and
    match nobody, because the role is lower-cased before the comparison."""
    monkeypatch.setenv("PWC_UNIFIED_EXPERIENCE_V1_ROLES", "Admin, USER ")
    assert unified_v1_eligible({"role": "admin"}) is True
    assert unified_v1_eligible({"role": "USER"}) is True
    monkeypatch.setenv("PWC_UNIFIED_EXPERIENCE_V1_ROLES", "ALL")
    assert unified_v1_eligible({"role": "student"}) is True


def test_the_global_kill_switch_still_beats_all(monkeypatch):
    monkeypatch.setenv("PWC_UNIFIED_EXPERIENCE_V1_ENABLED", "false")
    monkeypatch.setenv("PWC_UNIFIED_EXPERIENCE_V1_ROLES", "all")
    assert unified_v1_eligible({"role": "user"}) is False
    assert preferred_experience_version({"role": "user"}) == LEGACY_EXPERIENCE


def test_an_explicit_per_user_false_still_opts_out_of_all(monkeypatch):
    monkeypatch.setenv("PWC_UNIFIED_EXPERIENCE_V1_ROLES", "all")
    assert unified_v1_eligible({
        "role": "user",
        "feature_flags": {"pwc_unified_experience_v1": False},
    }) is False


def test_v2_shadow_understands_all_too(monkeypatch):
    """The focus_bridge bug was the sentinel reaching only one of two
    rollouts, so "open it to everyone" worked on one surface and excluded the
    same students from the other. Both rollouts in this module share one
    matcher for that reason."""
    monkeypatch.setenv("PWC_V2_SHADOW_ENABLED", "true")
    monkeypatch.setenv("PWC_V2_SHADOW_ROLES", "all")
    assert pwc_v2_shadow_eligible({"role": "student"}) is True
    assert pwc_v2_shadow_eligible({"role": None}) is True
    monkeypatch.setenv("PWC_V2_SHADOW_ROLES", "admin,super_admin")
    assert pwc_v2_shadow_eligible({"role": "student"}) is False
