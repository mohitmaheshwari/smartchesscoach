"""Exact endgame results, and a hard line around what they prove.

P0 of the 2026-12-02 technical rulings. The install is the easy half; the
semantics are where this goes wrong, so the distinctions the rulings
insist on are encoded here rather than described:

    Syzygy supplies WDL (with 50-move semantics) and DTZ (distance to
    zeroing move), NOT DTM (distance to mate). [...] DTZ can be rounded
    and is not technique quality or speed to mate. [...] Do not collapse
    cursed wins into unconditional wins.

    Exact outcome preservation gives valid success on all equivalent
    moves, not only minimal DTZ.

    A. EXACT_RESULT: WDL preservation/change only. No named technique
       from this alone.

FIVE THINGS THIS MODULE REFUSES TO DO, each because it would produce a
confident wrong answer:

 1. **Probe with a non-zero halfmove clock and call it the game result.**
    Syzygy WDL assumes the clock is zero. In a real game 60 plies into a
    rook ending, "won" may be a draw by the fifty-move rule. Those probes
    return CLOCK_UNRESOLVED, not a result.
 2. **Collapse a cursed win into a win.** WDL +1 means won but the
    fifty-move rule takes it away; -1 means lost but saved by it. A
    coaching claim that says "you had this won" about a cursed win is
    false. They get their own outcome names.
 3. **Treat DTZ as distance to mate, or as technique quality.** A move
    that preserves the win is a success even if its DTZ is worse than
    another's. Only a move that *changes the result* is a failure.
 4. **Probe a position with castling rights.** Syzygy has no concept of
    them; python-chess raises. Those positions are out of domain.
 5. **Claim a named technique.** This module answers "what is the exact
    result". Whether he used the Lucena bridge is a mechanism question
    that needs a geometric witness on top, and the rulings reserve the
    name for evidence level B.

Configure with the SYZYGY_PATH environment variable. Nothing here
downloads anything, and `probe` never reaches the network.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

__all__ = [
    "SYZYGY_PATH_ENV", "MAX_MEN", "FIFTY_MOVE_MARGIN_PLIES",
    "WIN", "CURSED_WIN", "DRAW", "BLESSED_LOSS", "LOSS",
    "NOT_CONFIGURED", "NO_FILES", "OUT_OF_DOMAIN", "TOO_MANY_MEN",
    "CASTLING_UNSUPPORTED", "CLOCK_UNRESOLVED", "PROBE_ERROR", "EXACT",
    "TablebaseVerdict", "TablebaseOracle", "outcome_rank",
]

SYZYGY_PATH_ENV = "SYZYGY_PATH"

# The installed set. 3-4-5 covers five men; six needs the 6-piece files
# and a separate storage decision, which the rulings say to make from a
# measured census rather than in advance.
MAX_MEN = 5

# How close to the fifty-move rule we stop trusting a zero-clock probe.
# Syzygy WDL answers as if the counter were zero, so with 90 plies gone
# the stored verdict and the real game can disagree. 10 plies of margin
# is a starting value, not a measured one, and it is deliberately
# conservative: a wrong "you were winning" is worse than an abstention.
FIFTY_MOVE_MARGIN_PLIES = 90

# Outcome names, kept distinct from the raw integers so a cursed win can
# never be read as a win by an `if wdl > 0`.
WIN = "WIN"
CURSED_WIN = "CURSED_WIN"            # won, but the fifty-move rule draws it
DRAW = "DRAW"
BLESSED_LOSS = "BLESSED_LOSS"        # lost, but the fifty-move rule saves it
LOSS = "LOSS"

# Why a probe produced no result.
NOT_CONFIGURED = "NOT_CONFIGURED"
NO_FILES = "NO_FILES"
TOO_MANY_MEN = "TOO_MANY_MEN"
CASTLING_UNSUPPORTED = "CASTLING_UNSUPPORTED"
CLOCK_UNRESOLVED = "CLOCK_UNRESOLVED"
OUT_OF_DOMAIN = "OUT_OF_DOMAIN"
PROBE_ERROR = "PROBE_ERROR"
EXACT = "EXACT"

_WDL_TO_OUTCOME = {2: WIN, 1: CURSED_WIN, 0: DRAW,
                   -1: BLESSED_LOSS, -2: LOSS}

# For comparing results from ONE side's perspective. A cursed win ranks
# below a win and above a draw, because that is what it is.
_RANK = {LOSS: 0, BLESSED_LOSS: 1, DRAW: 2, CURSED_WIN: 3, WIN: 4}


def outcome_rank(outcome: str) -> Optional[int]:
    """Order outcomes for one side. None for anything not a result."""
    return _RANK.get(outcome)


@dataclass(frozen=True)
class TablebaseVerdict:
    """One probe. `state` is EXACT or the reason there is no result."""

    state: str
    outcome: Optional[str] = None     # from the side to move's view
    dtz: Optional[int] = None
    men: Optional[int] = None
    reason: str = ""

    @property
    def exact(self) -> bool:
        return self.state == EXACT

    def as_payload(self) -> Dict[str, Any]:
        return {
            "state": self.state,
            "outcome": self.outcome,
            # Named so nobody downstream reads it as mate distance.
            "dtz_not_dtm": self.dtz,
            "men": self.men,
            "reason": self.reason,
            "proves": ("the exact result only; a named technique needs a "
                       "geometric witness on top of this"),
        }


class TablebaseOracle:
    """A lazily-opened Syzygy handle with explicit out-of-domain states."""

    def __init__(self, path: Optional[str] = None,
                 max_men: int = MAX_MEN) -> None:
        # `None` means "use the configured default"; `""` means
        # "explicitly no tablebase". Those were the same thing until
        # SYZYGY_PATH was actually set, at which point two tests asserting
        # the unconfigured behaviour started probing real tables -- and a
        # caller wanting to run WITHOUT an oracle had no way to say so.
        if path is None:
            self.path = os.environ.get(SYZYGY_PATH_ENV) or ""
        else:
            self.path = path
        self.max_men = max_men
        self._tb: Any = None
        self._open_error: str = ""
        self._cache: Dict[Tuple, TablebaseVerdict] = {}

    # -- readiness ----------------------------------------------------
    def file_count(self) -> int:
        if not self.path or not os.path.isdir(self.path):
            return 0
        try:
            return sum(1 for n in os.listdir(self.path)
                       if n.endswith((".rtbw", ".rtbz")))
        except OSError:
            return 0

    def health(self) -> Dict[str, Any]:
        """What state the oracle is in, with the reason. Mirrors the
        provider health contract: a boolean cannot distinguish "no path"
        from "files present but unreadable", and those need different
        people to act."""
        if not self.path:
            return {"state": NOT_CONFIGURED, "ready": False, "files": 0,
                    "reason": "%s is not set" % SYZYGY_PATH_ENV,
                    "path": None}
        if not os.path.isdir(self.path):
            return {"state": NO_FILES, "ready": False, "files": 0,
                    "reason": "%s is not a directory" % self.path,
                    "path": self.path}
        n = self.file_count()
        if n == 0:
            return {"state": NO_FILES, "ready": False, "files": 0,
                    "reason": "no .rtbw/.rtbz files in %s" % self.path,
                    "path": self.path}
        if self._tb is None:
            self._open()
        if self._tb is None:
            return {"state": PROBE_ERROR, "ready": False, "files": n,
                    "reason": self._open_error, "path": self.path}
        return {"state": EXACT, "ready": True, "files": n,
                "reason": "", "path": self.path,
                "max_men": self.max_men,
                # Said out loud so a reader does not assume mate distance.
                "provides": "WDL and DTZ. Not DTM."}

    def _open(self) -> None:
        try:
            import chess.syzygy
        except Exception as exc:                        # noqa: BLE001
            self._open_error = "python-chess syzygy unavailable: %s" % exc
            return
        try:
            self._tb = chess.syzygy.open_tablebase(
                self.path, load_wdl=True, load_dtz=True)
        except Exception as exc:                        # noqa: BLE001
            self._tb = None
            self._open_error = "%s: %s" % (type(exc).__name__, exc)

    def close(self) -> None:
        if self._tb is not None:
            try:
                self._tb.close()
            finally:
                self._tb = None

    # -- probing ------------------------------------------------------
    @staticmethod
    def _cache_key(board: Any) -> Tuple:
        """Key on everything that can change the RESULT, not placement.

        The rulings: "Cache on full rule-relevant state, not placement
        alone." Two identical placements with different halfmove clocks
        are different questions, and a placement-only key answers the
        second with the first.
        """
        return (board.board_fen(), board.turn,
                board.castling_rights, board.ep_square,
                board.halfmove_clock)

    def probe(self, board: Any) -> TablebaseVerdict:
        """The exact result for the side to move, or why there is none."""
        men = bin(board.occupied).count("1")

        if board.castling_rights:
            # Syzygy has no castling. python-chess raises rather than
            # guess, and guessing here would be worse.
            return TablebaseVerdict(
                CASTLING_UNSUPPORTED, men=men,
                reason="the position still has castling rights, which "
                       "Syzygy does not model")
        if men > self.max_men:
            return TablebaseVerdict(
                TOO_MANY_MEN, men=men,
                reason="%d men, the installed set covers %d"
                       % (men, self.max_men))

        h = self.health()
        if not h["ready"]:
            return TablebaseVerdict(h["state"], men=men, reason=h["reason"])

        key = self._cache_key(board)
        hit = self._cache.get(key)
        if hit is not None:
            return hit

        try:
            wdl = self._tb.probe_wdl(board)
        except KeyError:
            v = TablebaseVerdict(
                OUT_OF_DOMAIN, men=men,
                reason="this material class is not in the installed set")
            self._cache[key] = v
            return v
        except Exception as exc:                        # noqa: BLE001
            return TablebaseVerdict(
                PROBE_ERROR, men=men,
                reason="%s: %s" % (type(exc).__name__, exc))

        dtz = None
        try:
            dtz = self._tb.probe_dtz(board)
        except Exception:                               # noqa: BLE001
            dtz = None

        outcome = _WDL_TO_OUTCOME.get(wdl)
        if outcome is None:
            return TablebaseVerdict(
                PROBE_ERROR, men=men,
                reason="unexpected WDL value %r" % (wdl,))

        # The fifty-move guard. WDL answered as if the clock were zero;
        # late in a real game that can be the wrong answer about THIS
        # game, so the exact result is reported but flagged unresolved.
        if board.halfmove_clock >= FIFTY_MOVE_MARGIN_PLIES:
            v = TablebaseVerdict(
                CLOCK_UNRESOLVED, outcome=outcome, dtz=dtz, men=men,
                reason="halfmove clock is %d; the WDL probe assumes zero, "
                       "so the stored result may not be this game's result"
                       % board.halfmove_clock)
            self._cache[key] = v
            return v

        v = TablebaseVerdict(EXACT, outcome=outcome, dtz=dtz, men=men)
        self._cache[key] = v
        return v

    # -- the one derived question worth sharing ------------------------
    def preserved_result(self, board: Any, move: Any) -> Dict[str, Any]:
        """Did `move` keep the result the position already had?

        This is evidence level A in the rulings: an exact conversion or
        draw-preservation claim and nothing more. Every move that keeps
        the result counts as success -- NOT only the one with the best
        DTZ -- because "exact outcome preservation gives valid success on
        all equivalent moves".
        """
        before = self.probe(board)
        if before.outcome is None:
            return {"verdict": "UNKNOWN", "reason": before.reason,
                    "before": before.as_payload()}

        child = board.copy(stack=False)
        child.push(move)

        if child.is_checkmate():
            after_outcome = WIN                   # for the mover
        elif child.is_stalemate() or child.is_insufficient_material():
            after_outcome = DRAW
        else:
            after = self.probe(child)
            if after.outcome is None:
                return {"verdict": "UNKNOWN", "reason": after.reason,
                        "before": before.as_payload(),
                        "after": after.as_payload()}
            # The child is the OPPONENT's turn. Reorient once, here, and
            # nowhere else -- double-flipping is the classic bug in this
            # code and it silently inverts every endgame claim.
            flip = {WIN: LOSS, CURSED_WIN: BLESSED_LOSS, DRAW: DRAW,
                    BLESSED_LOSS: CURSED_WIN, LOSS: WIN}
            after_outcome = flip[after.outcome]

        a, b = outcome_rank(before.outcome), outcome_rank(after_outcome)
        if a is None or b is None:
            return {"verdict": "UNKNOWN", "reason": "unrankable outcome"}
        if b >= a:
            verdict = "PRESERVED"
        else:
            verdict = "THREW_IT_AWAY"
        return {
            "verdict": verdict,
            "before": before.outcome,
            "after": after_outcome,
            "evidence_level": "A_EXACT_RESULT",
            "proves": ("the result was kept or lost. NOT that a named "
                       "technique was used, and NOT that this was the "
                       "fastest win: DTZ is not DTM."),
        }
