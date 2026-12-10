"""The two addresses anyone can post to without signing in.

POST /waitlist told a stranger whether an email was already on the list, and
let a second request rewrite the first person's name and note. Neither it nor
POST /analytics/events had any limit on how often one caller could post.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import routes.product_events as product_events
import routes.waitlist as waitlist


class _Collection:
    def __init__(self):
        self.rows = []

    async def find_one(self, query, projection=None):
        for row in self.rows:
            if all(row.get(k) == v for k, v in query.items()):
                return dict(row)
        return None

    async def update_one(self, query, update):
        for row in self.rows:
            if all(row.get(k) == v for k, v in query.items()):
                row.update(update["$set"])

    async def insert_one(self, doc):
        self.rows.append(dict(doc))

    async def insert_many(self, docs, ordered=True):
        self.rows.extend(docs)


class _DB(dict):
    def __missing__(self, name):
        self[name] = _Collection()
        return self[name]


@pytest.fixture
def db(monkeypatch):
    fake = _DB()
    monkeypatch.setattr(waitlist, "db", fake)
    monkeypatch.setattr(product_events, "db", fake)
    for limit in (
        getattr(waitlist, "WAITLIST_LIMIT", None),
        getattr(product_events, "EVENTS_LIMIT", None),
    ):
        if limit is not None:
            limit.reset()
    return fake


@pytest.fixture
def client(db):
    app = FastAPI()
    app.include_router(waitlist.router, prefix="/api")
    app.include_router(product_events.router, prefix="/api/analytics")
    return TestClient(app)


def _ask(client, email="child@example.com", at="203.0.113.7", **fields):
    return client.post(
        "/api/waitlist", json={"email": email, **fields}, headers={"X-Real-IP": at}
    )


# ---------------------------------------------------------------- waitlist


def test_the_answer_is_the_same_whether_or_not_the_email_is_on_the_list(client, db):
    first = _ask(client)
    again = _ask(client)
    db["waitlist"].rows[0]["status"] = "invited"
    invited = _ask(client)

    assert first.status_code == 200
    assert first.content == again.content == invited.content
    assert set(first.json()) == {"ok", "message"}
    assert len(db["waitlist"].rows) == 1


def test_asking_again_changes_nothing_the_first_person_wrote(client, db):
    _ask(client, name="Asha", note="I play on Sundays", source="landing")
    db["waitlist"].rows[0].update(
        status="invited", invited_at="2026-12-01", invited_by="coach"
    )
    before = dict(db["waitlist"].rows[0])

    _ask(client, name="Someone else", note="rude words", source="pricing_pro")

    after = dict(db["waitlist"].rows[0])
    before.pop("last_requested_at")
    after.pop("last_requested_at")
    assert after == before


@pytest.mark.parametrize("email", [
    "", "@", "@@@@@", "a b@example.com", "no-at-sign.com", "two@at@example.com",
    "child@nodot", "child@.com", "child@example.", "child@example..com",
    "x" * 310 + "@example.com",
])
def test_an_email_that_cannot_be_real_is_refused(client, db, email):
    assert _ask(client, email=email).status_code == 400
    assert db["waitlist"].rows == []


@pytest.mark.parametrize("email", [
    "a@b.co", "first.last+chess@mail.school.edu.in", "  Child@Example.COM ",
    "x" * 308 + "@example.com",
])
def test_an_ordinary_email_is_accepted(client, db, email):
    assert _ask(client, email=email).status_code == 200
    assert db["waitlist"].rows[0]["email"] == email.strip().lower()


def test_a_class_can_all_ask_but_one_place_cannot_ask_forever(client, db):
    for child in range(30):
        assert _ask(client, email=f"child{child}@example.com").status_code == 200

    codes = [_ask(client, email=f"made-up{n}@example.com").status_code for n in range(200)]
    assert codes[-1] == 429
    assert len(db["waitlist"].rows) <= 60

    refused = _ask(client)
    assert refused.json() == {"detail": waitlist.TOO_MANY}
    # Somebody else, somewhere else, is not affected.
    assert _ask(client, at="198.51.100.4").status_code == 200


def test_a_made_up_forwarding_header_does_not_buy_a_fresh_start(client, db):
    codes = [
        client.post(
            "/api/waitlist",
            json={"email": f"made-up{n}@example.com"},
            headers={"X-Real-IP": "203.0.113.7", "X-Forwarded-For": f"10.0.0.{n}"},
        ).status_code
        for n in range(100)
    ]
    assert codes[-1] == 429


# ------------------------------------------------------------------ events


def _send(client, count=1, at="203.0.113.7"):
    return client.post(
        "/api/analytics/events",
        json={"events": [{"event": "funnel_landing_viewed"}] * count},
        headers={"X-Real-IP": at},
    )


def test_a_class_browsing_at_once_loses_no_events(client, db):
    # Thirty children for a minute: the page sends at most every 4 seconds.
    for _ in range(30 * 15):
        assert _send(client, count=4).json() == {"stored": 4}


def test_events_over_the_limit_are_dropped_and_never_an_error(client, db):
    answers = [_send(client, count=50) for _ in range(100)]
    assert {a.status_code for a in answers} == {200}
    assert answers[-1].json() == {"stored": 0}
    assert len(db["product_events"].rows) == 3000
    assert _send(client, at="198.51.100.4").json() == {"stored": 1}


# --------------------------------------------------------------- the limit


def _limit(**kwargs):
    from services.request_limits import RequestLimit

    clock = SimpleNamespace(now=0.0)
    return RequestLimit(clock=lambda: clock.now, **kwargs), clock


def test_the_wait_ends():
    limit, clock = _limit(limit=2, window_seconds=60)
    assert [limit.allow("a") for _ in range(3)] == [True, True, False]
    clock.now = 59.9
    assert limit.allow("a") is False
    clock.now = 60
    assert limit.allow("a") is True


def test_memory_is_bounded_and_the_oldest_caller_is_forgotten_first():
    limit, clock = _limit(limit=1, window_seconds=60, max_callers=100)
    for n in range(5000):
        clock.now = n / 1000
        limit.allow(str(n))
        assert len(limit) <= 100
    assert limit.allow("4999") is False


def test_a_caller_whose_window_restarts_is_not_the_oldest():
    limit, clock = _limit(limit=1, window_seconds=10, max_callers=2)
    limit.allow("first")
    clock.now = 5
    limit.allow("second")
    clock.now = 10
    limit.allow("first")
    clock.now = 11
    limit.allow("third")
    assert limit.allow("first") is False


@pytest.mark.parametrize("headers, host, expected", [
    ({"x-real-ip": "203.0.113.7"}, "172.18.0.1", "203.0.113.7"),
    ({"x-real-ip": "203.0.113.7", "x-forwarded-for": "1.2.3.4"}, None, "203.0.113.7"),
    ({"x-forwarded-for": "1.2.3.4"}, "172.18.0.1", None),
    ({"x-real-ip": "not an address"}, "172.18.0.1", None),   # only our own nginx
    ({}, "127.0.0.1", None),
    ({}, "8.8.8.8", "8.8.8.8"),
    ({"x-real-ip": "::ffff:203.0.113.7"}, None, "203.0.113.7"),
    ({}, None, None),
])
def test_the_caller_is_the_address_our_own_web_server_saw(headers, host, expected):
    from services.request_limits import caller_address

    request = SimpleNamespace(
        headers=headers, client=SimpleNamespace(host=host) if host else None
    )
    assert caller_address(request) == expected


def test_one_home_connection_is_one_caller_on_the_newer_addresses_too():
    from services.request_limits import caller_address

    def at(address):
        return caller_address(SimpleNamespace(headers={"x-real-ip": address}, client=None))

    assert at("2001:db8:1:2::1") == at("2001:db8:1:2:ffff::9")
    assert at("2001:db8:1:2::1") != at("2001:db8:1:3::1")


def test_a_request_with_no_address_at_all_still_works():
    from services.request_limits import caller_address

    assert caller_address(SimpleNamespace()) is None


def test_if_nginx_stops_saying_who_is_calling_the_form_stays_open(client, db):
    """One shared limit would shut the form for every family at once."""
    codes = {
        client.post("/api/waitlist", json={"email": f"child{n}@example.com"}).status_code
        for n in range(70)
    }
    assert codes == {200}


def test_the_api_is_still_one_process():
    """The counts live in memory, so a second process would double every limit."""
    dockerfile = (BACKEND.parent / "Dockerfile.backend").read_text(encoding="utf-8")
    start = [line for line in dockerfile.splitlines() if line.startswith("CMD")][-1]
    assert "uvicorn" in start
    assert "--workers" not in start and "gunicorn" not in start
