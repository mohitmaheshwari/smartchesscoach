"""coaching_moment_facts.py — the board facts a coach needs to discuss ONE move.

2026-12-08, docs/coaching_conversations_scope.md §3 (the approved hybrid).

What this is for
----------------
A coach who wants to discuss a decision needs to know what ELSE was playable.
Stored analysis almost never says: measured 2026-12-08 over 400 games and 12,294
user moves, 99.2% carry no `candidates` at all, because MultiPV is computed on
faulted moves only (stockfish_service.py:134 -- 3.05x per position). So the two
most interesting kinds of moment, "a reasonable move with other reasonable
choices" and "a good move worth appreciating", have nothing to compare against.

What this is NOT
----------------
Not a MultiPV backfill and not a corpus re-derive. This runs on the 2-4 moments
per game a coach actually selects, lazily, at review preparation. At three
positions a game that is three engine calls on a review that already ran
Stockfish over every move.

No new engine capability is added. `StockfishEngine.get_candidate_lines`
(stockfish_service.py:426) already returns top-N moves with mover-relative evals
and full lines from a single call; it was simply never called off the faulted
path. This module is the call site, plus the two facts that call does not give:

1. **The played move's eval in the same frame.** If the played move is outside
   the top N it is absent from the MultiPV result, so comparing it to the
   alternatives would silently mix two searches. It is evaluated here, from the
   same engine process at the same depth, and labelled.
2. **The legal replies to each move under discussion.** On 2026-12-08 I wrote
   "after Rh8+, Kxh8 is forced -- it's his only legal move" into a coaching
   question; the king also had Kf7 and Kg7. The reply set is cheap, exact, and
   needs no engine, so the fact the coach got wrong is now a fact the coach is
   handed. narrator_claim_verifier._check_forced_reply polices the other end.

Stored evals are NOT overwritten or re-framed. `cp_loss`, `evaluation` and the
severity a card already shows keep coming from the stored analysis; what this
adds is the comparison set, carrying its own engine provenance so the two are
never confused.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import chess

from services.stored_line_verifier import replay_stored_line

MAX_ALTERNATIVES = 3
# Deep enough that two candidates are not a coin flip. stockfish_service's own
# note on get_top_replies (2026-09-24) measured two moves 14cp apart at depth 12
# and 56cp apart at depth 18, where the shallower answer named the wrong lesson.
CANDIDATE_DEPTH = 18
CANDIDATE_PV_PLIES = 8
# How many engine moves to ask for. More than MAX_ALTERNATIVES because the played
# move usually sits inside the top few and should not consume an alternative slot.
CANDIDATE_SEARCH_WIDTH = 5
FACTS_VERSION = "coaching_moment_facts.v1"

# One position's candidate analysis costs a MultiPV search at depth 18 -- most
# of the 24-30s a speaking turn took. The student's answer needs no NEW chess
# evidence: the board has not moved, so the facts behind the reply are the ones
# computed when the question was asked seconds earlier. Keyed on the position
# itself, so it is correct whoever asks and whatever game they are in, and
# bounded so a long session cannot grow it without limit.
_FACTS_CACHE_SIZE = 256
_facts_cache: "OrderedDict[Tuple[str, str, int, int], MomentFacts]" = OrderedDict()
_facts_cache_lock = Lock()
_facts_cache_stats = {"hits": 0, "misses": 0}


def facts_cache_stats() -> Dict[str, int]:
    """Hits and misses, for measuring that the reply really skipped the engine."""
    with _facts_cache_lock:
        return dict(_facts_cache_stats)


def cached_moment_facts(
    *,
    fen_before: str,
    played_san: str,
    max_alternatives: int = MAX_ALTERNATIVES,
    depth: int = CANDIDATE_DEPTH,
) -> Optional["MomentFacts"]:
    """The facts for this position if they are already known, else None.

    Lets a caller skip even starting Stockfish, which is the point on a reply.
    Counted as a hit so the saving can be measured rather than assumed.
    """
    key = (fen_before, played_san, int(max_alternatives), int(depth))
    with _facts_cache_lock:
        hit = _facts_cache.get(key)
        if hit is None:
            return None
        _facts_cache.move_to_end(key)
        _facts_cache_stats["hits"] += 1
        return hit


def clear_facts_cache() -> None:
    with _facts_cache_lock:
        _facts_cache.clear()
        _facts_cache_stats.update(hits=0, misses=0)


@dataclass(frozen=True)
class MoveOption:
    """One move the student could have played, with its line."""

    san: str
    eval_cp: Optional[int]            # mover-relative: + is good for the mover
    line_san: Tuple[str, ...]
    legal_replies: Tuple[str, ...]    # every legal answer, exact, no engine
    is_played: bool = False
    is_engine_best: bool = False

    @property
    def reply_is_forced(self) -> bool:
        """True only when the rules leave the opponent exactly one move."""
        return len(self.legal_replies) == 1

    def as_dict(self) -> Dict[str, Any]:
        return {
            "san": self.san,
            "eval_cp": self.eval_cp,
            "line_san": list(self.line_san),
            "legal_replies": list(self.legal_replies),
            "reply_count": len(self.legal_replies),
            "reply_is_forced": self.reply_is_forced,
            "is_played": self.is_played,
            "is_engine_best": self.is_engine_best,
        }


@dataclass(frozen=True)
class MomentFacts:
    """Everything verified about one decision, ready for the coach to interpret.

    `options` always contains the played move. Every eval in it comes from the
    same engine at the same depth, so the options are comparable to each other.
    `stored` carries the analysis the card already shows, untouched, so a caller
    can see both without the two frames being mixed.
    """

    fen_before: str
    played_san: str
    mover_is_white: bool
    move_number: int
    options: Tuple[MoveOption, ...]
    engine: Dict[str, Any]
    stored: Dict[str, Any]
    version: str = FACTS_VERSION

    @property
    def played(self) -> MoveOption:
        for option in self.options:
            if option.is_played:
                return option
        raise ValueError("MomentFacts always carries the played move")

    @property
    def alternatives(self) -> Tuple[MoveOption, ...]:
        return tuple(o for o in self.options if not o.is_played)

    def spread_cp(self) -> Optional[int]:
        """Eval gap between the best and worst option, or None if unscored.

        A small spread is the signal for "several reasonable choices"; a large
        one for "one move mattered here". It is computed, not asserted.
        """
        scored = [o.eval_cp for o in self.options if o.eval_cp is not None]
        if len(scored) < 2:
            return None
        return max(scored) - min(scored)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "version": self.version,
            "fen_before": self.fen_before,
            "played_san": self.played_san,
            "mover": "white" if self.mover_is_white else "black",
            "move_number": self.move_number,
            "options": [o.as_dict() for o in self.options],
            "eval_spread_cp": self.spread_cp(),
            "engine": dict(self.engine),
            "stored": dict(self.stored),
        }


_MATERIAL = {chess.PAWN: 100, chess.KNIGHT: 300, chess.BISHOP: 300,
             chess.ROOK: 500, chess.QUEEN: 900}


def material_balance_cp(board: chess.Board, for_white: bool) -> int:
    """Material, in centipawns, from one side's point of view. Kings excluded."""
    total = 0
    for square, piece in board.piece_map().items():
        value = _MATERIAL.get(piece.piece_type, 0)
        total += value if piece.color == chess.WHITE else -value
    return total if for_white else -total


