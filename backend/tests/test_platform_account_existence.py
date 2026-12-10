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
