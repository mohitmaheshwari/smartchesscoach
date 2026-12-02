"""One registry, one call site, 523 detectors.

THE PROBLEM THIS SOLVES. Wiring a detector into the pipeline has meant
finding a call site, threading its inputs, giving it a quality_id and a
gate entry — a day's work repeated per detector, and the reason detectors
have been written and left dark. queen_fork sat correct and uncalled for
ten weeks because nobody added one line to a dict.

So the wiring happens ONCE. `derive_observations_for_game` calls this bus
inside its per-move loop; the bus runs every registered detector and
returns their verdicts under a single key. After that a new detector is a
registration, not a wiring job, and it is impossible for one to exist and
never be called: `python -m services.detector_bus` lists every registered
id, and the catalogue audit compares that list against the 523.

COST IS THE WHOLE DESIGN. This runs on every user move of every analysed
game, so:

  * A detector declares what it NEEDS. Nothing expensive is computed
    unless a registered detector asked for it.
  * Expensive inputs are computed ONCE per move and shared: one multi-PV
    search serves every detector that wants sound alternatives, one
    tablebase probe serves every endgame detector.
  * A need that is unavailable (no engine in this process, no tablebase
    on this box) disables only the detectors that asked for it. The rest
    run. Nothing raises.

A DETECTOR THAT THROWS IS A BUG, NOT AN OUTAGE. Each call is isolated:
an exception is caught, recorded against that detector id, and the game
keeps deriving. The errors are returned so a caller can see them rather
than discovering a silent gap later.

ABSTENTION IS NOT ABSENCE. A detector returning None means "this did not
apply here". A detector that could not run returns a reason. The two are
kept apart, because an abstention that reads as "no finding" makes every
player look flawless.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import (Any, Callable, Dict, List, Mapping, Optional, Sequence,
                    Set, Tuple)

logger = logging.getLogger(__name__)

__all__ = [
    "DetectorSpec", "MoveContext", "PlayerContext", "register",
    "registered_ids", "registry", "run_move_detectors",
    "run_player_detectors", "NEEDS",
]

# What a detector may ask for beyond the plain board and move. Each is
# produced at most once per move, by MoveContext, and only if asked.
NEEDS = {
    "multipv",      # engine multi-PV: sound alternatives, gaps, mate flags
    "tablebase",    # syzygy probe, for five men or fewer
    "legal_moves",  # the full legal move list (cheap, but shared)
    "after_board",  # the position the played move produced
    "stored_line",  # the engine PV already in the analysis document
    "shapes",       # detect_all_shapes once per move, shared by ~15 rows
    # The move the OPPONENT played immediately before this one. Nothing
    # on the bus has ever had it: production builds the context from
    # chess.Board(fen_before), whose move stack is empty, so a detector
    # that needs history silently answered no. Measured on a labelled
    # intermezzo position -- r2q1rk1/pppB1ppp/8/3pP3/3n4/5N2/PP1Q1PPP/
    # R4RK1 b, white has just taken on d7 and the solution is Nxf3+
    # before recapturing -- detect_in_between_move returns 2 shapes with
    # the previous move and 0 without it. A row declaring this need is
    # skipped with a reason where the caller cannot supply it, which is
    # the whole point of declaring it.
    "prev_move",
    # The position as it stood BEFORE that opponent move. prev_move alone
    # cannot give it: un-pushing a move needs to know what it captured,
    # and production builds the board from a FEN with an empty stack, so
    # there is nothing to pop. Any row that asks "what did the opponent's
    # move CHANGE" needs both sides of it, and comparing a threat graph
    # against itself is the failure that would otherwise be invisible --
    # the row would register, run, and answer about the wrong position.
    # The production caller already reads prev_mv["fen_before"] for its
    # own opponent summary, so this costs one Board construction.
    "prev_board",
    # Answers the player gave to probe items: the AS provider's output,
    # services/detector_probe.py. 49 of the 182 dependency-tagged
    # catalogue rows ask for it, because a PGN records only the move he
    # played -- never the candidates he weighed, the reply he expected,
    # or how sure he was. A row declaring this need is SKIPPED with a
    # reason wherever no probe evidence exists, which is most of the time
    # and must stay visible: an unanswered probe and a passed probe are
    # different facts, and the second one is a claim.
    "probes",
}

# Needs that cost real time, and what they cost, MEASURED rather than
# estimated. A detector asking for one of these does not run in the
# production deriver, because derive_observations_for_game builds a
# context with no engine and no tablebase handle: those detectors are
# skipped with a reason and cost nothing. They run in the engine-tier
# pass, which supplies both and accepts the price.
#
#   multipv     ~320 ms/move   depth 12, MultiPV 5, one thread
#   tablebase   ~1 ms/move     five men or fewer, else skipped outright
#
# This is why adding a style detector does not slow the nightly pipeline.
# It is also why the style detectors produce nothing until something runs
# the engine tier -- which is a real limitation, not a hidden one.
EXPENSIVE_NEEDS = {"multipv", "tablebase"}


@dataclass(frozen=True)
class DetectorSpec:
    """One catalogue row's algorithm, and what it needs to run."""
    detector_id: str                    # CG-xx-yy, the canonical id
    name: str                           # the catalogue's own name
    quality_id: str                     # what the gate authorises
    fn: Callable[["MoveContext"], Optional[Dict[str, Any]]]
    needs: frozenset = frozenset()
    scope: str = "move"                 # move | game | player

    def __post_init__(self):
        bad = set(self.needs) - NEEDS
        if bad:
            raise ValueError("%s asks for unknown needs: %s"
                             % (self.detector_id, sorted(bad)))
        if self.scope not in ("move", "game", "player", "composite"):
            raise ValueError("%s has unknown scope %r"
                             % (self.detector_id, self.scope))