def _captures_of_the_moved_piece(
    board: chess.Board, san: str
) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
    """Split the opponent's captures of the just-moved piece into two kinds.

    These are two different facts and they were briefly one function, which is
    the mistake the naming rule exists to prevent. On the move-17 position the
    engine's choice is `Bd3`; d3 is attacked by the queen on e4 and defended by
    the c2 PAWN, so `Qxd3` is answered by `cxd3`. Verified on the board
    2026-12-08 -- the scope document and my own first test both said Bd3 "looks
    like it just loses the bishop to Qxd3", and that is not what the board says.

    Returned, in order:
      cheap   -- taken by a piece worth no more than the one that moved. This is
                 a real giveaway: the move hands material over.
      losing  -- taken, but the cheapest recapture leaves the TAKER down
                 material. This is an offer, and declining it is the point.
    """
    probe = board.copy(stack=False)
    move = probe.parse_san(san)
    destination = move.to_square
    moved_value = _MATERIAL.get(probe.piece_type_at(move.from_square) or 0, 0)
    probe.push(move)

    cheap: List[str] = []
    losing: List[str] = []
    for reply in probe.legal_moves:
        if reply.to_square != destination or not probe.is_capture(reply):
            continue
        taker_value = _MATERIAL.get(probe.piece_type_at(reply.from_square) or 0, 0)
        reply_san = probe.san(reply)
        if taker_value <= moved_value:
            cheap.append(reply_san)
            continue
        after = probe.copy(stack=False)
        after.push(reply)
        recaptures = [m for m in after.legal_moves
                      if m.to_square == destination and after.is_capture(m)]
        if recaptures:
            losing.append(reply_san)
    return tuple(sorted(set(cheap))), tuple(sorted(set(losing)))


