"""
Trap recognition layer for V5 captions.

Reads backend/data/traps.json and detects when a played-move sequence
matches a known opening trap's `setup_moves`. Fires ONLY on the move
that COMPLETES the setup (the move that defines the trap's intent).

Returns a structured trap fact for the LLM prompt or renderer:

    {
        "name": "Blackburne Shilling Gambit",
        "family": "italian-game",
        "description": "Black plays Nd4 inviting Nxe5, then wins with Qg5! ...",
        "completed_by_move": "Nd4",
        "trap_line": ["Nxe5", "Qg5", "Nxf7", "Qxg2", ...],
        "result_type": "wins_material" | "mate" | ...
    }

Match policy:
  - Exact length + exact-prefix match on `setup_moves`.
  - Notation matching is tolerant of check/mate markers (Nd4+ matches Nd4).
  - Otherwise SAN must be identical (case-sensitive piece letters, 'x' marker
    preserved, disambiguation preserved). The traps.json author writes the
    canonical SAN — we don't transpose or normalize beyond +/#.

Per locked rule renderer_never_computes_chess_meaning: this module
returns FACTS only. Caption authoring decisions live in the renderer
or LLM prompt — not here.
"""
from __future__ import annotations

import json
import logging

import chess
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

TRAPS_PATH = Path(__file__).resolve().parent.parent / "data" / "traps.json"

_TRAPS_CACHE: Optional[List[Dict[str, Any]]] = None


def _strip_san(san: str) -> str:
    """Normalize SAN for matching: drop check/mate markers."""
    return (san or "").replace("+", "").replace("#", "")


def _load_traps() -> List[Dict[str, Any]]:
    """Flatten traps.json into a single list; cached after first call.

    Each entry carries both the move-only line (`trap_line`) for fast
    matching AND the full step list (`trap_line_steps`) with explanations
    so callers walking continuations can surface the authored prose.
    """
    global _TRAPS_CACHE
    if _TRAPS_CACHE is not None:
        return _TRAPS_CACHE

    try:
        data = json.loads(TRAPS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        logger.warning(f"[trap] traps.json not found at {TRAPS_PATH}")
        _TRAPS_CACHE = []
        return _TRAPS_CACHE
    except Exception as e:
        logger.warning(f"[trap] failed to load traps.json: {e}")
        _TRAPS_CACHE = []
        return _TRAPS_CACHE

    flat: List[Dict[str, Any]] = []
    from services.curriculum_content_validator import (
        get_publishable_content_ids,
        trap_content_id,
    )
    publishable = get_publishable_content_ids("traps")
    for family, trap_list in (data or {}).items():
        if str(family).startswith("_"):
            continue
        for trap in trap_list or []:
            content_id = trap_content_id(family, trap.get("name", ""))
            if content_id not in publishable:
                continue
            setup_raw = trap.get("setup_moves") or []
            line_moves: List[str] = []
            line_steps: List[Dict[str, str]] = []
            for step in trap.get("trap_line") or []:
                if isinstance(step, dict):
                    mv = step.get("move", "") or ""
                    explanation = (step.get("explanation") or "").strip()
                else:
                    mv = step
                    explanation = ""
                if mv:
                    line_moves.append(mv)
                    line_steps.append({"move": mv, "explanation": explanation})
            flat.append({
                "content_id": content_id,
                "family": family,
                "name": trap.get("name", "?"),
                "description": (trap.get("description") or "").strip(),
                "setup_moves": list(setup_raw),
                "setup_moves_norm": [_strip_san(m) for m in setup_raw],
                "trap_line": line_moves,
                "trap_line_steps": line_steps,
                "success_message": (trap.get("success_message") or "").strip(),
                "result_type": trap.get("result_type"),
                # v89: SETTER's color ('white' or 'black') — the side
                # that punishes / wins material / mates. Backfilled
                # across all 43 traps in 2026-05-25. Consumed by V5
                # to compute user_is_victim for the trap-warning caption.
                "trap_color": trap.get("trap_color"),
                "defense_setup_moves": list(
                    trap.get("defense_setup_moves") or setup_raw
                ),
                "defense_setup_moves_norm": [
                    _strip_san(move)
                    for move in (trap.get("defense_setup_moves") or setup_raw)
                ],
                "defense_line": [
                    str(step.get("move") if isinstance(step, dict) else step)
                    for step in (trap.get("defense_line") or [])
                    if (step.get("move") if isinstance(step, dict) else step)
                ],
                "safe_moves": [str(m) for m in trap.get("safe_moves") or [] if m],
            })
    _TRAPS_CACHE = flat
    logger.info(f"[trap] loaded {len(flat)} traps from {TRAPS_PATH.name}")
    return _TRAPS_CACHE


def detect_trap_setup(played_moves_san: List[str]) -> Optional[Dict[str, Any]]:
    """Return a trap fact if `played_moves_san` exactly matches some
    trap's `setup_moves` (with +/# tolerance). Else None.

    Fires only on the move that COMPLETES the setup. If played sequence
    is shorter or longer than every trap's setup, no match.

    The returned dict's `trap_line_steps` is the authored continuation
    (move + explanation per step) used by the line-walker to annotate
    subsequent moves as in_line / deviation.
    """
    if not played_moves_san:
        return None
    normalized = [_strip_san(m) for m in played_moves_san]
    n = len(normalized)
    for trap in _load_traps():
        if len(trap["setup_moves_norm"]) != n:
            continue
        if trap["setup_moves_norm"] == normalized:
            return {
                "name": trap["name"],
                "content_id": trap.get("content_id"),
                "family": trap["family"],
                "description": trap["description"],
                "completed_by_move": played_moves_san[-1],
                "trap_line": list(trap["trap_line"]),
                "trap_line_steps": list(trap["trap_line_steps"]),
                "result_type": trap.get("result_type"),
                "trap_color": trap.get("trap_color"),
                "success_message": trap.get("success_message"),
                "defense_setup_moves": list(
                    trap.get("defense_setup_moves") or []
                ),
                "defense_line": list(trap.get("defense_line") or []),
                "safe_moves": list(trap.get("safe_moves") or []),
                "setup_moves": list(trap.get("setup_moves") or []),
            }
    return None


_PIECE = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
          chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}