_REGISTRY: Dict[str, DetectorSpec] = {}


def register(spec: DetectorSpec) -> DetectorSpec:
    """Add a detector. A duplicate id is a programming error, not a
    last-one-wins: two algorithms claiming one catalogue row means one of
    them is never heard from, which is the bug this module exists to make
    impossible."""
    if spec.detector_id in _REGISTRY:
        raise ValueError("duplicate detector id %s (already registered by "
                         "%s)" % (spec.detector_id,
                                  _REGISTRY[spec.detector_id].fn.__name__))
    _REGISTRY[spec.detector_id] = spec
    return spec


def registry() -> Dict[str, DetectorSpec]:
    return dict(_REGISTRY)


def registered_ids() -> List[str]:
    return sorted(_REGISTRY)


@dataclass
class MoveContext:
    """Everything a move detector may read, computed lazily and shared.

    The cheap fields are set by the caller. The expensive ones are
    properties that compute on first access and cache, so a move where no
    registered detector wants multi-PV never pays for a search.
    """
    board: Any                              # python-chess Board, pre-move
    move: Any                               # the move actually played
    row: Dict[str, Any] = field(default_factory=dict)   # the stored row
    user_rating: Optional[int] = None
    phase: str = "middlegame"
    engine: Any = None                      # an open engine, or None
    tb: Any = None                          # an open tablebase, or None
    #: The opponent's immediately preceding move, where the caller knows
    #: it. A zwischenzug, a recapture obligation and an in-between move
    #: are each a claim about what came just before, and none of them can
    #: be read off one position.
    prev_move: Any = None
    #: The position BEFORE `prev_move` was played, where the caller knows
    #: it. Supplied rather than derived because a move cannot be undone
    #: without knowing what it captured.
    prev_board: Any = None

    _cache: Dict[str, Any] = field(default_factory=dict, repr=False)
    unavailable: Set[str] = field(default_factory=set, repr=False)

    # ---- cheap, always available -------------------------------------
    @property
    def cp_loss(self) -> float:
        v = self.row.get("cp_loss")
        return float(v) if isinstance(v, (int, float)) else 0.0

    @property
    def eval_before(self) -> Optional[float]:
        v = self.row.get("eval_before")
        return float(v) if isinstance(v, (int, float)) else None

    @property
    def legal_moves(self) -> List[Any]:
        if "legal_moves" not in self._cache:
            self._cache["legal_moves"] = list(self.board.legal_moves)
        return self._cache["legal_moves"]

    @property
    def after_board(self):
        if "after_board" not in self._cache:
            nxt = self.board.copy(stack=False)
            nxt.push(self.move)
            self._cache["after_board"] = nxt
        return self._cache["after_board"]

    @property
    def stored_line(self) -> List[str]:
        pv = self.row.get("pv_after_best") or self.row.get("pv_after_played")
        return list(pv) if isinstance(pv, (list, tuple)) else []

    # ---- expensive, computed once, shared ----------------------------
    @property
    def multipv(self) -> Optional[List[Tuple[float, Any]]]:
        """The top engine moves, best first, as (mover-relative cp, move).

        THE ANNOTATION USED TO SAY List[float] AND THE DOCSTRING SAID
        "scores", and both were wrong: the body has always appended
        (cp, pv[0]). It mattered. An outside reader working only from
        the published interface concluded that candidate moves could not
        be classified on this bus and that an adapter had to be written
        to attach move identities -- work that was already done. A stale
        type is not a cosmetic defect; it is a false statement about a
        capability, and it cost somebody a design decision.

        None when no engine was handed to this context: the detectors
        that asked for it are then skipped with a reason, and every other
        detector still runs.
        """
        if "multipv" in self._cache:
            return self._cache["multipv"]
        if self.engine is None:
            self.unavailable.add("multipv")
            self._cache["multipv"] = None
            return None
        try:
            import chess.engine
            infos = self.engine.analyse(
                self.board, chess.engine.Limit(depth=12), multipv=5,
                game=object())
            if isinstance(infos, dict):
                infos = [infos]
            out = []
            for info in infos:
                sc = info.get("score")
                pv = info.get("pv") or []
                if sc is None or not pv:
                    continue
                cp = sc.relative.score(mate_score=3000) or 0
                out.append((max(-3000, min(3000, float(cp))), pv[0]))
            out.sort(key=lambda t: -t[0])
            self._cache["multipv"] = out
        except Exception:                                      # noqa: BLE001
            self.unavailable.add("multipv")
            self._cache["multipv"] = None
        return self._cache["multipv"]

    @property
    def tablebase(self) -> Optional[Dict[str, Any]]:
        """WDL and DTZ for this position, when it has five men or fewer."""
        if "tablebase" in self._cache:
            return self._cache["tablebase"]
        if self.tb is None or len(self.board.piece_map()) > 5:
            self.unavailable.add("tablebase")
            self._cache["tablebase"] = None
            return None
        try:
            self._cache["tablebase"] = {
                "wdl": self.tb.probe_wdl(self.board),
                "dtz": self.tb.probe_dtz(self.board),
            }
        except Exception:                                      # noqa: BLE001
            self.unavailable.add("tablebase")
            self._cache["tablebase"] = None
        return self._cache["tablebase"]

    @property
    def shapes(self) -> List[Dict[str, Any]]:
        """shape_detectors.detect_all_shapes, run ONCE and shared.

        Fifteen catalogue rows read this one result. Running the detector
        suite per row would multiply a 30ms call by fifteen for no gain.
        """
        if "shapes" not in self._cache:
            try:
                from services.shape_detectors import detect_all_shapes
                self._cache["shapes"] = detect_all_shapes(self.board) or []
            except Exception:                                  # noqa: BLE001
                self.unavailable.add("shapes")
                self._cache["shapes"] = []
        return self._cache["shapes"]

    def have(self, need: str) -> bool:
        """Is this input actually available here?"""
        if need in ("legal_moves", "after_board", "stored_line", "shapes"):
            return True
        if need in ("prev_move", "prev_board"):
            # Not lazily computable from one position by definition: the
            # caller either knows the previous move or does not, and a
            # row that needs it must be SKIPPED rather than told no.
            return getattr(self, need) is not None
        getattr(self, need)                 # force the lazy compute
        return need not in self.unavailable


