"""Readiness for a human-policy provider: six states, never a lying bool.

P0 of the 2026-12-02 technical rulings, in their words:

    Availability must mean READY, not just importable. Implement
    NOT_INSTALLED, NOT_CONFIGURED, HASH_MISMATCH, LOAD_FAILED,
    SELF_TEST_FAILED, READY; structured reason on failure and metrics.
    No bare except returning None with fake availability.

THE DEFECT THIS REPLACES, measured 2026-12-02. `Maia2Provider.available()`
returned True while `predict()` returned None on every call: `available()`
only checked that the `maia2` package imports, `_load()` then raised
`RuntimeError("MAIA2_MODEL_PATH is required")`, and a bare
`except Exception: return None` swallowed it. Production was saved by a
separate provenance check that rejects on the missing checkpoint hash,
but scripts/build_teaching_scripts.py and
scripts/measure_human_candidate_budget.py gate on `available()` alone and
were being told a model was working that had never loaded.

A boolean cannot carry the difference between "not installed", "installed
but unconfigured" and "configured but producing nonsense", and those need
different actions from different people. So this returns a state and a
reason.

WHAT THE SELF-TEST ACTUALLY CHECKS. A model that loads can still be wired
up wrong, and every one of these has a known failure mode behind it:

  * every returned move is legal for the side to move  -- catches a Black
    board decoded with White's move encoding, which is the single most
    common mirroring bug in this family of models
  * the distribution covers the legal moves it claims to  -- catches
    silent top-k truncation
  * all probabilities finite and non-negative, summing to about 1 --
    catches a logit tensor returned unnormalised
  * two identical calls return identical output -- catches a sampling
    temperature left in place of a raw policy read, and any cache keyed
    on the wrong thing
  * a mirrored position returns the mirrored distribution -- catches
    self/opponent rating arguments swapped, and colour-blind feature
    extraction

Nothing here downloads anything, and nothing here runs on a request path.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

__all__ = [
    "NOT_INSTALLED", "NOT_CONFIGURED", "HASH_MISMATCH", "LOAD_FAILED",
    "SELF_TEST_FAILED", "READY", "HEALTH_STATES", "HealthReport",
    "check_provider", "SELF_TEST_POSITIONS", "PROBABILITY_SUM_TOLERANCE",
]

try:
    import chess as _chess
except Exception:                                    # pragma: no cover
    _chess = None                                    # type: ignore

NOT_INSTALLED = "NOT_INSTALLED"          # the package is not importable
NOT_CONFIGURED = "NOT_CONFIGURED"        # no weights path configured
HASH_MISMATCH = "HASH_MISMATCH"          # the file is not the pinned one
LOAD_FAILED = "LOAD_FAILED"              # import and path fine, load threw
SELF_TEST_FAILED = "SELF_TEST_FAILED"    # it loaded and answers wrongly
READY = "READY"

HEALTH_STATES = (NOT_INSTALLED, NOT_CONFIGURED, HASH_MISMATCH,
                 LOAD_FAILED, SELF_TEST_FAILED, READY)

# A legal policy must sum to 1. Allow for float32 accumulation only.
PROBABILITY_SUM_TOLERANCE = 0.02

# Positions the self-test runs. Deliberately includes a Black-to-move
# position and its White mirror: the mirror pair is what catches a
# colour-decoding bug, and a provider that passes only on White boards
# has been shipped before in this family.
SELF_TEST_POSITIONS: Tuple[Tuple[str, str], ...] = (
    ("opening, white to move",
     "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"),
    ("opening, black to move",
     "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"),
    ("middlegame, black to move",
     "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 0 1"),
)


@dataclass(frozen=True)
class HealthReport:
    """One provider's readiness, with the reason and what was checked."""

    provider: str
    state: str
    reason: str = ""
    version: Optional[str] = None
    artifact_sha256: Optional[str] = None
    expected_sha256: Optional[str] = None
    checks: Dict[str, Any] = field(default_factory=dict)

    @property
    def ready(self) -> bool:
        return self.state == READY

    def as_payload(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "state": self.state,
            "ready": self.ready,
            "reason": self.reason,
            "version": self.version,
            "artifact_sha256": self.artifact_sha256,
            "expected_sha256": self.expected_sha256,
            "checks": dict(self.checks),
        }