_WORTH = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}


def _noun(board: chess.Board, square: int) -> str:
    return f"{_PIECE[board.piece_type_at(square)]} on {chess.square_name(square)}"


def _and(parts: List[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def trap_lesson(played_san: List[str], trap: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """What the trap is, proved move by move on the board. Facts only.

    The authored description says what kind of trap it is ("a cunning trap
    where Black sacrifices a pawn to deliver checkmate!"). It does not say what
    a student needs at the board: which piece is the bait and that nothing
    guards it, what the answer to taking it attacks, how the line ends, and the
    safe replies. Each of those is checked here, or left out.

    None when the trap's first move is not a capture: then there is no bait.
    """
    line = list(trap.get("trap_line") or [])
    if len(line) < 2:
        return None
    try:
        board = chess.Board()
        for san in played_san:
            board.push_san(san)
        after_setup = board.copy(stack=False)
        grab = board.parse_san(line[0])
    except ValueError:
        return None
    if not board.is_capture(grab) or board.is_en_passant(grab):
        return None
    victim, setter = board.turn, not board.turn
    bait = grab.to_square
    out: Dict[str, Any] = {
        "bait": f"the {_noun(board, bait)}",
        # Said on the card for the move that takes it, where the square
        # already holds the piece that took it.
        "bait_was": f"the {_PIECE[board.piece_type_at(bait)]} that was on {chess.square_name(bait)}",
        "bait_unguarded": not board.attackers(setter, bait),
        "grab": board.san(grab),
    }
    board.push(grab)
    try:
        answer = board.parse_san(line[1])
    except ValueError:
        return None
    out["answer"] = board.san(answer)
    board.push(answer)
    # What the answer goes after: the victim's pieces it now attacks that are
    # not safe there (nothing guards them, or they are worth more than it).
    hunter = board.piece_type_at(answer.to_square)
    hits = []
    for square in board.attacks(answer.to_square):
        piece = board.piece_at(square)
        if piece is None or piece.color != victim or piece.piece_type == chess.KING:
            continue
        if not board.attackers(victim, square) or _WORTH[piece.piece_type] > _WORTH[hunter]:
            hits.append(square)
    if hits:
        hits.sort(key=lambda s: (s != grab.to_square, -_WORTH[board.piece_type_at(s)]))
        # The card is read on the board before the bait is taken: the piece
        # that takes it is not standing there yet, so it is named by what it did.
        def name(s, whose):
            if s == grab.to_square:
                return f"that {_PIECE[board.piece_type_at(s)]}"
            return f"{whose} {_noun(board, s)}"
        out["hits_you"] = _and([name(s, "your") for s in hits])
        out["hits_them"] = _and([name(s, "their") for s in hits])
    # How the authored line ends, replayed: a mate is called a mate only when
    # the last move really mates.
    end = board.copy(stack=False)
    try:
        for san in line[2:]:
            end.push_san(san)
        out["ends_in_mate"] = end.is_checkmate() and end.turn == victim
    except ValueError:
        out["ends_in_mate"] = False
    # The safe replies the trap's author listed, kept only if legal here.
    safe = []
    for san in [*(trap.get("defense_line") or [])[:1], *(trap.get("safe_moves") or [])]:
        try:
            move = after_setup.parse_san(san)
        except ValueError:
            continue
        if move in [m for m, _ in safe]:
            continue
        if after_setup.is_castling(move):
            words = "castle"
        elif after_setup.is_capture(move):
            words = f"take the {_PIECE[after_setup.piece_type_at(move.to_square)]} with {after_setup.san(move)}"
        else:
            words = f"play {after_setup.san(move)}"
        safe.append((move, words))
    if safe:
        said = [words for _, words in safe[:2]]
        if len(said) == 2 and all(w.startswith("play ") for w in said):
            said[1] = said[1][len("play "):]          # "play Nc3 or d4"
        out["safe"] = " or ".join(said)
    return out


def trap_outcome(trap: Dict[str, Any], grab_ply: int,
                 game_after: Optional[List[str]]) -> Optional[Dict[str, Any]]:
    """What the game did after the bait was taken, read off the moves played.

    grab_ply is the 1-based ply of the move that took the bait; game_after is
    every move the game played after it. None when the rest of the game is not
    known (a game still being played) or nothing came after the grab.

    kind: "missed"  the trap's answer was not played next
          "partial" the game followed the trap line for a while, then left it
          "whole"   every move of the trap line was played
          "mate"    every move was played and the game ended in that checkmate
    move: the move number of the last trap-line move the game played.
    """
    rest = list(trap.get("trap_line") or [])[1:]
    if not rest or not game_after:
        return None
    def norm(san):
        return str(san or "").rstrip("+#!?")
    followed = 0
    while (followed < len(rest) and followed < len(game_after)
           and norm(game_after[followed]) == norm(rest[followed])):
        followed += 1
    if followed == 0:
        return {"kind": "missed"}
    move = (grab_ply + followed + 1) // 2
    if followed < len(rest):
        return {"kind": "partial", "move": move}
    ended = (len(game_after) == followed
             and str(game_after[followed - 1]).endswith("#"))
    return {"kind": "mate" if ended else "whole", "move": move}


def detect_trap_defense_setup(
    played_moves_san: List[str],
) -> Optional[Dict[str, Any]]:
    """Return a publishable trap whose authored defense starts here."""
    if not played_moves_san:
        return None
    normalized = [_strip_san(move) for move in played_moves_san]
    for trap in _load_traps():
        if not trap.get("defense_line"):
            continue
        if trap.get("defense_setup_moves_norm") != normalized:
            continue
        return {
            "name": trap["name"],
            "content_id": trap.get("content_id"),
            "family": trap["family"],
            "trap_color": trap.get("trap_color"),
            "defense_line": list(trap.get("defense_line") or []),
        }
    return None


def match_trap_line_step(trap: Dict[str, Any], played_san: str, step_index: int) -> bool:
    """True if `played_san` is the expected move at `step_index` in trap_line.
    +/# markers are tolerated; otherwise SAN must be identical.
    """
    line = trap.get("trap_line") or []
    if step_index < 0 or step_index >= len(line):
        return False
    return _strip_san(played_san) == _strip_san(line[step_index])