def material_by_the_end_of(fen_before: str, line_san: Sequence[str]) -> Optional[int]:
    """Net material, mover-relative, by the end of an engine line. No engine call.

    Why this is handed to the coach
    -------------------------------
    On 2026-12-09 I shipped the sentence "Nxe4 wins material straight away" to
    the student. On
    `r1bqkb1r/pppp1ppp/2n5/4p1N1/2B1n3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5`
    Nxe4 really does capture a knight that nothing defends -- I checked the
    recapturers, found none, and presented that as proof. Stockfish 17.1 at
    depth 18 scores Nxe4 at -138 against the -60 of the move he actually
    played, because the engine's own line continues d5, forking the bishop on
    c4 and the knight on e4. The immediate capture was true and the material
    claim was false.

    So "the move is legal" and "nothing recaptures on that square" do not
    support a claim about winning material, and neither does the eval on its
    own. What does is where the line ENDS, which the coach was never told.
    This reuses `replay_stored_line` -- the same primitive the production
    material-loss check runs on (narrator_claim_verifier line 615) -- rather
    than counting pieces again here.

    Returns None when the line is empty or does not replay cleanly; a caller
    must treat None as "unknown", never as zero.
    """
    moves = [str(san).strip() for san in (line_san or []) if str(san).strip()]
    if not moves:
        return None
    try:
        board = chess.Board(fen_before)
    except ValueError:
        return None
    replay = replay_stored_line(board, moves[0], moves[1:])
    if not replay.complete:
        return None
    return int(replay.net_material_gain_cp)


@dataclass(frozen=True)
class StoryFacts:
    """The handful of derived facts that decide what kind of moment this is.

    Every field is computed from the board or from evals already in MomentFacts.
    Nothing here is a detector, a score, or a judgement about the student.
    """

    mover_material_cp: int
    best_eval_cp: Optional[int]
    played_eval_cp: Optional[int]
    threw_away_a_win: bool
    was_already_losing: bool
    played_is_near_best: bool
    nothing_was_at_stake: bool
    sacrificed_material_already: bool
    # What KIND of move it was. This is how a good move connects to something the
    # student has already told the coach he misses -- which is the only basis for
    # appreciation that means anything (scope §6: not is_brilliant, not Maia
    # rarity). "You found a capture" matters because he has twice said he misses
    # them; "solid developing move" matters to nobody.
    played_is_capture: bool = False
    played_is_check: bool = False
    best_move_san: str = ""
    # Captures by a piece worth no more than the one that moved: a real giveaway.
    best_move_given_away_to: Tuple[str, ...] = ()
    # Captures that cost the TAKER material once it is recaptured: an offer.
    best_move_offered_to: Tuple[str, ...] = ()

    def as_dict(self) -> Dict[str, Any]:
        return {
            "mover_material_cp": self.mover_material_cp,
            "best_eval_cp": self.best_eval_cp,
            "played_eval_cp": self.played_eval_cp,
            "threw_away_a_win": self.threw_away_a_win,
            "was_already_losing": self.was_already_losing,
            "played_is_near_best": self.played_is_near_best,
            "nothing_was_at_stake": self.nothing_was_at_stake,
            "sacrificed_material_already": self.sacrificed_material_already,
            "played_is_capture": self.played_is_capture,
            "played_is_check": self.played_is_check,
            "best_move_san": self.best_move_san,
            "best_move_given_away_to": list(self.best_move_given_away_to),
            "best_move_offered_to": list(self.best_move_offered_to),
        }


def derive_story(facts: "MomentFacts") -> StoryFacts:
    board = chess.Board(facts.fen_before)
    material = material_balance_cp(board, facts.mover_is_white)
    best = next((o for o in facts.options if o.is_engine_best), None)
    best_cp = best.eval_cp if best else None
    played_cp = facts.played.eval_cp
    spread = facts.spread_cp()

    near_best = (best_cp is not None and played_cp is not None
                 and (best_cp - played_cp) <= 30)

    best_cheap, best_offered = (
        _captures_of_the_moved_piece(board, best.san) if best else ((), ()))

    played_move = board.parse_san(facts.played_san)
    played_is_capture = board.is_capture(played_move)
    after_played = board.copy(stack=False)
    after_played.push(played_move)

    return StoryFacts(
        mover_material_cp=material,
        best_eval_cp=best_cp,
        played_eval_cp=played_cp,
        threw_away_a_win=bool(best_cp is not None and played_cp is not None
                              and best_cp >= 200 and played_cp < 100),
        was_already_losing=bool(best_cp is not None and best_cp <= -200),
        played_is_near_best=near_best,
        nothing_was_at_stake=bool(spread is not None and spread <= 50 and near_best),
        sacrificed_material_already=material <= -100,
        played_is_capture=played_is_capture,
        played_is_check=after_played.is_check(),
        best_move_san=best.san if best else "",
        best_move_given_away_to=best_cheap,
        best_move_offered_to=best_offered,
    )