def run_move_detectors(ctx: MoveContext,
                       only: Optional[Sequence[str]] = None
                       ) -> Dict[str, Any]:
    """Run every registered move detector against one decision.

    Returns {"fired": {...}, "skipped": {...}, "errors": {...}} so a
    caller can tell a detector that said nothing from one that could not
    run and from one that broke. Those three are different facts and
    collapsing them is how a silent gap starts.
    """
    fired: Dict[str, Any] = {}
    skipped: Dict[str, str] = {}
    errors: Dict[str, str] = {}

    wanted = set(only) if only else None
    for did, spec in _REGISTRY.items():
        if spec.scope != "move":
            continue
        if wanted is not None and did not in wanted:
            continue
        missing = [n for n in spec.needs if not ctx.have(n)]
        if missing:
            skipped[did] = "needs unavailable: %s" % ",".join(sorted(missing))
            continue
        try:
            out = spec.fn(ctx)
        except Exception as exc:                               # noqa: BLE001
            errors[did] = "%s: %s" % (type(exc).__name__, exc)
            logger.warning("[detector-bus] %s raised: %s", did, exc)
            continue
        if out:
            out.setdefault("detector_id", did)
            out.setdefault("quality_id", spec.quality_id)
            fired[did] = out
    return {"fired": fired, "skipped": skipped, "errors": errors}


