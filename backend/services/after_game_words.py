"""What the coach says after a game on today's Play with Coach page.

The summary it had (services/postgame_analysis.py) never reached a student who
had made a mistake: building it failed on a misspelt field, and they were told
"Good game! You played 34 moves." Spelling the field right would have shown
them worse: "lost 3.0 pawns of advantage", their own checkmate as a blunder
(a finished game scores zero), and "you checked before moving, this is real
progress" on no evidence. So this says one thing about the game, and why only
when the board proves it, in the words the second page uses.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Mapping, Tuple

import chess

logger = logging.getLogger(__name__)


def _as_decision(
    index: int, entry: Mapping[str, Any], color: str, rating: int,
) -> Dict[str, Any]:
    """One of the student's moves, read the way the second page reads its own;
    without a quality when its score cannot be trusted."""
    from services.realtime_coaching_feedback import _classify_move_quality
    from services.unified_pwc_coaching_2 import (
        _A_REAL_MISTAKE, _NO_REASON, UNIFIED_DECISION_SOURCE, plain_words,
    )

    nothing: Dict[str, Any] = {}
    before, after = entry.get("eval_before"), entry.get("eval_after")
    fen, uci = entry.get("fen_before"), str(entry.get("uci") or "")
    if before is None or after is None or not fen or not uci:
        return nothing
    board = chess.Board(fen)
    move = chess.Move.from_uci(uci)
    if move not in board.legal_moves:
        return nothing
    played = board.san(move)
    ended = board.copy(stack=False)
    ended.push(move)
    best = str(entry.get("best_move") or "")
    # Zero is also what a failed search and a finished game are given.
    if ended.is_checkmate() or (float(after) == 0.0 and not ended.is_game_over()):
        return nothing
    # The move that was best is nobody's mistake, whatever the two scores say.
    side = -1 if color == "black" else 1
    evidence = {
        "eval_before": side * float(before), "eval_after": side * float(after),
        "best_move": best,
    }
    quality = "best" if best == played else _classify_move_quality(
        evidence["eval_before"], evidence["eval_after"], color, rating)
    text = ""
    if quality in _A_REAL_MISTAKE:
        said = plain_words(fen, uci, evidence)
        text = said["words"] if said else ""
        if _NO_REASON.match(text):
            text = ""
    return {
        **evidence, "source": UNIFIED_DECISION_SOURCE, "move_key": f"{index}:{uci}",
        "move_index": index, "move_quality": quality, "text": text,
        "outcome": "continued", "layer": "advisory" if text else "silent",
        "caption_verified": bool(text),
    }


def after_game_words(session_doc: Mapping[str, Any]) -> Tuple[str, str]:
    """(what to say, why) about the game just played; why is often empty."""
    from services.unified_pwc_coaching_2 import (
        _closing_words, _moments_worth_a_look, _NO_REASON, _the_one_to_talk_about,
    )

    won = session_doc.get("result") == "win"
    quiet = ("Well played. You won this one." if won else "Good game."), ""
    color = str(session_doc.get("user_color") or "white").lower()
    rating = int(session_doc.get("user_rating") or 1200)
    mine = [(index, entry) for index, entry in enumerate(session_doc.get("move_history") or [])
            if entry.get("by") == "player"]
    try:
        # These scores are the student's own side of the board
        # (coach_commentary.get_quick_analysis, engine_evidence_for_player).
        read = [found for index, entry in mine
                if (found := _as_decision(index, entry, color, rating))]
        as_read = {**session_doc, "coaching_decisions": read}
        turning = _the_one_to_talk_about(_moments_worth_a_look(as_read))
        # "No big mistake" needs a real game, and every move of it read. The
        # mate that ended it is the one that cannot be.
        if turning is None and (len(mine) < 8 or len(read) < len(mine) - 1):
            return quiet
        story, why = _closing_words(as_read, turning)
        return story, "" if not why or _NO_REASON.match(why) else why
    except Exception as error:                                # noqa: BLE001
        logger.warning("[after game] nothing to say: %s", str(error)[:160])
        return quiet
