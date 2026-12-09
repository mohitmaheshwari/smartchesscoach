"""Canonical rollout and version contract for Play with Coach.

This module does not decide chess, choose a focus, or render coaching text.
It answers one product question: which Play with Coach experience may this
user start?  Active sessions store the resolved version so a flag change
cannot swap interaction controllers in the middle of a game.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Mapping


LEGACY_EXPERIENCE = "legacy"
UNIFIED_V1_EXPERIENCE = "unified_v1"
UNIFIED_V1_FEATURE_KEY = "pwc_unified_experience_v1"
PWC_V2_SHADOW_FEATURE_KEY = "pwc_v2_shadow"

# "everyone", spelled the same way as in services/focus_bridge.py. A rollout
# that means everyone should not have to enumerate the role names: measured
# against production 2026-12-09, the 83 accounts with a coach file hold four
# different roles (78 `user`, 2 `student`, 2 `super_admin`, 1 `admin`), and a
# list naming three of them silently excludes the fourth. The defaults below
# are unchanged, so this on its own opens nothing.
ALL_ROLES = "all"


def _role_matches(user_role: Any, roles: set[str]) -> bool:
    """Is this role inside a rollout list?

    Shared by both rollouts in this module on purpose. In focus_bridge the
    sentinel had been added to only one of two checks, so "open it to
    everyone" worked on one surface and excluded the same students from the
    other. Routing both through one function is what stops that here.

    An absent role is an ordinary player, not "no role".
    """
    if ALL_ROLES in roles:
        return True
    return str(user_role or "user").strip().lower() in roles


def _parse_roles(env_name: str, default: str) -> set[str]:
    """Read a rollout list: comma-separated, trimmed, lower-cased.

    Lower-casing matters. The role is normalised before the comparison, so
    `...ROLES=Admin,User` would be set, read back, and match nobody, with
    nothing anywhere saying so.
    """
    raw = os.environ.get(env_name, default)
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def _flag_enabled() -> bool:
    return (
        os.environ.get("PWC_UNIFIED_EXPERIENCE_V1_ENABLED", "false").lower()
        == "true"
    )


def _rollout_roles() -> set[str]:
    return _parse_roles(
        "PWC_UNIFIED_EXPERIENCE_V1_ROLES",
        "admin,super_admin",
    )


def _v2_shadow_flag_enabled() -> bool:
    return os.environ.get("PWC_V2_SHADOW_ENABLED", "false").lower() == "true"


def _v2_shadow_rollout_roles() -> set[str]:
    return _parse_roles("PWC_V2_SHADOW_ROLES", "admin,super_admin")


def pwc_v2_shadow_eligible(user_doc: Mapping[str, Any] | None) -> bool:
    """Admit read-only V2 comparison without changing the live experience.

    This is intentionally separate from ``preferred_experience_version``.
    Shadow eligibility may record policy comparisons on an existing Unified V1
    turn, but it can never make the browser request or render a V2 runtime.
    """
    if not _v2_shadow_flag_enabled():
        return False

    user_doc = user_doc or {}
    feature_flags = user_doc.get("feature_flags") or {}
    explicit = feature_flags.get(PWC_V2_SHADOW_FEATURE_KEY)
    if explicit is False:
        return False
    if explicit is True:
        return True

    return _role_matches(user_doc.get("role"), _v2_shadow_rollout_roles())


def unified_v1_eligible(user_doc: Mapping[str, Any] | None) -> bool:
    """Return eligibility under the global kill switch and user rollout.

    An explicit per-user False always opts out.  An explicit True admits a
    user only while the global kill switch is on.  Otherwise the role cohort
    controls admission.
    """
    if not _flag_enabled():
        return False

    user_doc = user_doc or {}
    feature_flags = user_doc.get("feature_flags") or {}
    explicit = feature_flags.get(UNIFIED_V1_FEATURE_KEY)
    if explicit is False:
        return False
    if explicit is True:
        return True

    return _role_matches(user_doc.get("role"), _rollout_roles())


def preferred_experience_version(
    user_doc: Mapping[str, Any] | None,
) -> str:
    return (
        UNIFIED_V1_EXPERIENCE
        if unified_v1_eligible(user_doc)
        else LEGACY_EXPERIENCE
    )


def resolve_requested_experience_version(
    requested: Any,
    user_doc: Mapping[str, Any] | None,
) -> str:
    """Resolve a start request without changing legacy clients implicitly."""
    requested_value = str(requested or LEGACY_EXPERIENCE).strip().lower()
    if requested_value == LEGACY_EXPERIENCE:
        return LEGACY_EXPERIENCE
    if requested_value != UNIFIED_V1_EXPERIENCE:
        raise ValueError("unknown Play with Coach experience version")
    if not unified_v1_eligible(user_doc):
        raise PermissionError("unified Play with Coach is not enabled")
    return UNIFIED_V1_EXPERIENCE


async def build_experience_config(
    db: Any,
    user_id: str,
) -> Dict[str, Any]:
    """Build the pre-setup capability response from canonical services."""
    user_doc = await db.users.find_one(
        {"user_id": user_id},
        {"_id": 0, "role": 1, "feature_flags": 1},
    )
    version = preferred_experience_version(user_doc)

    from subscription_service import can_start_pwc_session

    coach_access = await can_start_pwc_session(db, user_id)
    coaching_context = None
    if version == UNIFIED_V1_EXPERIENCE:
        from services.focus_bridge import build_coaching_context

        coaching_context = await build_coaching_context(
            db,
            user_id,
            surface="coach_play",
        )

    return {
        "experience_version": version,
        "unified_enabled": version == UNIFIED_V1_EXPERIENCE,
        "defaults": {
            "user_color": "white",
            "time_control": "15+10",
        },
        "access": {
            "coach": coach_access,
            "play": {
                "allowed": True,
                "reason": None,
            },
        },
        "coaching_context": coaching_context,
    }


__all__ = [
    "LEGACY_EXPERIENCE",
    "UNIFIED_V1_EXPERIENCE",
    "UNIFIED_V1_FEATURE_KEY",
    "PWC_V2_SHADOW_FEATURE_KEY",
    "build_experience_config",
    "preferred_experience_version",
    "resolve_requested_experience_version",
    "pwc_v2_shadow_eligible",
    "unified_v1_eligible",
]