@dataclass
class PlayerContext:
    """Everything a PLAYER-scope detector reads.

    A player detector answers a question about a person across many
    games -- "does he err more after a loss than after a win" -- which no
    single move can answer. It is handed the already-loaded player data
    rather than loading it, so one load serves every such detector.
    """
    user_id: str
    player_data: Any = None            # services.behaviour_conditioned_rate
    games: Any = None
    # Probe evidence, as (items_by_id, attempts). Kept deliberately
    # separate from `player_data`: exercise evidence says what he CAN do
    # and game evidence says what he DID, and a row that reads one while
    # claiming the other is the failure the 2026-12-01 direction forbids.
    probes: Any = None
    note: str = ""

    def have(self, need: str) -> bool:
        """Whether this context can serve a declared need."""
        if need == "probes":
            return self.probes is not None
        return getattr(self, need, None) is not None


def run_player_detectors(ctx: "PlayerContext",
                         only: Optional[Sequence[str]] = None
                         ) -> Dict[str, Any]:
    """Run every registered player-scope detector for one person.

    Same three-way result as the move bus: fired, skipped with a reason,
    errored. A player detector that cannot run because its slice is too
    small is SKIPPED, never silently absent -- a missing verdict and a
    verdict of "no effect" are different facts, and the second one needs
    its minimum detectable effect before anybody believes it.
    """
    fired: Dict[str, Any] = {}
    skipped: Dict[str, str] = {}
    errors: Dict[str, str] = {}
    wanted = set(only) if only else None
    for did, spec in _REGISTRY.items():
        if spec.scope != "player":
            continue
        if wanted is not None and did not in wanted:
            continue
        # Honour declared needs here, exactly as the move runner does.
        # Before this, a player row asking for probe evidence would be
        # handed a context without it and have to notice for itself --
        # and a row that forgets to check answers confidently about
        # evidence it never had. No registered player spec declared a
        # need when this was added (verified 0 of 39), so it changes
        # nothing that already ran.
        missing = [n for n in sorted(spec.needs) if not ctx.have(n)]
        if missing:
            skipped[did] = "context lacks %s" % ", ".join(missing)
            continue
        try:
            out = spec.fn(ctx)
        except Exception as exc:                               # noqa: BLE001
            errors[did] = "%s: %s" % (type(exc).__name__, exc)
            logger.warning("[detector-bus] %s raised: %s", did, exc)
            continue
        if isinstance(out, dict) and out.get("_skipped"):
            skipped[did] = str(out.get("_skipped"))
            continue
        if out:
            out.setdefault("detector_id", did)
            out.setdefault("quality_id", spec.quality_id)
            fired[did] = out
    return {"fired": fired, "skipped": skipped, "errors": errors}


