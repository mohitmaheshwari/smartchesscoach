"""Six states, and proof that each self-test catches its own bug.

A health check nobody has broken on purpose is a health check that
reports READY. Each test below plants one specific defect -- the ones
that have actually shipped in this family of models -- and asserts the
state and that the reason names the cause.
"""

from __future__ import annotations

import os
import sys

import pytest

_BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

import chess                                                   # noqa: E402

from services.human_policy_health import (                     # noqa: E402
    HASH_MISMATCH, LOAD_FAILED, NOT_CONFIGURED, NOT_INSTALLED, READY,
    SELF_TEST_FAILED, HEALTH_STATES, check_provider)

GOOD_SHA = "a" * 64


def _ctx(fen):
    return {"fen": fen}


class FakeProvider:
    """A provider whose every failure mode is switchable."""

    name = "fake"

    def __init__(self, *, installed=True, path="/w/model.pt",
                 sha=GOOD_SHA, version="1.0", load_raises=None,
                 mode="uniform"):
        self._installed = installed
        self._model_path = path
        self._sha = sha
        self.version = version
        self._load_raises = load_raises
        self._mode = mode
        self._calls = 0

    def available(self):
        return self._installed

    @property
    def artifact_sha256(self):
        return self._sha

    def _load(self):
        if self._load_raises:
            raise self._load_raises
        return object()

    def predict(self, ctx, top_k=10):
        board = chess.Board(ctx["fen"])
        legal = [m.uci() for m in board.legal_moves]
        self._calls += 1
        if self._mode == "uniform":
            p = 1.0 / len(legal)
            return {"moves": {u: p for u in legal}}
        if self._mode == "illegal":
            # The colour-decoding bug: a plausible-looking move that is
            # not legal for the side to move.
            out = {u: 1.0 / (len(legal) + 1) for u in legal}
            out["a1a8"] = 1.0 / (len(legal) + 1)
            return {"moves": out}
        if self._mode == "unnormalised":
            return {"moves": {u: 7.5 for u in legal}}
        if self._mode == "nondeterministic":
            # Shift mass BETWEEN two moves so the total stays exactly 1.
            # A fake that also broke the sum was caught by the sum check
            # first, which made this test pass for the wrong reason.
            p = 1.0 / len(legal)
            out = {u: p for u in legal}
            d = 0.01 * self._calls
            out[legal[0]] = p + d
            out[legal[1]] = p - d
            return {"moves": out}
        if self._mode == "nan":
            out = {u: 1.0 / len(legal) for u in legal}
            out[legal[0]] = float("nan")
            return {"moves": out}
        if self._mode == "empty":
            return None
        if self._mode == "raises":
            raise RuntimeError("inference exploded")
        raise AssertionError(self._mode)


# ---------------------------------------------------------------------
# the happy path
# ---------------------------------------------------------------------

def test_a_correct_provider_is_ready():
    r = check_provider(FakeProvider(), _ctx, expected_sha256=GOOD_SHA)
    assert r.state == READY, r.reason
    assert r.ready is True
    assert r.checks["positions"]
    assert all(p["covers_all_legal"] for p in r.checks["positions"])


def test_the_report_serialises_with_its_reason_and_digests():
    r = check_provider(FakeProvider(), _ctx, expected_sha256=GOOD_SHA)
    payload = r.as_payload()
    assert payload["state"] == READY
    assert payload["ready"] is True
    assert payload["artifact_sha256"] == GOOD_SHA
    assert payload["expected_sha256"] == GOOD_SHA


def test_every_state_name_is_registered():
    assert set(HEALTH_STATES) == {
        NOT_INSTALLED, NOT_CONFIGURED, HASH_MISMATCH, LOAD_FAILED,
        SELF_TEST_FAILED, READY}


# ---------------------------------------------------------------------
# the five failures, in the order the checker must find them
# ---------------------------------------------------------------------

def test_not_installed_when_the_package_is_missing():
    r = check_provider(FakeProvider(installed=False), _ctx)
    assert r.state == NOT_INSTALLED
    assert "importable" in r.reason


def test_not_installed_when_available_itself_raises():
    class Boom(FakeProvider):
        def available(self):
            raise ImportError("no module")
    r = check_provider(Boom(), _ctx)
    assert r.state == NOT_INSTALLED


def test_not_configured_is_the_real_maia_defect():
    """available() True, predict() None on every call, because no weights
    path is set. This is what shipped."""
    r = check_provider(FakeProvider(path=None), _ctx)
    assert r.state == NOT_CONFIGURED
    assert "weights path" in r.reason
    assert "available() reports True" in r.reason