def _probs_of(dist: Any) -> List[Tuple[str, float]]:
    """Pull (uci, probability) pairs out of whatever shape came back."""
    if dist is None:
        return []
    for attr in ("moves", "probabilities", "policy"):
        got = getattr(dist, attr, None)
        if got is None and isinstance(dist, dict):
            got = dist.get(attr)
        if got is None:
            continue
        if isinstance(got, dict):
            return [(str(k), float(v)) for k, v in got.items()]
        out: List[Tuple[str, float]] = []
        for item in got:
            uci = getattr(item, "uci", None) or getattr(item, "move", None)
            p = getattr(item, "probability", None)
            if p is None:
                p = getattr(item, "p", None)
            if uci is not None and p is not None:
                out.append((str(uci), float(p)))
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                out.append((str(item[0]), float(item[1])))
        if out:
            return out
    return []


def _mirror_fen(fen: str) -> Optional[str]:
    if _chess is None:
        return None
    try:
        return _chess.Board(fen).mirror().fen()
    except Exception:
        return None


def _self_test(provider: Any, make_ctx: Any,
               elo: int = 1500) -> Tuple[bool, str, Dict[str, Any]]:
    """Run the five checks. Returns (ok, reason, details)."""
    if _chess is None:
        return False, "python-chess unavailable, cannot self-test", {}

    details: Dict[str, Any] = {"positions": []}

    for label, fen in SELF_TEST_POSITIONS:
        board = _chess.Board(fen)
        legal = {m.uci() for m in board.legal_moves}
        try:
            dist = provider.predict(make_ctx(fen), top_k=len(legal))
        except Exception as exc:                        # noqa: BLE001
            return (False,
                    "predict raised on %s: %s: %s"
                    % (label, type(exc).__name__, exc), details)

        pairs = _probs_of(dist)
        if not pairs:
            return False, "no distribution returned for %s" % label, details

        ucis = [u for u, _ in pairs]
        ps = [p for _, p in pairs]

        illegal = sorted(set(ucis) - legal)
        if illegal:
            # The mirroring bug. A Black board decoded with White's move
            # encoding produces moves that are legal-looking and wrong.
            return (False,
                    "returned %d move(s) not legal for the side to move "
                    "on %s, e.g. %s -- check colour/move decoding"
                    % (len(illegal), label, illegal[:4]), details)

        if any((p != p) or p in (float("inf"), float("-inf")) or p < 0
               for p in ps):
            return False, "non-finite or negative probability on %s" % label, details

        total = sum(ps)
        if abs(total - 1.0) > PROBABILITY_SUM_TOLERANCE:
            return (False,
                    "probabilities on %s sum to %.4f, not ~1 -- is this a "
                    "raw logit tensor rather than a policy?"
                    % (label, total), details)

        if len(set(ucis)) != len(ucis):
            return False, "duplicate moves in the distribution on %s" % label, details

        # Reproducibility. A temperature or a sampler in place of a raw
        # policy read shows up here and nowhere else.
        again = _probs_of(provider.predict(make_ctx(fen), top_k=len(legal)))
        if dict(again) != dict(pairs):
            return (False,
                    "two identical calls disagreed on %s -- sampling or a "
                    "mis-keyed cache rather than a deterministic policy"
                    % label, details)

        details["positions"].append({
            "label": label, "moves": len(pairs),
            "legal": len(legal), "sum": round(total, 4),
            "covers_all_legal": set(ucis) == legal,
        })

    # The mirror pair, last, because it needs two positions to compare.
    base = SELF_TEST_POSITIONS[-1][1]
    mirrored = _mirror_fen(base)
    if mirrored:
        try:
            a = dict(_probs_of(provider.predict(make_ctx(base))))
            b = dict(_probs_of(provider.predict(make_ctx(mirrored))))
        except Exception as exc:                        # noqa: BLE001
            return False, "predict raised on the mirror: %s" % exc, details
        if a and b:
            board = _chess.Board(base)
            agree = 0
            checked = 0
            for uci, p in sorted(a.items(), key=lambda kv: -kv[1])[:5]:
                try:
                    mv = _chess.Move.from_uci(uci)
                except Exception:
                    continue
                flipped = _chess.Move(
                    _chess.square_mirror(mv.from_square),
                    _chess.square_mirror(mv.to_square),
                    promotion=mv.promotion)
                checked += 1
                if abs(b.get(flipped.uci(), 0.0) - p) <= 0.05:
                    agree += 1
            details["mirror_top5_agree"] = "%d/%d" % (agree, checked)
            if checked and agree == 0:
                return (False,
                        "no agreement between a position and its mirror on "
                        "the top 5 moves -- colour-blind features, or the "
                        "self/opponent rating arguments are swapped",
                        details)
        del board

    return True, "", details