@dataclass
class CompositeContext:
    """What a COMPOSITE detector reads: other detectors' verdicts.

    A composite is the one shape allowed to read detector output, because
    combining verdicts is its entire job. Two separate facts are carried,
    and keeping them apart is the whole point: `verdicts` is what fired,
    and `evaluated` is what actually RAN. A detector that was never run
    is not a detector that found nothing, and a composite that cannot
    tell them apart would read a pipeline gap as a clean bill of health.
    """
    user_id: str
    verdicts: Dict[str, Any] = field(default_factory=dict)
    evaluated: Set[str] = field(default_factory=set)
    note: str = ""

    def fired(self, detector_id: str) -> bool:
        return bool(self.verdicts.get(detector_id))

    def was_evaluated(self, detector_id: str) -> bool:
        return detector_id in self.evaluated

    @classmethod
    def from_runs(cls, user_id: str, *runs: Mapping[str, Any]
                  ) -> "CompositeContext":
        """Build from the output of the move and player runners."""
        verdicts: Dict[str, Any] = {}
        evaluated: Set[str] = set()
        for run in runs:
            for did, v in (run.get("fired") or {}).items():
                # a measured null is an answer, not a fire
                if isinstance(v, dict) and v.get("_null"):
                    evaluated.add(did)
                    continue
                verdicts[did] = v
                evaluated.add(did)
            for did in (run.get("skipped") or {}):
                evaluated.add(did)
            # an ERROR is deliberately NOT evaluated: it is an absence of
            # evidence, and a composite must not treat it as a no.
        return cls(user_id=user_id, verdicts=verdicts, evaluated=evaluated)


def run_composite_detectors(ctx: "CompositeContext",
                            only: Optional[Sequence[str]] = None
                            ) -> Dict[str, Any]:
    """Run every registered composite for one person.

    Same three outcomes, never collapsed. A composite whose inputs did
    not run is SKIPPED with the missing ids named, so an unbuilt input
    can never read as a profile that does not apply.
    """
    fired: Dict[str, Any] = {}
    skipped: Dict[str, str] = {}
    errors: Dict[str, str] = {}
    wanted = set(only) if only else None
    for did, spec in _REGISTRY.items():
        if spec.scope != "composite":
            continue
        if wanted is not None and did not in wanted:
            continue
        try:
            out = spec.fn(ctx)
        except Exception as exc:                               # noqa: BLE001
            errors[did] = "%s: %s" % (type(exc).__name__, exc)
            logger.warning("[detector-bus] %s raised: %s", did, exc)
            continue
        if isinstance(out, dict) and out.get("_skipped"):
            skipped[did] = str(out.get("_skipped"))
            continue
        if out:
            out.setdefault("detector_id", did)
            out.setdefault("quality_id", spec.quality_id)
            fired[did] = out
    return {"fired": fired, "skipped": skipped, "errors": errors}


def _main() -> int:
    """`python -m services.detector_bus` — what is registered right now.

    It reads the registry through a fresh IMPORT of this module rather
    than through the globals it is running in. Run as __main__, this file
    is loaded twice under two names, and the catalogue registers into the
    other copy: the first version of this function printed "registered
    detectors: 0" with thirty detectors registered. A silent zero from
    the very module written to stop silent zeros.
    """
    from services import detector_bus as bus
    import services.detector_catalogue  # noqa: F401  (registers everything)
    ids = bus.registered_ids()
    reg = bus.registry()
    print("registered detectors: %d" % len(ids))
    by_scope: Dict[str, int] = {}
    for did in ids:
        sc = reg[did].scope
        by_scope[sc] = by_scope.get(sc, 0) + 1
    print("by scope: %s" % by_scope)
    for did in ids:
        spec = reg[did]
        print("  %-10s %-40s needs=%s"
              % (did, spec.name[:40],
                 ",".join(sorted(spec.needs)) or "-"))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
