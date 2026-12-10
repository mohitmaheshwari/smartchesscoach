"""The connect-a-name check: does the account exist, and what is the student told.

Nothing here touches the network. `account_exists` takes an injectable client
for exactly this reason, and the sync tests use a fake Mongo.

The bug these cover (2026-12-09): a real student's `chess_com_username` was
stored as "p" and `lichess_username` as "u" eleven seconds after they signed
up, because the one endpoint the website calls validated nothing. The sync then
retried those names every five minutes for ever.
"""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import platform_account as pa  # noqa: E402


class FakeResponse:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("no body")
        return self._body


class FakeClient:
    """Answers one canned response, and records what was asked."""

    def __init__(self, response=None, raises=None):
        self._response = response
        self._raises = raises
        self.calls = []

    async def get(self, url, headers=None):
        self.calls.append((url, headers))
        if self._raises is not None:
            raise self._raises
        return self._response


# --- which endpoint is asked -------------------------------------------------

def test_asks_the_profile_endpoint_not_the_archives():
    """The games list cannot answer existence: empty is also a real newcomer."""
    assert pa.profile_url("hikaru", pa.CHESSCOM) == "https://api.chess.com/pub/player/hikaru"
    assert pa.profile_url("hikaru", pa.LICHESS) == "https://lichess.org/api/user/hikaru"
    for url in (pa.profile_url("hikaru", pa.CHESSCOM), pa.profile_url("hikaru", pa.LICHESS)):
        assert "/games" not in url
        assert "archive" not in url


def test_unknown_platform_and_empty_name_have_no_url():
    assert pa.profile_url("hikaru", "playchess") is None
    assert pa.profile_url("   ", pa.CHESSCOM) is None


# --- the name goes into the URL safely ---------------------------------------

@pytest.mark.parametrize("platform", [pa.CHESSCOM, pa.LICHESS])
def test_a_capitalised_name_is_asked_about_in_lower_case(platform):
    """Measured 2026-12-10: api.chess.com answers 301 for "Hikaru" and 200 for
    "hikaru". A student typing their own name with capitals is ordinary, and a
    301 read as UNAVAILABLE would stop a perfectly good name."""
    assert pa.profile_url("HiKaRu", platform) == pa.profile_url("hikaru", platform)
    assert "HiKaRu" not in pa.profile_url("HiKaRu", platform)


@pytest.mark.parametrize("name", ["hikaru/stats", "thibault/activity", "a\\b", "a?b", "a#b", "a%2Fb", "two words"])
@pytest.mark.parametrize("platform", [pa.CHESSCOM, pa.LICHESS])
def test_a_name_that_could_address_another_endpoint_is_refused_unasked(name, platform):
    """Measured 2026-12-10: /pub/player/hikaru/stats answers 200 and
    /api/user/thibault/activity answers 200, so a name with a slash would have
    been reported as an existing account. No username can hold these."""
    assert pa.profile_url(name, platform) is None


@pytest.mark.parametrize("name", ["hikaru/stats", "two words"])
def test_such_a_name_is_not_found_and_no_request_goes_out(name):
    client = FakeClient(FakeResponse(200, {"username": "hikaru"}))
    assert asyncio.run(pa.account_exists(name, pa.CHESSCOM, client=client)) == pa.NOT_FOUND
    assert client.calls == []


@pytest.mark.parametrize("name", ["hikaru", "magnus-c", "a_b", "Player99"])
@pytest.mark.parametrize("platform", [pa.CHESSCOM, pa.LICHESS])
def test_an_ordinary_name_is_still_asked_about(name, platform):
    """The shape test refuses only what cannot be a username. Being stricter
    than that would refuse a real student."""
    assert pa.profile_url(name, platform) is not None


def test_the_owned_client_follows_redirects():
    """chess.com's 301 has to be followed, and the test client cannot show it."""
    import inspect
    src = inspect.getsource(pa.account_exists)
    assert "follow_redirects=True" in src


