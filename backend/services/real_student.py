"""Who counts as a real student. One test, in one place.

Three kinds of account exist that are not somebody learning chess: the local
dev user, a demo account (`is_demo`, set at
`routes/auth.py:1471`), and an account we marked ourselves
(`analytics_excluded`, declared at `routes/auth.py:94`). Until now only
`coaching_conversation_runtime.py` asked the question, inline, so nothing else
could.

Why anything else needs to ask
------------------------------
Analysing a game publishes positions into two pools that real students are
served from -- `community_puzzles` (`puzzle_extraction_service.py`) and
`community_training_positions` (`community_training_service.py`,
`coach_puzzle_extractor.py`) -- and nothing asked whose account it was. Fifteen
throwaway speed-test accounts put at least 501 positions into the shared pool
that way (measured 2026-12-15). The positions were sound; they were simply not
anybody's real game.

A real student is the default
-----------------------------
`feeds_the_shared_pools` says no ONLY when it is sure. A missing document, a
missing flag, or a database error all mean yes, because a real student losing
their own puzzles to a failed lookup is far worse than a test account slipping
one in.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Mapping, Optional

logger = logging.getLogger(__name__)

# The projection a caller needs to answer this from a document it is already
# reading. Keeps a second database round trip off the conversation path.
ACCOUNT_FLAG_FIELDS = {"_id": 0, "is_demo": 1, "analytics_excluded": 1}


def dev_user_id() -> str:
    """The local dev account's id, without importing a route module eagerly."""
    try:                       # lazy: a service must not import a route module
        from routes.auth import DEV_USER_ID as _dev
        return str(_dev)
    except Exception:          # noqa: BLE001
        return os.environ.get("DEV_USER_ID", "dev_user_local")


def account_is_not_a_real_student(account: Optional[Mapping[str, Any]],
                                  user_id: str) -> bool:
    """Pure: decide from a document the caller already has.

    `account` may be None (no such user, or the read failed). That is not a
    reason to call somebody fake, so it answers False.
    """
    if user_id and user_id == dev_user_id():
        return True
    if not account:
        return False
    return bool(account.get("is_demo") or account.get("analytics_excluded"))


async def feeds_the_shared_pools(db, user_id: str) -> bool:
    """May this account's games go into the pools other students are served?

    True unless we are sure the account is not a real student. Never raises.
    """
    if not user_id:
        return True
    if user_id == dev_user_id():
        return False
    try:
        account = await db.users.find_one({"user_id": user_id}, ACCOUNT_FLAG_FIELDS)
    except Exception as exc:                               # noqa: BLE001
        # Behave exactly as before this module existed.
        logger.warning("real_student: account flags unavailable for %s (%s)",
                       user_id, str(exc)[:120])
        return True
    return not account_is_not_a_real_student(account, user_id)