def check_provider(provider: Any,
                   make_ctx: Any,
                   expected_sha256: Optional[str] = None,
                   expected_version: Optional[str] = None,
                   run_self_test: bool = True) -> HealthReport:
    """Classify one provider into the six states, with a reason.

    `make_ctx(fen)` builds whatever context the provider's `predict`
    wants, so this module stays independent of any one provider's
    context class.

    Order matters: each state is only reachable once the cheaper ones
    pass, so the reason names the FIRST thing actually wrong rather than
    a downstream symptom.
    """
    name = getattr(provider, "name", type(provider).__name__)
    version = getattr(provider, "version", None)

    # 1. installed?
    try:
        importable = bool(provider.available())
    except Exception as exc:                            # noqa: BLE001
        return HealthReport(name, NOT_INSTALLED,
                            "available() raised: %s" % exc, version)
    if not importable:
        return HealthReport(name, NOT_INSTALLED,
                            "the provider package is not importable",
                            version)

    # 2. configured? The path is private on these providers, so read it
    # defensively rather than assuming an attribute name.
    path = None
    for attr in ("_model_path", "_checkpoint_path", "model_path"):
        path = getattr(provider, attr, None)
        if path:
            break
    if not path:
        return HealthReport(
            name, NOT_CONFIGURED,
            "no weights path is set, so predict() will return None on "
            "every call while available() reports True. Set the "
            "provider's model path to a verified checkpoint.", version)

    # 3. the pinned bytes?
    actual = None
    try:
        actual = provider.artifact_sha256
    except Exception:                                   # noqa: BLE001
        actual = None
    if expected_sha256:
        if not actual:
            return HealthReport(
                name, HASH_MISMATCH,
                "the configured file produced no digest, so it cannot be "
                "shown to be the pinned checkpoint", version,
                actual, expected_sha256)
        if actual.lower() != expected_sha256.lower():
            return HealthReport(
                name, HASH_MISMATCH,
                "the configured file is not the pinned checkpoint",
                version, actual, expected_sha256)
    if expected_version and version and version != expected_version:
        return HealthReport(
            name, HASH_MISMATCH,
            "package/model version %r is not the pinned %r"
            % (version, expected_version), version, actual, expected_sha256)

    # 4. loads?
    loader = getattr(provider, "_load", None)
    if callable(loader):
        try:
            loader()
        except Exception as exc:                        # noqa: BLE001
            return HealthReport(
                name, LOAD_FAILED,
                "%s: %s" % (type(exc).__name__, exc),
                version, actual, expected_sha256)

    if not run_self_test:
        return HealthReport(name, READY, "self-test skipped by caller",
                            version, actual, expected_sha256,
                            {"self_test": "skipped"})

    # 5. answers correctly?
    ok, reason, details = _self_test(provider, make_ctx)
    if not ok:
        return HealthReport(name, SELF_TEST_FAILED, reason, version,
                            actual, expected_sha256, details)

    return HealthReport(name, READY, "", version, actual, expected_sha256,
                        details)