def test_a_body_that_is_not_a_profile_never_raises():
    """A lichess endpoint that is not a profile answers a JSON list, and
    `.get` on it raised out of a function that promises never to -- a 500 on
    the student's link request. Measured 2026-12-10 on /api/user/x/activity."""
    client = FakeClient(FakeResponse(200, [{"games": 1}]))
    assert asyncio.run(pa.account_exists("x", pa.LICHESS, client=client)) == pa.EXISTS


def test_410_gone_counts_as_not_found():
    """The other clean 'there is nothing here'. As UNAVAILABLE it would save
    the name and retry it for ever."""
    client = FakeClient(FakeResponse(410))
    assert asyncio.run(pa.account_exists("gone", pa.CHESSCOM, client=client)) == pa.NOT_FOUND


# --- the three answers -------------------------------------------------------

@pytest.mark.parametrize("platform", [pa.CHESSCOM, pa.LICHESS])
def test_404_is_not_found(platform):
    client = FakeClient(FakeResponse(404))
    assert asyncio.run(pa.account_exists("p", platform, client=client)) == pa.NOT_FOUND


def test_200_exists_on_chesscom():
    client = FakeClient(FakeResponse(200, {"username": "hikaru"}))
    assert asyncio.run(pa.account_exists("hikaru", pa.CHESSCOM, client=client)) == pa.EXISTS


def test_200_exists_on_lichess():
    client = FakeClient(FakeResponse(200, {"id": "hikaru", "closed": False}))
    assert asyncio.run(pa.account_exists("hikaru", pa.LICHESS, client=client)) == pa.EXISTS


@pytest.mark.parametrize("body", [{"closed": True}, {"disabled": True}])
def test_lichess_closed_account_counts_as_not_found(body):
    """A closed lichess account answers 200. Its games cannot be read, so
    treating it as a working link would leave the student waiting for ever."""
    client = FakeClient(FakeResponse(200, body))
    assert asyncio.run(pa.account_exists("gone", pa.LICHESS, client=client)) == pa.NOT_FOUND


def test_lichess_200_without_a_readable_body_still_exists():
    client = FakeClient(FakeResponse(200, None))
    assert asyncio.run(pa.account_exists("hikaru", pa.LICHESS, client=client)) == pa.EXISTS


@pytest.mark.parametrize("status", [429, 500, 502, 503, 301, 403])
def test_anything_that_is_not_a_clean_404_is_unavailable(status):
    """Guessing NOT_FOUND here would tell a student their own name is wrong."""
    client = FakeClient(FakeResponse(status))
    assert asyncio.run(pa.account_exists("hikaru", pa.CHESSCOM, client=client)) == pa.UNAVAILABLE


@pytest.mark.parametrize("error", [TimeoutError("slow"), OSError("dns"), RuntimeError("x")])
def test_a_transport_failure_is_unavailable_and_never_raises(error):
    client = FakeClient(raises=error)
    assert asyncio.run(pa.account_exists("hikaru", pa.LICHESS, client=client)) == pa.UNAVAILABLE


def test_a_generic_user_agent_is_sent_with_no_personal_details():
    """Chess.com asks automated clients to identify themselves; the student's
    own details must not go out with the request."""
    client = FakeClient(FakeResponse(200, {"username": "hikaru"}))
    asyncio.run(pa.account_exists("hikaru", pa.CHESSCOM, client=client))
    _url, headers = client.calls[0]
    assert headers["User-Agent"] == "ChessCoachAI/1.0"
    assert "@" not in str(headers)


# --- what the student reads --------------------------------------------------

def test_the_two_sentences_name_the_platform_and_carry_no_numbers():
    for platform, label in ((pa.CHESSCOM, "Chess.com"), (pa.LICHESS, "Lichess")):
        refusal, kept = pa.messages("p", platform)
        assert label in refusal and label in kept
        assert "can't find that name" in refusal
        assert "saved your name" in kept
        assert not any(ch.isdigit() for ch in refusal + kept)


def test_the_refusal_does_not_quote_the_name_back_as_a_url_or_field():
    """Plain words only: no 'chess_com_username', no endpoint, no status code."""
    for platform in (pa.CHESSCOM, pa.LICHESS):
        for sentence in pa.messages("p", platform):
            assert "username" not in sentence.lower()
            assert "http" not in sentence
            assert "404" not in sentence