def legal_replies_after(board: chess.Board, san: str) -> Tuple[str, ...]:
    """Every legal answer to `san`, in SAN. Exact, and no engine is involved.

    This is the fact a "forced reply" claim stands or falls on.
    """
    probe = board.copy(stack=False)
    probe.push(probe.parse_san(san))
    return tuple(sorted(probe.san(m) for m in probe.legal_moves))


def _mover_relative_eval(engine_obj: Any, board: chess.Board, depth: int) -> Optional[int]:
    """Eval of `board` from the point of view of the side to move in it.

    Accepts either a `stockfish_service.StockfishEngine` wrapper or the raw
    python-chess engine it holds. Passing the wrapper and calling `.analyse` on
    it returns None silently, which is how the played move's eval first came back
    empty on exactly the move the whole card is about.
    """
    try:
        import chess.engine

        raw = getattr(engine_obj, "engine", None) or engine_obj
        info = raw.analyse(board, chess.engine.Limit(depth=depth))
        if isinstance(info, list):
            info = info[0]
        score = info.get("score")
        if score is None:
            return None
        return score.pov(board.turn).score(mate_score=100000)
    except Exception:
        return None


def build_moment_facts(
    *,
    fen_before: str,
    played_san: str,
    move_number: int,
    engine: Any,
    stored: Optional[Dict[str, Any]] = None,
    max_alternatives: int = MAX_ALTERNATIVES,
    depth: int = CANDIDATE_DEPTH,
) -> MomentFacts:
    """Prepare one moment for discussion. One MultiPV call, plus at most one more.

    `engine` is a started `stockfish_service.StockfishEngine`. The second call
    happens only when the played move falls outside the engine's top moves,
    which is exactly when the played move is the interesting one.

    The result is cached on the position, so asking the student something and
    then reading his answer costs one search, not two.
    """
    cache_key = (fen_before, played_san, int(max_alternatives), int(depth))
    with _facts_cache_lock:
        hit = _facts_cache.get(cache_key)
        if hit is not None:
            _facts_cache.move_to_end(cache_key)
            _facts_cache_stats["hits"] += 1
            return hit
        _facts_cache_stats["misses"] += 1

    board = chess.Board(fen_before)
    played_move = board.parse_san(played_san)
    played_san_canonical = board.san(played_move)

    raw = engine.get_candidate_lines(
        board,
        num=max(CANDIDATE_SEARCH_WIDTH, max_alternatives + 1),
        depth=depth,
        pv_length=CANDIDATE_PV_PLIES,
    ) or []

    best_san = raw[0]["move_san"] if raw else None
    options: List[MoveOption] = []
    seen: set = set()
    for row in raw:
        san = str(row.get("move_san") or "")
        if not san or san in seen:
            continue
        seen.add(san)
        options.append(MoveOption(
            san=san,
            eval_cp=row.get("eval_cp"),
            line_san=tuple(str(s) for s in (row.get("line_san") or [])),
            legal_replies=legal_replies_after(board, san),
            is_played=(san == played_san_canonical),
            is_engine_best=(san == best_san),
        ))

    if played_san_canonical not in seen:
        # Outside the engine's top moves. Evaluate it in the SAME process at the
        # SAME depth, so it is comparable to the alternatives above; the sign is
        # flipped because after the push it is the opponent who is to move.
        after = board.copy(stack=False)
        after.push(played_move)
        opponent_view = _mover_relative_eval(engine, after, depth)
        played_eval = None if opponent_view is None else -opponent_view
        line = [played_san_canonical]
        options.insert(0, MoveOption(
            san=played_san_canonical,
            eval_cp=played_eval,
            line_san=tuple(line),
            legal_replies=legal_replies_after(board, played_san_canonical),
            is_played=True,
            is_engine_best=False,
        ))

    # Keep the played move, the engine's best, and the next best alternatives.
    keep: List[MoveOption] = [o for o in options if o.is_played]
    for option in options:
        if option.is_played:
            continue
        if len(keep) > max_alternatives:
            break
        keep.append(option)

    keep.sort(key=lambda o: (o.eval_cp is None, -(o.eval_cp or 0)))

    built = MomentFacts(
        fen_before=board.fen(),
        played_san=played_san_canonical,
        mover_is_white=board.turn == chess.WHITE,
        move_number=move_number,
        options=tuple(keep),
        engine={
            "depth": depth,
            "multipv": max(CANDIDATE_SEARCH_WIDTH, max_alternatives + 1),
            "pv_plies": CANDIDATE_PV_PLIES,
            "frame": "mover_relative",
            "source": "lazy_at_selected_moment",
        },
        stored=dict(stored or {}),
    )
    with _facts_cache_lock:
        _facts_cache[cache_key] = built
        _facts_cache.move_to_end(cache_key)
        while len(_facts_cache) > _FACTS_CACHE_SIZE:
            _facts_cache.popitem(last=False)
    return built