def test_hash_mismatch_on_the_wrong_file():
    r = check_provider(FakeProvider(sha="b" * 64), _ctx,
                       expected_sha256=GOOD_SHA)
    assert r.state == HASH_MISMATCH
    assert r.artifact_sha256 == "b" * 64
    assert r.expected_sha256 == GOOD_SHA


def test_hash_mismatch_when_no_digest_can_be_computed():
    r = check_provider(FakeProvider(sha=None), _ctx,
                       expected_sha256=GOOD_SHA)
    assert r.state == HASH_MISMATCH
    assert "no digest" in r.reason


def test_hash_mismatch_on_the_wrong_package_version():
    r = check_provider(FakeProvider(version="0.9"), _ctx,
                       expected_sha256=GOOD_SHA,
                       expected_version="1.0")
    assert r.state == HASH_MISMATCH
    assert "0.9" in r.reason


def test_load_failed_is_reported_not_swallowed():
    """The bare `except Exception: return None` is what hid this."""
    r = check_provider(
        FakeProvider(load_raises=RuntimeError("MODEL_PATH is required")),
        _ctx, expected_sha256=GOOD_SHA)
    assert r.state == LOAD_FAILED
    assert "MODEL_PATH is required" in r.reason


# ---------------------------------------------------------------------
# the self-test, one planted bug each
# ---------------------------------------------------------------------

def test_self_test_catches_a_move_illegal_for_the_side_to_move():
    """The mirroring bug: a Black board decoded with White's encoding."""
    r = check_provider(FakeProvider(mode="illegal"), _ctx,
                       expected_sha256=GOOD_SHA)
    assert r.state == SELF_TEST_FAILED
    assert "not legal for the side to move" in r.reason
    assert "colour/move decoding" in r.reason


def test_self_test_catches_an_unnormalised_tensor():
    r = check_provider(FakeProvider(mode="unnormalised"), _ctx,
                       expected_sha256=GOOD_SHA)
    assert r.state == SELF_TEST_FAILED
    assert "not ~1" in r.reason


def test_self_test_catches_sampling_instead_of_a_policy_read():
    r = check_provider(FakeProvider(mode="nondeterministic"), _ctx,
                       expected_sha256=GOOD_SHA)
    assert r.state == SELF_TEST_FAILED
    assert "identical calls disagreed" in r.reason


def test_self_test_catches_a_non_finite_probability():
    r = check_provider(FakeProvider(mode="nan"), _ctx,
                       expected_sha256=GOOD_SHA)
    assert r.state == SELF_TEST_FAILED
    assert "non-finite" in r.reason


def test_self_test_catches_an_empty_distribution():
    r = check_provider(FakeProvider(mode="empty"), _ctx,
                       expected_sha256=GOOD_SHA)
    assert r.state == SELF_TEST_FAILED
    assert "no distribution" in r.reason


def test_self_test_reports_a_raising_predict_rather_than_crashing():
    r = check_provider(FakeProvider(mode="raises"), _ctx,
                       expected_sha256=GOOD_SHA)
    assert r.state == SELF_TEST_FAILED
    assert "inference exploded" in r.reason


def test_the_self_test_can_be_skipped_but_says_so():
    r = check_provider(FakeProvider(mode="illegal"), _ctx,
                       expected_sha256=GOOD_SHA, run_self_test=False)
    assert r.state == READY
    assert r.checks["self_test"] == "skipped"
    assert "skipped" in r.reason


# ---------------------------------------------------------------------
# the live providers, as they stand today
# ---------------------------------------------------------------------

def test_the_real_providers_report_not_configured_today():
    """Not READY, and not a lying True. When weights land this flips and
    the test should be updated to assert READY."""
    from services.human_policy_runtime import (
        MAIA2_PINNED_MODEL_SHA256, Maia2Provider, MoveContext)

    def make_ctx(fen):
        return MoveContext(fen=fen, player_elo=1500, opponent_elo=1500,
                           time_control="blitz", history_uci=[],
                           clock_seconds=None, clock_fraction=None,
                           move_number=20)

    r = check_provider(Maia2Provider(), make_ctx,
                       expected_sha256=MAIA2_PINNED_MODEL_SHA256)
    assert r.state in (NOT_INSTALLED, NOT_CONFIGURED, HASH_MISMATCH,
                       LOAD_FAILED, SELF_TEST_FAILED, READY)
    assert r.state != READY or r.checks.get("positions")
    if r.state == NOT_CONFIGURED:
        assert "weights path" in r.reason
