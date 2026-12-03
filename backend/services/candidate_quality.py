"""Q: what the player's other choices were worth, not just the one played.

Sixteen catalogue rows name Q as their binding dependency -- the whole
Judgment and Planning side of the catalogue asks questions of the form
"was a better move available, and how much better", which cannot be
answered from a single cp_loss. See data/detector_requirements.py.

Measured on 2026-12-03: `candidates` is stored on 14 of 24,574 analyses,
0.1 per cent of our-side moves, all written on one day in November. So
the stored corpus cannot serve Q today. MultiPV itself is not new here --
coach_play/teaching/candidate_generator.py and four other places under
coach_play already use it -- so this is a wiring job, not a new idea.

TWO HAZARDS, both found in the stored data rather than reasoned about:

1. PERSPECTIVE. `eval_before` on a stored move is WHITE-relative, while
   the legacy `candidates` entries are MOVER-relative. Checked on 24
   legacy rows: 24 of 24 agree with mover-relative, 7 with white-
   relative. This module is mover-relative everywhere, obtained from
   python-chess `score.pov(board.turn)` rather than by negating anything
   by hand. An eval-sign error has already cost this project one fix.

2. THE LEGACY FIELD DISAGREES WITH ITSELF. On a stored row whose
   `best_move` is "d5", the legacy candidate list ranks "Nf6" at -25
   ahead of "d5" at -29; another row names "e4" best while listing
   "exd4" higher. The legacy entries also carry only `move_san`, so a
   caller cannot key them by move without reparsing. They are therefore
   REFUSED here, with a reason, instead of being silently trusted. New
   data goes to a separate field, `candidate_quality`, so the two never
   mix.

Nothing in this module guesses. Where Q cannot be established it returns
a value whose `abstain_reason` says why, because a detector that needs Q
must be able to stay silent for a stated cause.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import chess

SCHEMA = "candidate_quality.v1"

#: How many alternatives to ask for. Eight is what the teaching
#: generator already uses, and the Judgment rows ask whether a *better*
#: move existed, which needs the ranking near the top to be complete
#: rather than the whole legal list.
DEFAULT_MULTIPV = 8

#: A mate score has no centipawn value. python-chess reports it
#: separately; this is the sentinel used when ordering mixes the two.
_MATE_ORDER = 1_000_000


@dataclass(frozen=True)
class Candidate:
    """One scored legal move, from the point of view of the side to move."""

    uci: str
    san: str
    rank: int                       # 1 is the engine's first choice
    cp: Optional[int] = None        # mover-relative centipawns
    mate_in: Optional[int] = None   # mover-relative; positive = mover mates
    pv: Tuple[str, ...] = ()        # continuation in UCI, best first

    @property
    def is_mate(self) -> bool:
        return self.mate_in is not None

    def order_key(self) -> int:
        """Bigger is better for the mover, mates beyond any centipawn."""
        if self.mate_in is not None:
            if self.mate_in > 0:
                return _MATE_ORDER - self.mate_in
            return -_MATE_ORDER - self.mate_in
        return int(self.cp or 0)


@dataclass(frozen=True)
class CandidateQuality:
    """The Q contract for one position, or a stated refusal to claim it."""

    fen: str
    mover_is_white: bool
    candidates: Tuple[Candidate, ...] = ()
    legal_total: int = 0
    played_uci: Optional[str] = None
    source: str = "absent"          # "engine" | "stored" | "absent"
    abstain_reason: Optional[str] = None
    depth: Optional[int] = None

    # -- availability ------------------------------------------------
    @property
    def available(self) -> bool:
        return self.abstain_reason is None and len(self.candidates) >= 1

    @property
    def complete(self) -> bool:
        """True when the ranking cannot be missing a better move.

        Either every legal move was scored, or the engine returned as
        many as were asked for and the position has more -- in which
        case the TOP of the ranking is still trustworthy even though the
        tail is cut. A row that needs the full list must check
        `fully_enumerated`.
        """
        return self.available and len(self.candidates) >= min(
            self.legal_total, 2)

    @property
    def fully_enumerated(self) -> bool:
        return self.available and len(self.candidates) >= self.legal_total

    # -- lookups -----------------------------------------------------
    def by_uci(self, uci: str) -> Optional[Candidate]:
        for c in self.candidates:
            if c.uci == uci:
                return c
        return None

    @property
    def best(self) -> Optional[Candidate]:
        return self.candidates[0] if self.candidates else None

    @property
    def played(self) -> Optional[Candidate]:
        return self.by_uci(self.played_uci) if self.played_uci else None

    def rank_of(self, uci: str) -> Optional[int]:
        c = self.by_uci(uci)
        return c.rank if c else None

    def loss_of(self, uci: str) -> Optional[int]:
        """Centipawns the mover gave up versus the best candidate.

        None when either side of the comparison is a mate score, because
        subtracting a mate from a centipawn value produces a number that
        means nothing. Callers that care about mate must read `mate_in`.
        """
        best, c = self.best, self.by_uci(uci)
        if best is None or c is None:
            return None
        if best.is_mate or c.is_mate:
            return None
        return int((best.cp or 0) - (c.cp or 0))

    def alternatives_better_than(self, uci: str,
                                 margin_cp: int = 0) -> Tuple[Candidate, ...]:
        """Candidates clearly better for the mover than the given move."""
        c = self.by_uci(uci)
        if c is None:
            return ()
        here = c.order_key()
        return tuple(x for x in self.candidates
                     if x.uci != uci and x.order_key() - here > margin_cp)

    def to_document(self) -> Dict[str, Any]:
        """The stored shape. Keyed by UCI, which the legacy field is not."""
        return {
            "schema": SCHEMA,
            "fen": self.fen,
            "mover_is_white": self.mover_is_white,
            "perspective": "mover",
            "legal_total": self.legal_total,
            "depth": self.depth,
            "source": self.source,
            "fully_enumerated": self.fully_enumerated,
            "candidates": [
                {"uci": c.uci, "san": c.san, "rank": c.rank, "cp": c.cp,
                 "mate_in": c.mate_in, "pv": list(c.pv)}
                for c in self.candidates
            ],
        }


def abstain(fen: str, reason: str,
            mover_is_white: Optional[bool] = None) -> CandidateQuality:
    """A refusal that names its cause, so a detector can report it."""
    if mover_is_white is None:
        try:
            mover_is_white = chess.Board(fen).turn == chess.WHITE
        except Exception:                                      # noqa: BLE001
            mover_is_white = True
    return CandidateQuality(fen=fen, mover_is_white=bool(mover_is_white),
                            abstain_reason=reason)


# ---------------------------------------------------------------------
# From a stored move_evaluation
# ---------------------------------------------------------------------
def from_stored(move_eval: Dict[str, Any]) -> CandidateQuality:
    """Read Q off a stored row, or say why it cannot be read.

    Accepts only the new `candidate_quality` field. The old `candidates`
    field is refused by name: its entries carry no UCI, and on inspection
    its ranking contradicts the row's own `best_move`.
    """
    fen = str(move_eval.get("fen_before") or "")
    if not fen:
        return abstain("", "the stored row carries no position")
    try:
        board = chess.Board(fen)
    except Exception:                                          # noqa: BLE001
        return abstain(fen, "the stored position does not parse")

    doc = move_eval.get("candidate_quality")
    if not isinstance(doc, dict) or not doc.get("candidates"):
        if move_eval.get("candidates"):
            return abstain(
                fen,
                "only the legacy `candidates` field is present; it carries "
                "no move_uci and its order contradicts the row's own "
                "best_move, so it is not used",
                board.turn == chess.WHITE)
        return abstain(fen, "no candidate scores are stored for this move",
                       board.turn == chess.WHITE)
    if doc.get("schema") != SCHEMA:
        return abstain(fen, "stored candidate scores use an unknown schema: "
                            "%r" % (doc.get("schema"),),
                       board.turn == chess.WHITE)

    cands: List[Candidate] = []
    for row in doc.get("candidates") or ():
        uci = str(row.get("uci") or "")
        try:
            mv = chess.Move.from_uci(uci)
        except ValueError:
            continue
        if mv not in board.legal_moves:
            continue        # a move that is not legal here is not evidence
        cands.append(Candidate(
            uci=uci, san=board.san(mv), rank=int(row.get("rank") or 0) or
            len(cands) + 1,
            cp=None if row.get("cp") is None else int(row["cp"]),
            mate_in=None if row.get("mate_in") is None
            else int(row["mate_in"]),
            pv=tuple(str(x) for x in (row.get("pv") or ())),
        ))
    if not cands:
        return abstain(fen, "the stored candidate scores hold no move that "
                            "is legal in this position",
                       board.turn == chess.WHITE)
    cands.sort(key=lambda c: -c.order_key())
    cands = [Candidate(uci=c.uci, san=c.san, rank=i + 1, cp=c.cp,
                       mate_in=c.mate_in, pv=c.pv)
             for i, c in enumerate(cands)]
    return CandidateQuality(
        fen=fen, mover_is_white=board.turn == chess.WHITE,
        candidates=tuple(cands),
        legal_total=int(doc.get("legal_total") or board.legal_moves.count()),
        played_uci=move_eval.get("move_uci") or None,
        source="stored", depth=doc.get("depth"),
    )


# ---------------------------------------------------------------------
# From an engine
# ---------------------------------------------------------------------
def compute(board: chess.Board, engine: Any, *, depth: int = 12,
            multipv: int = DEFAULT_MULTIPV,
            played_uci: Optional[str] = None,
            time_limit: Optional[float] = None) -> CandidateQuality:
    """Score the position's top legal moves, from the mover's side.

    `engine` is an open python-chess engine. Perspective comes from
    `score.pov(board.turn)`; nothing is negated by hand.
    """
    import chess.engine

    fen = board.fen()
    legal_total = board.legal_moves.count()
    if legal_total == 0:
        return abstain(fen, "the position is already over",
                       board.turn == chess.WHITE)

    limit = (chess.engine.Limit(time=time_limit) if time_limit
             else chess.engine.Limit(depth=depth))
    try:
        infos = engine.analyse(board, limit,
                              multipv=max(1, min(multipv, legal_total)))
    except Exception as exc:                                   # noqa: BLE001
        return abstain(fen, "the engine did not answer: %s" % (exc,),
                       board.turn == chess.WHITE)
    if isinstance(infos, dict):
        infos = [infos]

    cands: List[Candidate] = []
    reached: Optional[int] = None
    for info in infos:
        pv = info.get("pv") or []
        if not pv:
            continue
        mv = pv[0]
        if mv not in board.legal_moves:
            continue
        score = info.get("score")
        cp = mate = None
        if score is not None:
            pov = score.pov(board.turn)        # mover-relative, not negated
            mate = pov.mate()
            if mate is None:
                cp = pov.score()
        if info.get("depth") is not None:
            reached = max(reached or 0, int(info["depth"]))
        cands.append(Candidate(
            uci=mv.uci(), san=board.san(mv), rank=len(cands) + 1,
            cp=None if cp is None else int(cp),
            mate_in=None if mate is None else int(mate),
            pv=tuple(m.uci() for m in pv),
        ))
    if not cands:
        return abstain(fen, "the engine returned no principal variation",
                       board.turn == chess.WHITE)

    cands.sort(key=lambda c: -c.order_key())
    cands = [Candidate(uci=c.uci, san=c.san, rank=i + 1, cp=c.cp,
                       mate_in=c.mate_in, pv=c.pv)
             for i, c in enumerate(cands)]
    return CandidateQuality(
        fen=fen, mover_is_white=board.turn == chess.WHITE,
        candidates=tuple(cands), legal_total=legal_total,
        played_uci=played_uci, source="engine", depth=reached or depth,
    )


def quality_for(move_eval: Dict[str, Any], *, engine: Any = None,
                depth: int = 12,
                multipv: int = DEFAULT_MULTIPV) -> CandidateQuality:
    """Q for a stored move: stored if present, else the engine, else abstain.

    A detector calls this and checks `available` before saying anything.
    """
    stored = from_stored(move_eval)
    if stored.available:
        return stored
    if engine is None:
        return stored               # keeps the reason from from_stored
    fen = str(move_eval.get("fen_before") or "")
    try:
        board = chess.Board(fen)
    except Exception:                                          # noqa: BLE001
        return abstain(fen, "the stored position does not parse")
    return compute(board, engine, depth=depth, multipv=multipv,
                   played_uci=move_eval.get("move_uci") or None)


def candidate_engine_paths() -> List[str]:
    """Where to look for the analysis binary, best first.

    Deliberately the analysis path and not the Play-with-Coach one: the
    coach opponent is limited by time on purpose, and a faster binary
    would quietly make it stronger.

    The explicit /usr/games entry is not belt-and-braces. On the local
    container /usr/games is NOT on PATH, so `shutil.which("stockfish")`
    returns None while /usr/games/stockfish exists and runs; and that
    container's config.py predates `_analysis_stockfish_path`, so the
    import can fail outright. Both were observed on 2026-12-03.
    """
    out: List[str] = []

    def add(p: Optional[str]) -> None:
        if p and p not in out:
            out.append(p)

    add(os.getenv("ANALYSIS_STOCKFISH_PATH"))
    try:
        from config import _analysis_stockfish_path
        add(_analysis_stockfish_path())
    except Exception:                                          # noqa: BLE001
        pass
    add("/usr/local/bin/stockfish-avx2")
    add("/usr/games/stockfish")
    add("stockfish")
    add("stockfish.exe")
    return out


def open_analysis_engine():
    """An open analysis engine. Caller quits it."""
    import chess.engine
    import shutil

    tried = []
    for path in candidate_engine_paths():
        if not (os.path.exists(path) or shutil.which(path)):
            tried.append(path)
            continue
        try:
            return chess.engine.SimpleEngine.popen_uci(path)
        except Exception as exc:                               # noqa: BLE001
            tried.append("%s (%s)" % (path, exc))
    raise RuntimeError("no analysis engine could be opened; tried: %s"
                       % ", ".join(tried))
