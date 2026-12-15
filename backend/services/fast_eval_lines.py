"""`fast_eval`, with the two lines its searches found: what follows the move the
student played (`line_played`) and the better move and what follows it
(`line_best`).

Only games started on Play with Coach 2 use it. The search itself, its sizes
and its time limit are fast_eval_service's own.
"""
import logging
import time
from typing import Dict, List, Optional, Tuple

import chess
import chess.engine

from services.fast_eval_service import (
    HARD_TIMEOUT_MS,
    PASS_A_NODES,
    PASS_B_NODES,
    _build_result,
    _compute_cp_loss,
    _fresh_search,
    _gap_between,
    _get_engine,
    _release_engine,
    _timeout_result,
    _white_pawns,
)
# The card's own grader, so this file's decision about what counts as a cheap
# move cannot drift from the grade the student is shown.
from services.realtime_coaching_feedback import quality_for_loss

logger = logging.getLogger(__name__)


def fast_eval(
    fen_before: str,
    uci_move: str,
    cached_eval_before: Optional[float] = None,
    user_rating: int = 1200,
) -> Dict:
    """
    2-pass fast evaluation.

    Pass A: Quick eval of position after move (depth ~8-10, ~100ms)
    Pass B: Only if Pass A shows risk, slightly deeper (~150ms)

    Returns:
        {
            "eval_before": float,  # centipawns / 100
            "eval_after": float,
            "cp_loss": int,  # always positive, from side-to-move perspective
            "best_move": str,  # SAN; "" when the student played the top move
            "played_is_best": bool,  # the move IS this search's first choice
            "move_quality": str,  # good/inaccuracy/mistake/blunder
            "depth": int,
            "nodes": int,
            "elapsed_ms": float,
            "line_played": [SAN],  # what the search expects after the move
            "line_best": [SAN],    # the best move and what follows it
        }
    """
    start = time.monotonic()
    engine = None
    broke = False

    try:
        board_before = chess.Board(fen_before)
        move = chess.Move.from_uci(uci_move)

        if move not in board_before.legal_moves:
            return _timeout_result(cached_eval_before)

        side_to_move = board_before.turn  # WHITE or BLACK
        engine = _get_engine()

        # ─── EVAL BEFORE AND BEST MOVE: ONE SEARCH ─────
        # One search answers both "how was it before?" and "what was best?",
        # so this costs no extra pass -- the old cached-score branch still had
        # to search board_before for the best move further down. What it did
        # cost was the truth: a cached score beside a separately searched best
        # move is how the card came to name a move its own numbers score worse.
        eval_before, line_best, best_move_uci = _search_before(
            engine, board_before, PASS_A_NODES)
        if eval_before is None:
            eval_before = cached_eval_before if cached_eval_before is not None else 0.0
        best_move_san = line_best[0] if line_best else ""

        elapsed = (time.monotonic() - start) * 1000
        if elapsed > HARD_TIMEOUT_MS:
            # Out of budget BEFORE the move itself was searched. Passing
            # eval_before as eval_after made cp_loss 0, which classifies as
            # "good" -- a verdict on a move we never looked at.
            return _timeout_result(eval_before)

        # ─── EVAL AFTER (position after user's move) ─────
        board_after = board_before.copy()
        board_after.push(move)

        eval_after, line_played = _quick_eval_and_line(engine, board_after, PASS_A_NODES)

        elapsed = (time.monotonic() - start) * 1000
        if elapsed > HARD_TIMEOUT_MS:
            return _with_lines(
                _build_result(eval_before, eval_after, best_move_san, side_to_move,
                              8, PASS_A_NODES, elapsed,
                              played_is_best=(best_move_uci == uci_move),
                              user_rating=user_rating),
                line_played, line_best)

        # ─── PASS B ─────
        cp_loss_raw = _compute_cp_loss(eval_before, eval_after, side_to_move)
        deep_pass_ran = False

        # Deeper whenever PASS A is about to make a CLAIM -- the student did
        # not play its first choice AND its loss clears this student's band.
        # See fast_eval_service.fast_eval for the measurement and for why the
        # band test is in the condition: at 80,000 nodes the engine's first
        # choice flips between runs of the SAME position, and the card printed
        # that flip as "Best:"; but a loss under the band is never shown, so
        # there is no claim there to pay a second search for.
        _pass_a_would_name_a_move = (
            best_move_uci != uci_move
            and quality_for_loss(cp_loss_raw, user_rating)
            not in ("excellent", "good")
        )
        if cp_loss_raw >= 80 or _pass_a_would_name_a_move:
            eval_after, line_played = _quick_eval_and_line(engine, board_after, PASS_B_NODES)

            # The position BEFORE is re-searched at the same depth, by the same
            # call that gives the deeper best move. Pass B used to deepen only
            # the after-score and the best move: the loss then compared a
            # shallow before with a deep after, and the move it called better
            # came from a search the numbers never saw. That is the tester's
            # 20.Qb5+ at -6.60 with "Best: Qc4", which scores -7.20
            # (report_2026-12-14, R81-84 retest).
            deep_before, deep_line, deep_uci = _search_before(
                engine, board_before, PASS_B_NODES)
            if deep_before is not None:
                eval_before = deep_before
            if deep_line:
                line_best, best_move_uci = deep_line, deep_uci
                best_move_san = deep_line[0]
            deep_pass_ran = True

        # ─── THE GAP ─────
        # Same rule as fast_eval_service: the named move and the played move
        # scored as roots of ONE search, and under MIN_NAMING_GAP_CP the card
        # names nothing and grades the move good. See MIN_NAMING_GAP_CP there
        # for the measurement on 14.Be3, where the engine's first choice flips
        # at every budget up to a million nodes.
        gap_cp = None
        if deep_pass_ran and best_move_uci and best_move_uci != uci_move:
            gap_cp = _gap_between(engine, board_before, best_move_uci,
                                  uci_move, PASS_B_NODES)

        elapsed = (time.monotonic() - start) * 1000
        return _with_lines(
            _build_result(eval_before, eval_after, best_move_san, side_to_move,
                          10 if deep_pass_ran else 8,
                          PASS_B_NODES if deep_pass_ran else PASS_A_NODES,
                          elapsed,
                          played_is_best=(best_move_uci == uci_move),
                          user_rating=user_rating,
                          deep_pass_ran=deep_pass_ran,
                          gap_cp=gap_cp),
            line_played, line_best)

    except chess.engine.EngineTerminatedError:
        logger.warning("Fast eval: engine crashed, discarding it")
        broke = True
        return _timeout_result(cached_eval_before)
    except Exception as e:
        logger.error(f"Fast eval failed: {e}")
        # See fast_eval_service.fast_eval: any failure on a borrowed engine
        # makes it suspect, because the protocol corruption that concurrent
        # callers caused does not raise EngineTerminatedError.
        broke = True
        return _timeout_result(cached_eval_before)
    finally:
        if engine is not None:
            _release_engine(engine, broken=broke)


