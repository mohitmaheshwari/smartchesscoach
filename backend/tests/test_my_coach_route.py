"""My Coach reads Home 3's answer under its own surface, behind the page-2 gate."""
import asyncio
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi import HTTPException

from routes import my_coach
from routes.page_two import PAGE_TWO_SURFACES, require_page_two
from services.coaching_relationship import HOME_SURFACES


def _request(view_as=None):
    return types.SimpleNamespace(state=types.SimpleNamespace(view_as=view_as))


def test_my_coach_is_a_page_two_surface_and_a_home_surface():
    assert "my_coach" in PAGE_TWO_SURFACES
    assert "my_coach" in HOME_SURFACES


def test_the_page_is_home_three_under_its_own_surface(monkeypatch):
    seen = {}

    async def page(db, user, tz, store=True, surface="home_3"):
        seen.update(user=user, tz=tz, store=store, surface=surface)
        return {"today": []}

    monkeypatch.setattr(my_coach.home_three, "page", page)
    user = types.SimpleNamespace(user_id="u1")
    out = asyncio.run(my_coach.get_page(_request(), tz="Asia/Kolkata", user=user))
    # "noticed" is the trait card (K16): None here, because this page has no
    # database behind it and the card never costs the student their page.
    assert out == {"today": [], "session": None, "noticed": None}
    assert seen == {"user": {"user_id": "u1"}, "tz": "Asia/Kolkata",
                    "store": True, "surface": "my_coach"}


def test_viewing_as_someone_stores_nothing(monkeypatch):
    seen = {}

    async def page(db, user, tz, store=True, surface="home_3"):
        seen["store"] = store
        return {}

    monkeypatch.setattr(my_coach.home_three, "page", page)
    asyncio.run(my_coach.get_page(_request(view_as="u2"), tz=None,
                                  user=types.SimpleNamespace(user_id="u1")))
    assert seen["store"] is False


def test_an_account_outside_the_gate_gets_404(monkeypatch):
    monkeypatch.setenv("PAGE_TWO_EMAILS", "someone@example.com")
    out = types.SimpleNamespace(email="other@example.com", user_id="u", role="user")
    with pytest.raises(HTTPException) as err:
        asyncio.run(require_page_two(out))
    assert err.value.status_code == 404


def test_the_route_uses_the_gate():
    route = next(r for r in my_coach.router.routes if r.path == "/my-coach")
    deps = [d.call for d in route.dependant.dependencies]
    assert require_page_two in deps