def _with_lines(
    result: Dict, line_played: List[str], line_best: List[str],
) -> Dict:
    """The two lines, beside the result the shared builder made.

    `line_best` follows `best_move`: it is the line of the move the student
    is being shown, so it is empty whenever there is no such move -- the
    student played the engine's own choice, or the move cost them nothing at
    their rating and naming something else would say their good move was not
    good (report_2026-12-14, 10.Nxc3 with "Best: a3" over a move that lost
    nothing). The engine's own first line is not thrown away: it is whatever
    `engine_top_move` names.
    """
    return {
        **result,
        "line_played": line_played,
        "line_best": line_best if result.get("best_move") else [],
    }


def _line_san(board: chess.Board, pv: List[chess.Move]) -> List[str]:
    """The first few moves of a search's own line, as SAN."""
    board, out = board.copy(stack=False), []
    for move in pv[:4]:
        out.append(board.san(move))
        board.push(move)
    return out


def _quick_eval_and_line(
    engine: chess.engine.SimpleEngine, board: chess.Board, nodes: int,
) -> Tuple[float, List[str]]:
    """Eval in centipawns/100 (White's perspective), and the line behind it."""
    try:
        info = engine.analyse(
            board, chess.engine.Limit(nodes=nodes), **_fresh_search())
        return _white_pawns(info), _line_san(board, info.get("pv") or [])
    except Exception:
        return 0.0, []


def _search_before(
    engine: chess.engine.SimpleEngine, board: chess.Board, nodes: int,
) -> Tuple[Optional[float], List[str], str]:
    """One search of the position: (score in pawns, its line in SAN, best UCI).

    The score, the line and the move the card calls better all come from the
    SAME search. When they did not, the card could name a move its own numbers
    score worse. The score is None when the search failed, so the caller can
    tell "no answer" from "zero".

    The UCI is what `played_is_best` is decided on: SAN differs between
    python-chess and the browser's chess.js on disambiguated moves, so the
    string the student reads is never the thing we compare.
    """
    try:
        info = engine.analyse(
            board, chess.engine.Limit(nodes=nodes), **_fresh_search())
    except Exception:
        return None, [], ""
    pv = info.get("pv") or []
    if not pv:
        return _white_pawns(info), [], ""
    return _white_pawns(info), _line_san(board, pv), pv[0].uci()
